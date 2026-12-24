"""Regression tests for shared prompt failures (#694):

1. ModelRouter must route undeclared/custom models to the configured provider,
   not default them to Anthropic when the model id is not a Claude name.
2. OpenAICompatibleClient must forward configured custom ``headers`` and read
   the upstream error body before raising on a streaming HTTP error.
3. The gateway must translate LLMNotConfiguredError, httpx.HTTPStatusError,
   and httpx.RequestError into actionable 4xx/503 responses instead of opaque
   HTTP 500 internal_error responses.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from hachi.core.config import ResolvedConfig
from hachi.core.llm import (
    Message,
    ModelRegistry,
    ModelRouter,
    OpenAICompatibleClient,
    RoutingPolicy,
    classify_turn_capability,
    create_llm_client,
)
from hachi.core.llm._client import LLMNotConfiguredError
from hachi.core.providers.registry import ProviderRegistry
from hachi.core.resilience import RetryPolicy
from hachi.gateway.control_plane import GatewayControlPlane
from hachi.gateway.fastapi_app import create_gateway_app


def _client_with_error(exc_factory: Any) -> tuple[TestClient, str]:
    """Build a gateway TestClient whose chat handler raises *exc_factory()*."""

    def _on_chat(_sid: str, _prompt: str, *, turn: object = None) -> str:
        raise exc_factory()

    cp = GatewayControlPlane(on_chat=_on_chat)
    app = create_gateway_app(cp, auth_token="tok", bind_host="127.0.0.1")
    client = TestClient(app, raise_server_exceptions=False)
    headers = {"Authorization": "Bearer tok"}
    sid = client.post(
        "/sessions",
        json={"client_id": "web", "surface": "web"},
        headers=headers,
    ).json()["session_id"]
    return client, sid


class TestGatewayProviderErrorMapping:
    def test_unconfigured_llm_returns_actionable_503_not_500(self) -> None:
        client, sid = _client_with_error(
            lambda: LLMNotConfiguredError("No LLM provider is configured. Run hachi quickstart.")
        )
        res = client.post(
            f"/sessions/{sid}/messages",
            json={"prompt": "hello"},
            headers={"Authorization": "Bearer tok"},
        )
        assert res.status_code == 503
        body = res.json()
        assert body["code"] == "provider_not_configured"
        assert "No LLM provider is configured" in body["message"]

    def test_openai_compat_http_401_surfaces_upstream_message(self) -> None:
        def _build() -> Exception:
            req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
            resp = httpx.Response(
                401,
                json={"error": {"message": "Incorrect API key provided"}},
                request=req,
            )
            return httpx.HTTPStatusError("401", request=req, response=resp)

        client, sid = _client_with_error(_build)
        res = client.post(
            f"/sessions/{sid}/messages",
            json={"prompt": "hello"},
            headers={"Authorization": "Bearer tok"},
        )
        assert res.status_code == 401
        body = res.json()
        assert body["code"] == "provider_error"
        assert "Incorrect API key provided" in body["message"]

    def test_openrouter_nested_metadata_error_is_surfaced_and_logged(self, caplog) -> None:
        """BB-355: Surface nested provider details and the HTTP status in logs."""
        raw_nested = (
            '{"status":400,"title":"Bad Request",'
            '"detail":"Function id \'abc\': DEGRADED function cannot be invoked"}'
        )

        def _build() -> Exception:
            req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
            resp = httpx.Response(
                400,
                json={
                    "error": {
                        "message": "Provider returned error",
                        "code": 400,
                        "metadata": {
                            "raw": raw_nested,
                            "provider_name": "Nvidia",
                        },
                    }
                },
                request=req,
            )
            return httpx.HTTPStatusError("400", request=req, response=resp)

        client, sid = _client_with_error(_build)
        with caplog.at_level("ERROR", logger="hachi.gateway.errors"):
            res = client.post(
                f"/sessions/{sid}/messages",
                json={"prompt": "hi"},
                headers={"Authorization": "Bearer tok"},
            )
        assert res.status_code == 400
        body = res.json()
        assert body["code"] == "provider_error"
        assert "Nvidia" in body["message"]
        assert "DEGRADED function cannot be invoked" in body["message"]
        assert any(
            "400" in rec.getMessage() and "DEGRADED function cannot be invoked" in rec.getMessage()
            for rec in caplog.records
        )

    def test_openai_compat_client_logs_redacted_http_error_body(self, caplog, monkeypatch) -> None:
        """BB-355: Redact the complete provider error before truncating the log body."""
        secret = "-".join(("sk", "proj", "abcdefghijklmnopqrstuvwxyz123456"))
        # Place the secret across the 500-char boundary to prove full text is redacted before slice.
        error_text = ("x" * 485) + secret
        client = OpenAICompatibleClient(
            base_url="https://openrouter.ai/api/v1", model="m", api_key="dummy"
        )
        req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
        resp = httpx.Response(400, text=error_text, request=req)
        monkeypatch.setattr(client._http, "post", lambda *_a, **_k: resp)
        try:
            with (
                caplog.at_level("WARNING", logger="hachi.core.llm._client"),
                pytest.raises(httpx.HTTPStatusError),
            ):
                client.generate(messages=[Message(role="user", content="hi")])
        finally:
            client.close()

        assert any(
            "LLM provider HTTP 400 from https://openrouter.ai/api/v1:" in rec.getMessage()
            and "[REDACTED" in rec.getMessage()
            and secret[:15] not in rec.getMessage()
            for rec in caplog.records
        )

    def test_openai_compat_http_502_maps_to_503_provider_unavailable(self) -> None:
        def _build() -> Exception:
            req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
            resp = httpx.Response(
                502,
                json={"error": {"message": "Upstream model overloaded"}},
                request=req,
            )
            return httpx.HTTPStatusError("502", request=req, response=resp)

        client, sid = _client_with_error(_build)
        res = client.post(
            f"/sessions/{sid}/messages",
            json={"prompt": "hello"},
            headers={"Authorization": "Bearer tok"},
        )
        assert res.status_code == 503
        body = res.json()
        assert body["code"] == "provider_unavailable"
        assert "Upstream model overloaded" in body["message"]

    def test_provider_connection_error_returns_503_not_500(self) -> None:
        client, sid = _client_with_error(lambda: httpx.ConnectError("Connection refused"))
        res = client.post(
            f"/sessions/{sid}/messages",
            json={"prompt": "hello"},
            headers={"Authorization": "Bearer tok"},
        )
        assert res.status_code == 503
        body = res.json()
        assert body["code"] == "provider_unavailable"
        assert "Connection refused" in body["message"]


class TestRouterCustomModelProvider:
    @pytest.mark.parametrize(
        ("kind", "model", "extra"),
        [
            ("openrouter", "meta-llama/llama-3.3-70b-instruct", {}),
            ("openai-compatible", "hy4-flash", {"base_url": "https://example.com/v1"}),
            ("ollama", "llama3.2", {}),
        ],
    )
    def test_undeclared_model_uses_configured_provider_not_anthropic(
        self,
        monkeypatch: pytest.MonkeyPatch,
        kind: str,
        model: str,
        extra: dict[str, Any],
    ) -> None:
        # Even when ANTHROPIC_API_KEY is present, a custom model configured under
        # another provider must route to that configured provider, not Anthropic.
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-decoy-key")
        cfg = ResolvedConfig.model_validate({"provider": {"kind": kind, "model": model, **extra}})
        providers = ProviderRegistry.from_config(cfg, None)
        registry = ModelRegistry.build(cfg, providers)
        policy = RoutingPolicy.from_config(cfg)
        router = ModelRouter(registry, policy, providers, RetryPolicy())

        cap = classify_turn_capability("hello, write me a short summary")
        resolved = router.select(cap)

        assert resolved.descriptor.provider == kind
        assert isinstance(resolved.client._inner, OpenAICompatibleClient)
        assert resolved.client._inner.model == model


class TestOpenAICompatHeadersAndStreamErrors:
    def test_create_llm_client_forwards_custom_headers(self) -> None:
        client = create_llm_client(
            {
                "kind": "openai-compatible",
                "model": "hy4-flash",
                "base_url": "https://example.com/v1",
                "headers": {"x-custom-session": "sess-42", "X-Org": "acme"},
            }
        )
        assert isinstance(client, OpenAICompatibleClient)
        try:
            assert client._http.headers["x-custom-session"] == "sess-42"
            assert client._http.headers["X-Org"] == "acme"
        finally:
            client.close()

    @pytest.mark.parametrize("status_code", [302, 307])
    @pytest.mark.parametrize("operation", ["generate", "generate_stream", "list_models"])
    def test_client_rejects_redirect_responses(self, status_code: int, operation: str) -> None:
        """BB-356: Reject redirect responses in every client operation."""
        requests: list[httpx.Request] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(
                status_code,
                headers={"Location": "https://example.com/redirected"},
                json={"data": [{"id": "redirected-model"}]},
            )

        client = OpenAICompatibleClient(base_url="https://example.com/v1", model="m")
        client._http.close()
        client._http = httpx.Client(transport=httpx.MockTransport(_handler))
        try:
            if operation == "list_models":
                assert client.list_models() == []
            else:
                with pytest.raises(httpx.HTTPStatusError) as exc_info:
                    if operation == "generate":
                        client.generate([Message(role="user", content="hi")])
                    else:
                        list(client.generate_stream([Message(role="user", content="hi")]))
                assert exc_info.value.response.status_code == status_code
                assert exc_info.value.request == requests[0]
            assert len(requests) == 1
        finally:
            client.close()

    def test_unreadable_error_body_preserves_http_status_error(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """BB-356: A failed body read must not hide the upstream HTTP status error."""

        class _FailedStream(httpx.SyncByteStream):
            def __iter__(self) -> Iterator[bytes]:
                raise httpx.StreamError("Error body is unavailable")

        def _handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(400, stream=_FailedStream())

        client = OpenAICompatibleClient(base_url="https://example.com/v1", model="m")
        client._http.close()
        client._http = httpx.Client(transport=httpx.MockTransport(_handler))
        try:
            with (
                caplog.at_level("WARNING", logger="hachi.core.llm._client"),
                pytest.raises(httpx.HTTPStatusError) as exc_info,
            ):
                list(client.generate_stream([Message(role="user", content="hi")]))
            assert exc_info.value.response.status_code == 400
            assert "LLM provider HTTP 400 from https://example.com/v1:" in caplog.text
        finally:
            client.close()

    def test_generate_stream_reads_error_body_before_raising(self) -> None:
        class _UnreadStream(httpx.SyncByteStream):
            def __iter__(self):
                yield b'{"error":{"message":"Request is missing x-custom-session"}}'

        def _handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                400,
                headers={"Content-Type": "application/json"},
                stream=_UnreadStream(),
                request=request,
            )

        client = OpenAICompatibleClient(
            base_url="https://example.com/v1",
            model="hy4-flash",
            api_key="test-key",
        )
        client._http = httpx.Client(transport=httpx.MockTransport(_handler))
        try:
            with pytest.raises(httpx.HTTPStatusError) as exc_info:
                list(
                    client.generate_stream(
                        [Message(role="user", content="hi")],
                        system_prompt=None,
                        tools=None,
                    )
                )
            # The streaming response body must already be read so gateway error
            # handlers can parse JSON without hitting ResponseNotRead.
            assert exc_info.value.response.json()["error"]["message"] == (
                "Request is missing x-custom-session"
            )
        finally:
            client.close()
