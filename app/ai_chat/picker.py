"""Literal, case-insensitive substring matching for local AI Chat pickers."""
from unicodedata import normalize


def fold(text):
    return normalize('NFKC', text).casefold()


def matching(options, query):
    needle = fold((query or '').strip())
    return [(key, title, detail) for key, title, detail in options
            if needle in fold(title) or needle in fold(detail)]


def search_dialog(title, placeholder, options, active_key, on_pick, empty_text):
    """Open a keyboard-focusable, paginated NiceGUI dialog."""
    from nicegui import ui

    page_size = 40
    limit = page_size

    def select(key):
        dialog.close()
        on_pick(key)

    def refresh():
        found = matching(options(), query.value)
        summary.set_text(f'{len(found):,}개')
        results.clear()
        with results:
            if not found:
                ui.label('검색 결과가 없어요.' if (query.value or '').strip() else empty_text)
            for key, label, detail in found[:limit]:
                with ui.item(on_click=lambda _, key=key: select(key)).props(
                        'active' if key == active_key() else '').classes('w-full') as row:
                    row.props('clickable')
                    with ui.item_section():
                        ui.item_label(label).classes('break-all')
                        if detail:
                            ui.item_label(detail).props('caption').classes('break-all')
                    if key == active_key():
                        with ui.item_section().props('side'):
                            ui.icon('check')
            if len(found) > limit:
                ui.button('더 보기', on_click=more).props('flat')
        return found

    def more():
        nonlocal limit
        limit += page_size
        refresh()

    def changed():
        nonlocal limit
        limit = page_size
        refresh()

    def enter():
        found = matching(options(), query.value)
        # Do not silently pick for ambiguous names.
        if len(found) == 1:
            select(found[0][0])

    with ui.dialog() as dialog, ui.card().classes('w-full max-w-2xl gap-3'):
        with ui.row().classes('w-full items-center justify-between'):
            ui.label(title).classes('text-lg font-bold')
            ui.button('닫기', on_click=dialog.close).props('flat')
        query = ui.input(placeholder=placeholder, on_change=lambda _: changed()).props(
            'outlined dense clearable autofocus').classes('w-full')
        query.on('keydown.enter', enter)
        summary = ui.label('').classes('text-sm text-gray-500')
        with ui.scroll_area().classes('w-full h-80'):
            results = ui.list().props('separator').classes('w-full')

    def open_picker():
        query.set_value('')
        changed()
        dialog.open()

    return open_picker
