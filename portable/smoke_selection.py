"""Check the real WebView2 document for the native selection setting."""
import asyncio
from multiprocessing import freeze_support
import sys


def main():
    from nicegui import app
    from app.main import run

    result = False

    async def check(_):
        nonlocal result
        window = app.native.main_window
        try:
            result = await asyncio.wait_for(window.evaluate_js("""(() => {
                const node = document.createElement('p');
                node.textContent = 'Before: copy only this part. After.';
                document.body.appendChild(node);
                const brand = document.querySelector('img.brand-symbol');
                const allowed = brand?.getAttribute('src') === '/assets/red-dash.svg' &&
                    getComputedStyle(node).userSelect !== 'none' &&
                    getComputedStyle(document.body).userSelect !== 'none';
                node.remove();
                return allowed;
            })()"""), timeout=12) is True
        finally:
            window.destroy()

    app.native.on('loaded', check)
    run(native=True, native_port=int(sys.argv[1]))
    if not result:
        raise SystemExit('Brand mark or text selection is missing in the native WebView2 document')
    print('Native WebView2 shows the brand mark and allows text selection.')


if __name__ == '__main__':
    freeze_support()
    main()
