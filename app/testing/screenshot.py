"""Render an address bar above captured pixels without modifying the tested page."""
from io import BytesIO
import re
from urllib.parse import quote, unquote_plus, urlsplit, urlunsplit

from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

ADDRESS_BAR_HEIGHT = 46
_SECRET_QUERY_KEYS = {
    'access_token', 'api_key', 'apikey', 'auth', 'auth_token', 'authorization', 'code',
    'credential', 'id_token', 'key', 'password', 'refresh_token', 'session', 'session_id',
    'sid', 'signature', 'sig', 'token', 'x-amz-credential', 'x-amz-security-token', 'x-amz-signature',
}


def _mask_parameters(text):
    parts = re.split(r'([&?;])', text)
    for i in range(0, len(parts), 2):
        name, sep, _ = parts[i].partition('=')
        if sep and unquote_plus(name).casefold() in _SECRET_QUERY_KEYS:
            parts[i] = f'{name}=[redacted]'
    return ''.join(parts)


def evidence_url(url):
    parts = urlsplit(url)
    if parts.scheme == 'about':
        return 'about:blank' if parts.path == 'blank' else 'about:'
    if parts.scheme not in {'http', 'https'}:
        return f'{parts.scheme}:' if parts.scheme else ''
    return urlunsplit((parts.scheme, parts.netloc.rsplit('@', 1)[-1], parts.path,
                       _mask_parameters(parts.query), _mask_parameters(parts.fragment)))


def _fit(text, font, available):
    if font.getlength(text) <= available:
        return text
    if font.getlength('...') > available:
        return ''
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if font.getlength(text[:middle] + '...') <= available:
            low = middle
        else:
            high = middle - 1
    return text[:low] + '...'


def write_evidence_screenshot(png, path, url):
    address = evidence_url(url)
    # Browser URLs are usually already escaped. Escape other characters so the
    # bundled font works consistently on both offline Windows and Linux.
    display = quote(address, safe=":/?#[]@!$&'()*+,;=%-._~") or 'No page URL'
    with Image.open(BytesIO(png)) as screenshot:
        width, height = screenshot.size
        result = Image.new('RGB', (width, height + ADDRESS_BAR_HEIGHT), '#e9eef5')
        result.paste(screenshot, (0, ADDRESS_BAR_HEIGHT))
        draw = ImageDraw.Draw(result)
        draw.line((0, ADDRESS_BAR_HEIGHT - 1, width, ADDRESS_BAR_HEIGHT - 1), fill='#c7d2e0')
        if width >= 24:
            draw.rounded_rectangle((8, 7, width - 9, 37), radius=12, fill='#ffffff', outline='#c7d2e0')
            font = ImageFont.load_default(size=15)
            x = 20 if width >= 64 else 12
            text = _fit(display, font, width - x - (12 if width >= 64 else 10))
            draw.text((x, 22), text, font=font, fill='#18283d', anchor='lm')
        meta = PngImagePlugin.PngInfo()
        meta.add_itxt('Page URL', address)
        result.save(path, format='PNG', pnginfo=meta)
