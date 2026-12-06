"""Live HTTPS text information source."""

from __future__ import annotations

import asyncio
import time
from typing import Callable, Sequence
from urllib.parse import quote, urlsplit
import httpx

from fruitfly_agent.lab.context_manager.augmentation.information.models import InformationArtifact, InformationHit, InformationQuery, InformationRef, InformationSpaceDescriptor
from fruitfly_agent.lab.context_manager.augmentation.information.spaces import InformationSpace


class LiveHttpRetriever:
    """Fetch a configured HTTPS text endpoint for the current question only."""

    space_id = "live-information"

    def __init__(
        self,
        endpoint: str,
        *,
        timeout: float = 5.0,
        fetch: Callable[[str, float], str] | None = None,
        network_options: dict | None = None,
    ) -> None:
        if endpoint.count("{query}") != 1 or urlsplit(endpoint).scheme != "https":
            raise ValueError("live endpoint must be HTTPS and contain one {query} placeholder")
        parsed = urlsplit(endpoint)
        if not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError("live endpoint needs a host and cannot contain credentials or fragments")
        self.endpoint = endpoint
        self.timeout = timeout
        self.fetch = fetch or self._fetch
        self.network_options = network_options if network_options is not None else {"trust_env": False}

    async def retrieve(self, query: InformationQuery) -> Sequence[InformationHit]:
        if query.space_ids and self.space_id not in query.space_ids:
            return ()
        url = self.endpoint.replace("{query}", quote(query.text, safe=""))
        text = await asyncio.to_thread(self.fetch, url, self.timeout)
        if not text.strip():
            return ()
        now = time.time()
        return (
            InformationHit(
                InformationArtifact(
                    ref=InformationRef(self.space_id, "current"),
                    payload=f"Live source: {url}\n{text[:4_000]}",
                    provenance={"url": url, "retrieved_at": now},
                    created_at=now,
                    updated_at=now,
                ),
                1.0,
            ),
        )

    def _fetch(self, url: str, timeout: float) -> str:
        with httpx.Client(follow_redirects=False, **self.network_options) as client:
            with client.stream("GET", url, headers={"Accept": "text/plain, application/json"}, timeout=timeout) as response:
                response.raise_for_status()
                media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if media_type not in {"text/plain", "application/json"}:
                    raise ValueError("live response must be text/plain or application/json")
                data = bytearray()
                for chunk in response.iter_bytes(chunk_size=64_001):
                    if len(data) + len(chunk) > 64_000:
                        raise ValueError("live response exceeds 64 KB")
                    data.extend(chunk)
        return data.decode("utf-8", errors="replace")


def create_live_http_space(
    endpoint: str, *, timeout: float = 5.0, fetch: Callable[[str, float], str] | None = None,
    network_options: dict | None = None,
) -> InformationSpace:
    retriever = LiveHttpRetriever(endpoint, timeout=timeout, fetch=fetch, network_options=network_options)
    return InformationSpace(
        descriptor=InformationSpaceDescriptor(
            retriever.space_id, "Live information", external=True
        ),
        retriever=retriever,
    )
