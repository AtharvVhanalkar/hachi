"""WebRouter search provider adapter for the search platform.

This is the only module that may import from the ``web_router`` package
(distributed as ``webrouter``). The import is lazy and guarded so the package
remains optional: the provider degrades gracefully when ``webrouter`` is not
installed.

The router is always constructed with ``use_environment=False`` so it never
reads vendor API keys from the process environment and stays strictly keyless.
"""

from __future__ import annotations

import importlib
import logging
from typing import Any

from hachi.core.llm import Capability
from hachi.core.providers.search import ExtractResult, SearchResult
from hachi.core.resilience import HealthRecorder, RetryPolicy, resilient_call

logger = logging.getLogger(__name__)


def _try_import_webrouter() -> Any:
    """Return the ``web_router`` module, or ``None`` if it is not installed."""
    try:
        return importlib.import_module("web_router")
    except ImportError:
        return None


def _item_field(item: Any, name: str, default: Any = None) -> Any:
    """Read *name* from either a mapping or an object returned by WebRouter."""
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


class WebRouterSearchProvider:
    """Keyless search and extract adapter backed by WebRouter.

    The underlying :class:`web_router.WebRouter` client is constructed lazily on
    first use with ``use_environment=False``, so no provider API keys are read
    from the environment and no network call runs at import or boot.

    ``crawl`` raises :exc:`NotImplementedError` because this adapter exposes
    search and single-page extraction only; :meth:`capabilities` reflects that so
    the router never sends crawl requests here.

    Args:
        retry_policy: Retry and circuit-breaker policy. Defaults to a new
            :class:`~hachi.core.resilience.RetryPolicy`.
        provider_name: Registry key. Defaults to ``"webrouter"``.
    """

    def __init__(
        self,
        *,
        retry_policy: RetryPolicy | None = None,
        provider_name: str = "webrouter",
    ) -> None:
        self._policy = retry_policy or RetryPolicy()
        self._recorder = HealthRecorder(provider_name, self._policy)
        self.name: str = provider_name
        self._client: Any | None = None

    def _get_client(self) -> Any:
        """Return or lazily construct the keyless WebRouter client.

        Raises:
            RuntimeError: When ``webrouter`` is not installed or client
                initialization fails.
        """
        if self._client is not None:
            return self._client

        webrouter_mod = _try_import_webrouter()
        if webrouter_mod is None:
            raise RuntimeError(
                "Search is not available: install 'hachi-og[webrouter]' "
                "to enable keyless WebRouter search."
            )

        try:
            self._client = webrouter_mod.WebRouter(use_environment=False)
        except Exception as exc:
            raise RuntimeError(f"Failed to initialize WebRouter client: {exc}") from exc

        return self._client

    def capabilities(self) -> set[Capability]:
        """Advertise ``{WEB_SEARCH}`` only; no crawl capability."""
        return {Capability.WEB_SEARCH}

    def search(self, query: str, *, limit: int = 5) -> list[SearchResult]:
        """Execute a keyless web search through WebRouter.

        Uses :func:`~hachi.core.resilience.resilient_call` for timeout, bounded
        retry, and circuit-breaker handling.

        Args:
            query: The search query string.
            limit: Maximum number of results (passed as ``max_results``).

        Returns:
            A list of :class:`~hachi.core.providers.search.SearchResult` objects.

        Raises:
            RuntimeError: When ``webrouter`` is not installed or fails to start.
        """
        client = self._get_client()

        def _call() -> list[SearchResult]:
            raw = client.search(query, max_results=limit)
            raw_results = _item_field(raw, "results") or []
            results: list[SearchResult] = []
            for item in raw_results:
                snippet = _item_field(item, "description") or _item_field(item, "content") or ""
                score_raw = _item_field(item, "score")
                results.append(
                    SearchResult(
                        title=str(_item_field(item, "title") or ""),
                        url=str(_item_field(item, "url") or ""),
                        snippet=str(snippet),
                        score=float(score_raw) if score_raw is not None else None,
                    )
                )
            return results

        return resilient_call(_call, self._policy, self._recorder)

    def extract(self, url: str) -> ExtractResult:
        """Fetch and extract readable markdown from *url* via WebRouter.

        Args:
            url: The URL to fetch and extract.

        Returns:
            An :class:`~hachi.core.providers.search.ExtractResult`.

        Raises:
            RuntimeError: When ``webrouter`` is not installed or fails to start.
        """
        client = self._get_client()

        def _call() -> ExtractResult:
            raw = client.extract(url, format="markdown")
            documents = _item_field(raw, "documents") or []
            if documents:
                doc = documents[0]
                title = _item_field(doc, "title")
                return ExtractResult(
                    url=str(_item_field(doc, "url") or url),
                    content=str(_item_field(doc, "content") or ""),
                    title=str(title) if title else None,
                )
            return ExtractResult(url=url, content="", title=None)

        return resilient_call(_call, self._policy, self._recorder)

    def crawl(self, url: str, *, max_pages: int = 1) -> list[ExtractResult]:
        """Not implemented: WebRouter adapter is search and extract only.

        Raises:
            NotImplementedError: Always. :meth:`capabilities` does not advertise
                crawling.
        """
        raise NotImplementedError(
            "WebRouterSearchProvider does not support crawl. "
            "Use extract() for single-page content extraction."
        )

    def health(self) -> Any:
        """Return the current circuit-breaker health snapshot."""
        return self._recorder.snapshot()
