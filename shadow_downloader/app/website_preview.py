"""Inspect links published in a single HTML page without running its scripts."""
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import PurePosixPath
import re
from time import monotonic
from urllib.parse import urldefrag, urljoin, urlsplit

import requests

from .workers import Worker, valid_url

MEDIA_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv", ".mp3", ".m4a", ".aac", ".m3u8", ".mpd", ".ogg"}
STREAM_TYPES = {"application/vnd.apple.mpegurl", "application/x-mpegurl", "application/dash+xml"}
KINDS = {"Page": 0, "Embed": 1, "Media": 2}
MAX_BYTES = 3 * 1024 * 1024


@dataclass(frozen=True)
class WebsiteLink:
    title: str
    url: str
    kind: str


@dataclass(frozen=True)
class WebsitePreview:
    url: str
    title: str
    links: tuple[WebsiteLink, ...]


def media_path(url):
    return PurePosixPath(urlsplit(url).path).suffix.lower() in MEDIA_SUFFIXES


class PageLinks(HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.host = urlsplit(base).hostname
        self.links = {}
        self.title = ""
        self.in_title = False
        self.anchor = None
        self.media_depth = 0

    def resolve(self, value):
        if not value:
            return ""
        try:
            url = urldefrag(urljoin(self.base, value.strip()))[0]
            return url if valid_url(url) else ""
        except ValueError:
            return ""

    def add(self, url, title, kind):
        if not url or (kind == "Page" and (url == self.base or urlsplit(url).hostname != self.host)):
            return
        label = " ".join((title or "").split())
        existing = self.links.get(url)
        if existing is None or KINDS[kind] > KINDS[existing.kind] or (kind == existing.kind and label and existing.title == url):
            self.links[url] = WebsiteLink(label or url, url, kind)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "title":
            self.in_title = True
        elif tag == "a":
            self.flush_anchor()
            self.anchor = [self.resolve(attrs.get("href")), [], attrs.get("title") or attrs.get("aria-label")]
        elif tag == "img" and self.anchor and attrs.get("alt"):
            self.anchor[1].append(attrs["alt"])
        elif tag in {"video", "audio", "source", "iframe", "embed"}:
            if tag in {"video", "audio"}:
                self.media_depth += 1
            url = self.resolve(attrs.get("src") or attrs.get("data-src"))
            mime = (attrs.get("type") or "").lower()
            if (tag in {"video", "audio"} or (tag == "source" and self.media_depth)
                    or mime.startswith(("video/", "audio/")) or mime in STREAM_TYPES or (url and media_path(url))):
                self.add(url, attrs.get("title"), "Media")
            elif tag in {"iframe", "embed"}:
                self.add(url, attrs.get("title"), "Embed")
        elif tag == "meta":
            name = (attrs.get("property") or attrs.get("name") or "").lower()
            if name in {"og:video", "og:video:url", "og:video:secure_url", "og:audio", "twitter:player:stream", "twitter:player"}:
                url = self.resolve(attrs.get("content"))
                if url:
                    kind = "Media" if media_path(url) or name == "twitter:player:stream" or name == "og:audio" else "Embed"
                    self.add(url, "", kind)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        elif tag == "a":
            self.flush_anchor()
        elif tag in {"video", "audio"}:
            self.media_depth = max(0, self.media_depth - 1)

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if self.anchor:
            self.anchor[1].append(data)

    def flush_anchor(self):
        if self.anchor:
            url, parts, fallback = self.anchor
            if url:
                self.add(url, " ".join(parts).strip() or fallback, "Media" if media_path(url) else "Page")
            self.anchor = None


def parse_page(url, html):
    parser = PageLinks(urldefrag(url)[0])
    parser.feed(html)
    parser.close()
    parser.flush_anchor()
    links = tuple(sorted(parser.links.values(), key=lambda item: -KINDS[item.kind]))
    return WebsitePreview(url, " ".join(parser.title.split()) or url, links)


def scan_website(url, checkpoint):
    if not valid_url(url):
        raise ValueError("Paste a valid HTTP or HTTPS website URL.")
    deadline = monotonic() + 25
    with requests.get(url, stream=True, timeout=(8, 8),
                      headers={"User-Agent": "Mozilla/5.0 ShadowDownloader/1.0"}) as response:
        response.raise_for_status()
        checkpoint()
        if not valid_url(response.url):
            raise ValueError("The website redirected to an unsupported address.")
        content_type = response.headers.get("Content-Type", "")
        mime = content_type.split(";", 1)[0].strip().lower()
        if (mime.startswith(("video/", "audio/")) or mime in STREAM_TYPES
                or (mime in {"", "application/octet-stream"} and media_path(response.url))):
            item = WebsiteLink(response.url, response.url, "Media")
            return WebsitePreview(response.url, response.url, (item,))
        if mime and mime not in {"text/html", "application/xhtml+xml", "text/plain"}:
            raise ValueError("This URL did not return an HTML page or recognized media.")
        body = bytearray()
        for chunk in response.iter_content(chunk_size=16384):
            checkpoint()
            if monotonic() > deadline:
                raise TimeoutError("The website took too long to respond.")
            body.extend(chunk)
            if len(body) > MAX_BYTES:
                raise ValueError("This page is too large to preview. Try an individual episode page.")
        meta = re.search(rb'<meta\b[^>]{0,512}\bcharset\s*=\s*["\']?([a-zA-Z0-9_-]+)', body[:10240], re.IGNORECASE)
        if "charset=" in content_type.lower() and response.encoding:
            encoding = response.encoding
        else:
            encoding = meta[1].decode("ascii") if meta else "utf-8-sig"
        try:
            html = body.decode(encoding, errors="replace")
        except LookupError:
            html = body.decode("utf-8-sig", errors="replace")
        return parse_page(response.url, html)


class WebsitePreviewWorker(Worker):
    def __init__(self, url):
        super().__init__(None)
        self.url = url

    def execute(self):
        preview = scan_website(self.url, self.control.checkpoint)
        self.events.result.emit("Finished", preview, "")
