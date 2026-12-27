"""Credential-aware HTTP client pool for ModelRouter (BB-1437, BB-634)."""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from hachi.core.llm._client import BaseLLMClient
    from hachi.core.security import SecretStore

logger = logging.getLogger(__name__)

PoolKey = tuple[str, str, int | None, float | None]


def close_llm_client(client: BaseLLMClient) -> None:
    """Close a dropped pooled client and its underlying HTTP transport."""
    close_fn = getattr(client, "close", None)
    if callable(close_fn):
        try:
            close_fn()
        except Exception:  # noqa: BLE001 - best-effort cleanup of dropped pooled client
            logger.debug("RouterClientPool: failed closing pooled client", exc_info=True)
        return
    sdk_client = getattr(client, "client", None)
    sdk_close = getattr(sdk_client, "close", None)
    if callable(sdk_close):
        try:
            sdk_close()
        except Exception:  # noqa: BLE001 - best-effort cleanup of dropped pooled client
            logger.debug("RouterClientPool: failed closing underlying SDK client", exc_info=True)


def _read_secret(secret_store: object, ref: str) -> str | None:
    """Read *ref* from *secret_store* if it exposes a callable ``get`` method."""
    getter = getattr(secret_store, "get", None)
    if not callable(getter):
        return None
    val = getter(ref)
    return str(val) if isinstance(val, str) and val else None


def _resolve_provider_api_key(
    kind: str,
    cfg: Mapping[object, object],
    secret_store: SecretStore | None,
    provider: object,
) -> str:
    """Resolve the active API key matching ``create_llm_client`` priority."""
    from hachi.core.config import default_api_key_env_for, read_env
    from hachi.core.llm._client import _OPENAI_COMPAT_PRESETS, _resolve_api_key
    from hachi.core.llm._saved_key import read_saved_key

    explicit = cfg.get("api_key") or getattr(provider, "api_key", None)
    if isinstance(explicit, str) and explicit:
        return explicit

    api_key_ref = cfg.get("api_key_ref")
    api_key_env = cfg.get("api_key_env")
    raw_base = cfg.get("base_url") or getattr(provider, "base_url", None)
    base_url = str(raw_base) if isinstance(raw_base, str) and raw_base else None

    api_key: str | None = None
    if api_key_ref and secret_store is not None:
        api_key = _read_secret(secret_store, str(api_key_ref))
    if not api_key:
        own_url = _OPENAI_COMPAT_PRESETS.get(kind, "https://api.openai.com/v1")
        owner = "openai-compatible" if kind == "openai" else kind
        effective_base = base_url or (
            read_env("OPENAI_BASE_URL") if owner == "openai-compatible" else None
        )
        same_server = not effective_base or str(effective_base).rstrip("/") == own_url.rstrip("/")
        env_candidate = str(api_key_env) if isinstance(api_key_env, str) and api_key_env else None
        effective_env = env_candidate or (
            default_api_key_env_for(owner) if not api_key_ref and same_server else None
        )
        api_key = _resolve_api_key(effective_env) or read_saved_key(
            kind, effective_env, secret_store, base_url=effective_base, default_base_url=own_url
        )

    if kind == "anthropic":
        kind_key = _resolve_api_key("ANTHROPIC_API_KEY") or read_saved_key(
            kind, "ANTHROPIC_API_KEY", secret_store
        )
        return str(kind_key or api_key or "")
    if kind == "gemini" and not api_key:
        return str(
            _resolve_api_key("GEMINI_API_KEY") or _resolve_api_key("GOOGLE_AI_API_KEY") or ""
        )
    if kind == "chatgpt-web" and not api_key:
        return str(
            _resolve_api_key("CHATGPT_SESSION_TOKEN")
            or _resolve_api_key("CHATGPT_ACCESS_TOKEN")
            or ""
        )
    return str(api_key or "")


def credential_fingerprint(provider_name: str, provider: object) -> str:
    """Hash provider endpoint and credential identity without storing raw secrets."""
    from hachi.core.config import read_env
    from hachi.core.llm._client import _OPENAI_COMPAT_PRESETS

    raw_cfg = getattr(provider, "_provider_config", None)
    cfg: Mapping[object, object] = raw_cfg if isinstance(raw_cfg, Mapping) else {}
    secret_store: SecretStore | None = getattr(provider, "_secret_store", None)
    kind = str(cfg.get("kind") or provider_name).lower()
    raw_base = cfg.get("base_url") or getattr(provider, "base_url", None)

    if kind == "ollama":
        resolved_base = str(raw_base or read_env("OLLAMA_HOST") or "http://127.0.0.1:11434/v1")
    elif kind in ("openai", "openai-compatible"):
        resolved_base = str(raw_base or read_env("OPENAI_BASE_URL") or "https://api.openai.com/v1")
    else:
        resolved_base = str(raw_base or _OPENAI_COMPAT_PRESETS.get(kind, ""))

    api_key = _resolve_provider_api_key(kind, cfg, secret_store, provider)
    raw_headers = cfg.get("headers")
    headers_items = (
        sorted((str(k), str(v)) for k, v in raw_headers.items())
        if isinstance(raw_headers, Mapping)
        else []
    )
    payload = json.dumps(
        {
            "provider_id": id(provider),
            "kind": kind,
            "base_url": resolved_base.rstrip("/"),
            "api_key_ref": str(cfg.get("api_key_ref") or ""),
            "api_key_env": str(cfg.get("api_key_env") or ""),
            "api_key": api_key,
            "headers": headers_items,
            "stream_usage": bool(cfg.get("stream_usage", True)),
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class RouterClientPool:
    """Persistent raw-client pool with credential-aware eviction and transport cleanup."""

    def __init__(self) -> None:
        self._entries: dict[PoolKey, tuple[str, BaseLLMClient]] = {}

    def get_or_build(
        self,
        key: PoolKey,
        provider: object,
        builder: Callable[[], BaseLLMClient],
    ) -> BaseLLMClient:
        """Return a pooled client if credentials match, or rebuild and close any stale one."""
        fingerprint = credential_fingerprint(key[0], provider)
        cached = self._entries.get(key)
        if cached is not None:
            cached_fp, cached_client = cached
            if cached_fp == fingerprint:
                return cached_client
            self._entries.pop(key, None)
            close_llm_client(cached_client)

        client = builder()
        self._entries[key] = (fingerprint, client)
        return client

    def clear(self) -> None:
        """Close every pooled client and clear the pool."""
        clients = [client for _, client in self._entries.values()]
        self._entries.clear()
        for client in clients:
            close_llm_client(client)
