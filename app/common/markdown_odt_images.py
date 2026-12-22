"""Resolve ODT images without issuing network requests from the server."""
from base64 import b64decode
from io import BytesIO
import os
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from PIL import Image, ImageOps

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 24 * 1024 * 1024
MAX_PIXELS = 24_000_000
FORMATS = ('PNG', 'JPEG', 'GIF', 'WEBP', 'BMP')


def web_image_url(src):
    try:
        url = urlsplit(src)
        return url.scheme in {'http', 'https'} and bool(url.hostname) and url.username is None
    except ValueError:
        return False


def _base64_image(value):
    if len(value) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
        return b''
    return b64decode(value, validate=True)


class OdtImages:
    def __init__(self, base_directory=None, web_images=None, *, image_directory=None):
        self.base_directory = Path(base_directory).resolve() if base_directory is not None else None
        self.image_directory = Path(image_directory).resolve() if image_directory is not None else None
        self.web_images = web_images or {}
        self.cache = {}
        self.total_bytes = 0
        self.missing = 0

    def _read(self, src):
        if src.lower().startswith('data:image/'):
            header, _, value = src.partition(',')
            if header.lower().endswith(';base64'):
                return _base64_image(value)
            return b''
        if web_image_url(src):
            return _base64_image(self.web_images.get(src) or '')
        path = self._local_path(src)
        if path is None:
            return b''
        with path.open('rb') as stream:
            return stream.read(MAX_IMAGE_BYTES + 1)

    def _local_path(self, src):
        url = urlsplit(src)
        drive_path = os.name == 'nt' and bool(re.match(r'^[a-z]:[/\\]', unquote(src), re.I))
        if url.netloc or (url.scheme not in ('', 'file') and not drive_path):
            return None
        raw = unquote(re.split(r'[?#]', src, maxsplit=1)[0] if drive_path else url.path).replace('\\', '/')
        if url.scheme == 'file' and os.name == 'nt' and re.match(r'^/[a-z]:/', raw, re.I):
            raw = raw[1:]
        if not raw or raw.startswith('//'):
            return None

        # At the Markdown page root, the browser sends all three spellings
        # to the same static image route. Prefer that file to match PDF output.
        if not url.scheme and not drive_path:
            prefix = next((p for p in ('/images/', './images/', 'images/') if raw.startswith(p)), None)
            if prefix is not None:
                root = self.image_directory
                asset = Path(raw.removeprefix(prefix))
                if root is not None and not asset.anchor:
                    static_image = self._allowed_image_path(root / asset, root)
                    if static_image is not None:
                        return static_image
                if prefix.startswith('/'):
                    return None

        root = self.base_directory
        if root is None:
            return None
        candidate = Path(raw)
        if not candidate.is_absolute():
            if candidate.anchor or url.scheme:
                return None
            candidate = root / candidate
        return self._allowed_image_path(candidate, root)

    @staticmethod
    def _allowed_image_path(candidate, root):
        if not candidate.is_relative_to(root) or '..' in candidate.relative_to(root).parts:
            return None
        if os.name == 'nt' and any(':' in part or Path(part).is_reserved()
                                 for part in candidate.relative_to(root).parts):
            return None
        path = candidate.resolve()
        return path if path.is_relative_to(root) and path.is_file() else None

    def _load(self, src):
        try:
            data = self._read(src)
            if not data or len(data) > MAX_IMAGE_BYTES:
                return None
            with Image.open(BytesIO(data), formats=FORMATS) as image:
                width, height = image.size
                if not width or not height or width * height > MAX_PIXELS:
                    return None
                image.load()
                if image.format == 'JPEG' and image.getexif().get(274, 1) == 1:
                    mime = 'image/jpeg'
                elif image.format == 'PNG':
                    mime = 'image/png'
                else:
                    normalized = ImageOps.exif_transpose(image).convert('RGBA')
                    width, height = normalized.size
                    output = BytesIO()
                    normalized.save(output, format='PNG')
                    data, mime = output.getvalue(), 'image/png'
            if len(data) <= MAX_IMAGE_BYTES and self.total_bytes + len(data) <= MAX_TOTAL_BYTES:
                self.total_bytes += len(data)
                return data, mime, width, height
        except (OSError, ValueError, SyntaxError, RuntimeError, Image.DecompressionBombError):
            pass
        return None

    def get(self, document, src):
        if src not in self.cache:
            asset = self._load(src)
            if asset is None:
                self.cache[src] = None
            else:
                data, mime, width, height = asset
                self.cache[src] = document.addPictureFromString(data, mime), width, height
        result = self.cache[src]
        if result is None:
            self.missing += 1
        return result
