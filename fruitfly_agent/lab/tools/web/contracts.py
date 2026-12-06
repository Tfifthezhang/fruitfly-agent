"""Small service contracts independent of vendors, HTTP and Agent tools."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class SearchRequest:
    query: str
    count: int = 5
    domains: tuple[str, ...] = ()
    freshness: str = "any"


@dataclass(frozen=True)
class SearchHit:
    title: str
    url: str
    snippet: str


@dataclass(frozen=True)
class SearchResponse:
    results: tuple[SearchHit, ...]
    retrieved_at: float
    cached: bool = False


@dataclass(frozen=True)
class FetchResponse:
    title: str
    text: str
    source_url: str
    final_url: str | None
    content_id: str
    retrieved_at: float
    cached: bool = False
    source_truncated: bool = False


class SearchService(Protocol):
    name: str
    max_query_chars: int
    query_description: str

    async def search(self, request: SearchRequest, *, signal: asyncio.Event | None = None) -> SearchResponse: ...


class FetchService(Protocol):
    description: str

    async def fetch(self, url: str, *, signal: asyncio.Event | None = None) -> FetchResponse: ...


@dataclass(frozen=True)
class PageImageCandidate:
    url: str
    source: str
    alt: str = ''
    context: str = ''
    width_hint: int | None = None
    height_hint: int | None = None


@dataclass(frozen=True)
class PageAssetCandidate:
    url: str
    kind: str
    label: str = ''


@dataclass(frozen=True)
class PageMediaResponse:
    title: str
    source_url: str
    final_url: str | None
    page_content_id: str
    images: tuple[PageImageCandidate, ...]
    assets: tuple[PageAssetCandidate, ...]
    retrieved_at: float
    cached: bool = False
    source_truncated: bool = False


@dataclass(frozen=True)
class DownloadedImage:
    data: bytes
    mime: str
    width: int
    height: int
    requested_url: str
    final_url: str
    source_page_url: str | None
    retrieved_at: float
    cached: bool = False


class MediaFetchService(Protocol):
    name: str

    async def extract(self, url: str, *, signal: asyncio.Event | None = None) -> PageMediaResponse: ...
    async def download(self, url: str, *, source_page_url: str | None = None,
                       min_long_edge: int = 0, signal: asyncio.Event | None = None) -> DownloadedImage: ...
