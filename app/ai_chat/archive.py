"""Search completed AI conversations in the local SQLite database."""
from bisect import bisect_left, bisect_right
from datetime import datetime, timezone
from html import escape
from unicodedata import normalize

from app.ai_chat.picker import fold

SCOPES = {'all': '전체', 'title': '제목', 'question': '질문', 'answer': '답변'}
RESULT_PAGE = 40
MAX_QUERY = 200


def find_chats(db, query, scope='all', limit=RESULT_PAGE):
    if scope not in SCOPES:
        raise ValueError('Invalid search scope')
    q = fold((query or '').strip()[:MAX_QUERY])
    params = dict(q=q, title=int(scope in ('all', 'title')),
                  question=int(scope in ('all', 'question')),
                  answer=int(scope in ('all', 'answer')), limit=limit)
    with db.connect() as con:
        con.create_function('ai_fold', 1, fold, deterministic=True)
        return list(con.execute("""
            WITH candidates AS (
                SELECT t.id, t.title, t.updated_at,
                       (SELECT id FROM ai_chat_turns WHERE thread_id=t.id
                        ORDER BY id DESC LIMIT 1) AS recent_id,
                       CASE WHEN :q <> '' AND (:question OR :answer) THEN (
                           SELECT id FROM ai_chat_turns
                           WHERE thread_id=t.id AND
                              ((:question AND instr(ai_fold(question), :q) > 0) OR
                               (:answer AND instr(ai_fold(answer), :q) > 0))
                           ORDER BY id DESC LIMIT 1
                       ) END AS hit_id
                  FROM ai_chat_threads t
            )
            SELECT c.id, c.title, c.updated_at, c.hit_id, COUNT(*) OVER () AS total,
                   CASE WHEN h.id IS NULL THEN 'title'
                        WHEN :question AND instr(ai_fold(h.question), :q)>0 THEN 'question'
                        ELSE 'answer' END AS kind,
                   CASE WHEN h.id IS NULL THEN c.title
                        WHEN :question AND instr(ai_fold(h.question), :q)>0 THEN h.question
                        ELSE h.answer END AS text
              FROM candidates c LEFT JOIN ai_chat_turns h ON h.id=c.hit_id
             WHERE :q='' OR h.id IS NOT NULL OR (:title AND instr(ai_fold(c.title), :q)>0)
             ORDER BY c.recent_id DESC, c.id DESC LIMIT :limit
        """, params))


def excerpt(text, query, radius=44):
    """Return safe text fragments around a Unicode case-insensitive match."""
    plain = normalize('NFKC', text)
    q = fold((query or '').strip()[:MAX_QUERY])
    i = plain.casefold().find(q) if q else -1
    if i < 0:
        return plain[:radius * 2] + ('…' if len(plain) > radius * 2 else ''), '', ''
    offsets = [0]
    for char in plain:
        offsets.append(offsets[-1] + len(char.casefold()))
    start = bisect_right(offsets, i) - 1
    finish = bisect_left(offsets, i + len(q))
    left = max(0, start - radius)
    right = min(len(plain), finish + radius)
    return ('…' if left else '') + plain[left:start], plain[start:finish], (
        plain[finish:right] + ('…' if right < len(plain) else ''))


def local_stamp(stamp):
    try:
        return datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc).astimezone().strftime('%m/%d %H:%M')
    except (TypeError, ValueError):
        return ''


def archive_dialog(db, select):
    from nicegui import ui

    limit = RESULT_PAGE

    def choose(row):
        dialog.close()
        select(row['id'], row['hit_id'], row['kind'])

    def refresh():
        rows = find_chats(db, query.value, scope.value, limit)
        total = rows[0]['total'] if rows else 0
        summary.set_text(f'{total:,}개 · 최신순')
        results.clear()
        with results:
            if not rows:
                ui.label('검색 결과가 없어요.' if (query.value or '').strip() else '아직 저장된 대화가 없어요.')
            for row in rows:
                before, hit, after = excerpt(row['text'], query.value)
                with ui.item(on_click=lambda _, row=row: choose(row)).props('clickable').classes('w-full'):
                    with ui.item_section():
                        ui.item_label(row['title']).classes('font-medium break-all')
                        if (query.value or '').strip():
                            with ui.row().classes('items-baseline gap-2 w-full'):
                                ui.label(SCOPES[row['kind']]).classes('text-xs opacity-70')
                                middle = f'<mark>{escape(hit)}</mark>' if hit else ''
                                ui.html(escape(before) + middle + escape(after), sanitize=True).classes(
                                    'text-sm whitespace-pre-wrap break-all')
                    with ui.item_section().props('side'):
                        ui.label(local_stamp(row['updated_at'])).classes('text-xs')
                        ui.label('메시지로 ↗' if row['hit_id'] else '대화 열기').classes('text-xs')
            if total > limit:
                ui.button('더 보기', on_click=more).props('flat')

    def more():
        nonlocal limit
        limit += RESULT_PAGE
        refresh()

    def changed():
        nonlocal limit
        limit = RESULT_PAGE
        refresh()

    with ui.dialog() as dialog, ui.card().classes('w-full max-w-2xl gap-3'):
        with ui.row().classes('w-full items-center justify-between'):
            ui.label('이전 대화 검색').classes('text-lg font-bold')
            ui.button('닫기', on_click=dialog.close).props('flat')
        query = ui.input(placeholder='제목, 질문, 답변 검색', on_change=lambda _: changed()).props(
            'outlined dense clearable autofocus maxlength=200 debounce=180').classes('w-full')
        with ui.row().classes('w-full items-center justify-between'):
            scope = ui.toggle(SCOPES, value='all', on_change=lambda _: changed())
            summary = ui.label('').classes('text-sm opacity-70')
        with ui.scroll_area().classes('w-full h-96'):
            results = ui.list().props('separator').classes('w-full')

    def open_dialog():
        query.set_value('')
        scope.set_value('all')
        changed()
        dialog.open()

    return open_dialog
