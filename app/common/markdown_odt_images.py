"""Resolve ODT images without issuing network requests from the server."""
from base64 import b64decode
from io import BytesIO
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
    def __init__(self, base_directory=None, web_images=None):
        self.base_directory = Path(base_directory).resolve() if base_directory is not None else None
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
        if self.base_directory is None:
            return b''

        url = urlsplit(src)
        relative = Path(unquote(url.path))
        if url.scheme or url.netloc or relative.anchor:
            return b''
        path = (self.base_directory / relative).resolve()
        if not path.is_relative_to(self.base_directory) or not path.is_file():
            return b''
        with path.open('rb') as stream:
            return stream.read(MAX_IMAGE_BYTES + 1)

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
