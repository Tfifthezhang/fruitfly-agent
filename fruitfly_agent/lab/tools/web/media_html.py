"""Bounded static HTML media discovery with deterministic source ordering."""
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
import re

from .client import normalize_url, WebError
from .contracts import PageImageCandidate, PageAssetCandidate
from .common import clean_text


class MediaDOMParser(HTMLParser):
    def __init__(self, url):
        super().__init__(convert_charrefs=True)
        self.base = url
        self.title = ''
        self.heading = ''
        self.images = {}
        self.assets = {}
        self.truncated = False
        self._title = self._heading = False
        self._hidden = []
        self._media_parent = None
        self._base_seen = False

    def _url(self, value):
        if value and (value.strip().startswith('#') or value.strip().lower().startswith(('data:', 'javascript:', 'blob:'))):
            return None
        try:
            return normalize_url(urljoin(self.base, value.strip())) if value else None
        except WebError:
            return None

    def _image(self, value, source, attrs):
        url = self._url(value)
        if not url:
            return
        def dimension(name):
            value = attrs.get(name, '')
            return int(value) if re.fullmatch(r'[0-9]{1,6}', value) else None
        width, height = dimension('width'), dimension('height')
        if width is not None and height is not None and max(width, height) <= 2:
            return
        if len(self.images) >= 500:
            self.truncated = True
            return
        item = PageImageCandidate(url, source, clean_text(attrs.get('alt', ''), 300), self.heading[:300], width, height)
        previous = self.images.get(url)
        if previous is None or (not previous.alt and item.alt):
            self.images[url] = item

    def _asset(self, value, kind):
        url = self._url(value)
        if url:
            if len(self.assets) < 100:
                self.assets.setdefault(url, PageAssetCandidate(url, kind))
            else:
                self.truncated = True

    def handle_starttag(self, tag, pairs):
        attrs = {key: value or '' for key, value in pairs}
        if tag in {'script', 'style', 'template'}:
            self._hidden.append(tag)
        if self._hidden:
            return
        if tag == 'base' and not self._base_seen:
            self._base_seen = True
            self.base = self._url(attrs.get('href')) or self.base
        if tag == 'title':
            self._title = True
        if tag in {'h1', 'h2', 'h3', 'figcaption'}:
            self._heading = True
            self.heading = ''
        if tag == 'meta':
            source = (attrs.get('property') or attrs.get('name', '')).lower()
            if source in {'og:image', 'og:image:url', 'og:image:secure_url', 'twitter:image', 'twitter:image:src'}:
                self._image(attrs.get('content'), source, attrs)
        if tag in {'img', 'source'}:
            for key in ('src', 'data-src', 'data-original'):
                if tag == 'img':
                    self._image(attrs.get(key), key, attrs)
            variants = []
            for candidate in (attrs.get('srcset', '').split(',') if 'data:' not in attrs.get('srcset', '').lower() else []):
                parts = candidate.strip().split()
                if parts:
                    descriptor = parts[1] if len(parts) == 2 else "1x"
                    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(w|x)", descriptor)
                    score = float(match[1]) if match else 0
                    unit = match[2] if match else ""
                    variants.append((unit, score, parts[0]))
            # Width and density descriptors are separate sets; preserve both.
            for _, _, variant in sorted(variants, key=lambda item: (item[0], -item[1])):
                self._image(variant, 'srcset', attrs)
        if tag in {'audio', 'video'}:
            self._media_parent = tag
            if tag == 'video':
                self._image(attrs.get('poster'), 'video:poster', attrs)
            self._asset(attrs.get('src'), tag)
        if tag in {'source', 'a'}:
            value = attrs.get('src' if tag == 'source' else 'href')
            url = self._url(value)
            if not url:
                return
            path = urlsplit(url).path.lower()
            mime = attrs.get('type', '').lower().split(';', 1)[0]
            if mime == 'application/pdf' or path.endswith('.pdf'):
                self._asset(url, 'pdf')
            elif mime.startswith('video/') or path.endswith(('.mp4', '.mov', '.webm', '.mkv')):
                self._asset(url, 'video')
            elif mime.startswith('audio/') or path.endswith(('.mp3', '.wav', '.flac', '.ogg', '.m4a')):
                self._asset(url, 'audio')
            elif tag == 'source' and self._media_parent:
                self._asset(url, self._media_parent)
            elif 'download' in attrs:
                self._asset(url, 'file')

    def handle_endtag(self, tag):
        if self._hidden:
            if tag == self._hidden[-1]:
                self._hidden.pop()
            return
        if tag == self._media_parent:
            self._media_parent = None
        if tag == 'title':
            self._title = False
        if tag in {'h1', 'h2', 'h3', 'figcaption'}:
            self._heading = False

    def handle_data(self, value):
        if not self._hidden:
            if self._title:
                self.title = (self.title + value)[:300]
            if self._heading:
                self.heading = (self.heading + value)[:300]

    def result(self):
        images = sorted(self.images.values(), key=lambda item: 0 if item.source.startswith(('og:', 'twitter:')) else 1)
        return tuple(images), tuple(self.assets.values())
