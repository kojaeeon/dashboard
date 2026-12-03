from io import BytesIO

from PIL import Image, ImageChops

from app.testing.screenshot import ADDRESS_BAR_HEIGHT, evidence_url, write_evidence_screenshot


def test_address_bar_adds_visible_url_without_changing_screenshot_pixels(tmp_path):
    original = Image.new('RGB', (440, 80), '#28b4aa')
    original.putpixel((4, 8), (0, 0, 0))
    png = BytesIO()
    original.save(png, format='PNG')
    path = tmp_path / 'evidence.png'
    url = 'https://internal.example/view?id=17#details'
    write_evidence_screenshot(png.getvalue(), path, url)

    with Image.open(path) as evidence:
        assert evidence.size == (440, 80 + ADDRESS_BAR_HEIGHT)
        assert evidence.info['Page URL'] == url
        header = evidence.crop((20, 12, 415, 31))
        assert any(pixel == (24, 40, 61) for _, pixel in header.getcolors(header.width * header.height))
        screenshot = evidence.crop((0, ADDRESS_BAR_HEIGHT, 440, 80 + ADDRESS_BAR_HEIGHT))
        assert ImageChops.difference(original, screenshot).getbbox() is None


def test_address_bar_masks_userinfo_and_tokens_but_keeps_route():
    assert evidence_url('https://user:pass@internal.example:8080/q?p=a%2Bb&Access%5Ftoken=secret'
                        '#/app?x=2&code=sensitive') == (
        'https://internal.example:8080/q?p=a%2Bb&Access%5Ftoken=[redacted]#/app?x=2&code=[redacted]')
    assert evidence_url('about:blank') == 'about:blank'
    assert evidence_url('data:text/html,private') == 'data:'
