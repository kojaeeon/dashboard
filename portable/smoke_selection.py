"""Check drag selection in the actual Windows WebView2 and copy to its clipboard."""
import subprocess
import sys
import time
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect

origin = f'http://127.0.0.1:{int(sys.argv[1])}'
end = time.monotonic() + 25
while True:
    try:
        with urlopen(origin + '/json/version', timeout=1):
            break
    except OSError:
        if time.monotonic() > end:
            raise
        time.sleep(.25)

text = 'copy only this part'
with sync_playwright() as playwright:
    browser = playwright.chromium.connect_over_cdp(origin, timeout=15_000)
    ctx = browser.contexts[0]
    page = next(p for p in ctx.pages if p.url.startswith('http://127.0.0.1:'))
    page.bring_to_front()
    page.get_by_role('tab', name='AI Chat').click()
    page.get_by_role('combobox', name='최근 대화').click()
    page.get_by_role('option', name='Selection smoke').click()
    answer = page.get_by_text('Before: copy only this part. After.', exact=True)
    expect(answer).to_be_visible()
    answer.scroll_into_view_if_needed()
    x1, y, x2 = answer.evaluate("""(el, text) => {
        const node = el.firstChild;
        const start = node.textContent.indexOf(text);
        const range = document.createRange();
        range.setStart(node, start);
        range.setEnd(node, start + text.length);
        const rect = range.getBoundingClientRect();
        return [rect.left + .3, rect.top + rect.height / 2, rect.right - .3];
    }""", text)
    page.mouse.move(x1, y)
    page.mouse.down()
    page.mouse.move(x2, y, steps=20)
    page.mouse.up()
    assert page.evaluate('getSelection().toString()') == text, 'Native partial selection failed'
    page.keyboard.press('Control+c')
    copied = subprocess.check_output(
        ['pwsh', '-NoProfile', '-Command', 'Get-Clipboard -Raw'], text=True).strip()
    assert copied == text, 'Native clipboard did not contain only the selection'
    print('Native WebView2: AI Chat drag and Ctrl+C copied precisely the selected text.')
