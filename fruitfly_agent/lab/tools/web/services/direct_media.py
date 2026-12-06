"""Public static-page media and validated image bytes over a borrowed client."""
import asyncio
import hashlib
from urllib.parse import urlsplit, urlunsplit

from fruitfly_agent.core.data_model.media import image_type
from ..client import normalize_url, WebError
from ..contracts import PageMediaResponse, DownloadedImage
from ..media_html import MediaDOMParser
from ..image_metadata import image_metadata


class DirectMediaFetch:
    name = 'direct'

    def __init__(self, client, api_key=''):
        self.client = client

    async def extract(self, url, *, signal=None):
        url = normalize_url(url)
        response, cached = await self.client.request('GET', url, redirects=True, signal=signal,
            headers={'Accept': 'text/html,application/xhtml+xml'})
        try:
            if response.content_type.split(';')[0].strip() not in {'text/html', 'application/xhtml+xml'}:
                raise WebError('unsupported_content', 'Media extraction requires an HTML page.')
            try:
                text = response.body.decode(response.encoding, errors='replace')
            except LookupError:
                text = response.body.decode('utf-8', errors='replace')
            parser = MediaDOMParser(response.url)
            parser.feed(text[:2_000_000])
            parser.close()
            images, assets = parser.result()
            if not images and not assets:
                raise WebError('empty_media', 'No static media candidates found; try another source page.')
            return PageMediaResponse(parser.title, url, response.url,
                'sha256:' + hashlib.sha256(response.body).hexdigest(), images, assets,
                response.retrieved_at, cached, parser.truncated or len(text) > 2_000_000)
        except WebError:
            self.client.discard(response)
            raise

    async def download(self, url, *, source_page_url=None, min_long_edge=0, signal=None):
        url = normalize_url(url)
        headers = {'Accept': 'image/png,image/jpeg,image/gif,image/webp'}
        if source_page_url is not None:
            source_page_url = normalize_url(source_page_url)
            parts = urlsplit(source_page_url)
            if not (parts.scheme == 'https' and urlsplit(url).scheme == 'http'):
                headers['Referer'] = urlunsplit((parts.scheme, parts.netloc, '/', '', ''))
        response, cached = await self.client.request('GET', url, redirects=True, signal=signal, headers=headers)
        try:
            if image_type(response.body) is None:
                raise WebError('not_image', 'Response is not a supported PNG, JPEG, GIF or WebP image.')
            mime, width, height = image_metadata(response.body)
            if max(width, height) < min_long_edge:
                raise WebError('image_too_small', 'Choose an image with a larger actual longest edge.')
            if signal is not None and signal.is_set():
                raise asyncio.CancelledError
            return DownloadedImage(response.body, mime, width, height, url, response.url,
                                   source_page_url, response.retrieved_at, cached)
        except WebError:
            self.client.discard(response)
            raise
