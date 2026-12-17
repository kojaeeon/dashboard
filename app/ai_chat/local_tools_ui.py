"""Local tool cards: presentation only, never coupled to chat transport or history."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sqlite3
from pathlib import Path

from nicegui import ui

from app.ai_chat import catalog_export
from app.ai_chat.local_catalog import Catalog, CatalogError, Db2Source, SQLiteSource, crud
from app.common.db2_query import FACTORY_ENV, _connect
from app.runtime import data_root, workspace_root


def copy_button(label, content, props='outline'):
    button = ui.button(label, icon='content_copy').props(props)
    script = """
        async () => {
            const content = COPY_CONTENT;
            let copied = false;
            try {
                await navigator.clipboard.writeText(content);
                copied = true;
            } catch (_) {
                const element = document.createElement('textarea');
                element.value = content;
                element.style.cssText = 'position:fixed;opacity:0;pointer-events:none';
                document.body.append(element);
                try {
                    element.select();
                    copied = document.execCommand('copy');
                } catch (_) { /* handled below */ }
                finally { element.remove(); }
            }
            const notify = globalThis.Quasar?.Notify;
            if (notify) notify.create({message: copied ? '복사했어요.' : '복사하지 못했어요. 내용을 선택해 복사하세요.',
                                       color: copied ? 'positive' : 'negative', timeout: 1300});
        }
    """
    payload = json.dumps(content).replace('<', '\\u003c')
    button.on('click', js_handler=script.replace('COPY_CONTENT', payload))
    return button


def configured_catalog_sources():
    result = {}
    factory = (
        os.getenv('DASHBOARD_CODEGEN_DB2_CONNECT', '').strip()
        or os.getenv(FACTORY_ENV, '').strip()
    )
    if factory:
        profile = os.getenv('DASHBOARD_LOCAL_TOOLS_DB2_PROFILE', '').strip()
        key = hashlib.sha256(f'{factory}\0{profile}'.encode()).hexdigest()[:24]
        result['DB2'] = Db2Source(lambda: _connect(factory), key=f'db2-{key}')
    # Registered profiles are aliases plus existing module:function factories, never credentials.
    try:
        extras = json.loads(os.getenv('DASHBOARD_LOCAL_TOOLS_DB2_PROFILES', '') or '{}')
    except ValueError:
        extras = {}
    if isinstance(extras, dict):
        for label, registered_factory in list(extras.items())[:30]:
            if not isinstance(registered_factory, str) or not isinstance(label, str):
                continue
            label, registered_factory = label.strip()[:65], registered_factory.strip()
            if not label or label in result or label.casefold() == 'sqlite' or not registered_factory:
                continue
            key = hashlib.sha256(f'{registered_factory}\0{label}'.encode()).hexdigest()[:24]
            result[label] = Db2Source(lambda factory=registered_factory: _connect(factory), key=f'db2-{key}')
    sqlite_path = os.getenv('DASHBOARD_LOCAL_TOOLS_SQLITE', '').strip()
    if sqlite_path:
        path = Path(sqlite_path).expanduser()
        result['SQLite'] = SQLiteSource(path if path.is_absolute() else workspace_root() / path)
    return result


def catalog_profile_label(label):
    if label == 'DB2':
        return os.getenv('DASHBOARD_LOCAL_TOOLS_DB2_PROFILE', '').strip() or label
    return label


def _metadata_grid(snapshot):
    ui.label(f'{snapshot.table.schema}.{snapshot.table.name}').classes('text-lg font-bold')
    if snapshot.remarks:
        ui.label(snapshot.remarks).classes('text-sm break-words whitespace-pre-wrap')
    if not snapshot.details_loaded:
        ui.label('이전 형식의 저장본입니다. 새로고침하면 설명과 길이 정보를 읽어와요.').classes('text-sm text-orange-700')
    with ui.row().classes('w-full items-center gap-2'):
        query = ui.input('컬럼명·설명 필터').props('dense clearable').classes('grow min-w-40')
        copy_button('컬럼명 복사', ', '.join(col.name for col in snapshot.columns), 'outline dense')
        copy_button('표 복사', catalog_export.as_text(snapshot, 'tsv'), 'outline dense')

        def download(format):
            encoding = 'utf-8-sig' if format == 'csv' else 'utf-8'
            media_type = 'text/csv' if format == 'csv' else 'text/markdown'
            ui.download.content(catalog_export.as_text(snapshot, format).encode(encoding),
                                catalog_export.filename(snapshot, format), media_type)

        ui.button('CSV 내보내기', icon='download', on_click=lambda: download('csv')).props('outline dense')
        ui.button('Markdown 내보내기', icon='download', on_click=lambda: download('md')).props('outline dense')
    ui.label('복사·내보내기는 필터와 관계없이 모든 컬럼을 포함해요.').classes('text-xs text-gray-500')
    definitions = [
        {'name': key, 'field': key, 'label': label, 'sortable': True,
         'align': 'right' if key in {'position', 'length', 'scale', 'key'} else 'left',
         'style': 'white-space: normal; min-width: 12rem; overflow-wrap: anywhere;' if key in {'remarks', 'default'} else ''}
        for key, label in catalog_export.FIELDS
    ]
    source_rows = catalog_export.rows(snapshot)
    grid = ui.table(columns=definitions, rows=source_rows, row_key='position', pagination=25).props(
        'dense flat bordered separator=horizontal rows-per-page-options="[25,50,100]"'
    ).classes('w-full')

    def filter_changed(event):
        term = str(event.value or '').strip().casefold()
        grid.rows = [row for row in source_rows if term in row['name'].casefold() or term in row['remarks'].casefold()]
        grid.pagination = {**grid.pagination, 'page': 1}
        grid.update()

    query.on_value_change(filter_changed)

def open_metadata_dialog(snapshot, *, save_metadata=None):
    """Reuse the same metadata viewer in AI Chat and other local tools."""
    with ui.dialog().props('full-width') as dialog, ui.card().classes('w-full max-w-screen-xl max-h-[90vh] overflow-auto'):
        with ui.row().classes('w-full items-center justify-between'):
            ui.label('테이블 메타').classes('text-lg font-bold')
            ui.button(icon='close', on_click=dialog.close).props('flat round aria-label=닫기').mark('table-metadata-close')
        ui.label(f'원본 DB: {snapshot.dialect.upper()} · 카탈로그: {snapshot.catalog_name or "없음"} '
                 f'· 스키마: {snapshot.table.schema} · 조회 시각: {snapshot.synced_at}').classes('text-sm text-gray-500')
        if snapshot.warning:
            ui.label(snapshot.warning).classes('text-sm text-orange-700')
        if save_metadata is not None:
            with ui.row().classes('w-full items-center'):
                save_status = ui.label('').props('aria-live=polite').classes('text-sm')

                async def save():
                    save_btn.disable()
                    try:
                        await asyncio.to_thread(save_metadata)
                        save_status.set_text('로컬 SQLite에 저장했어요.')
                    except CatalogError as exc:
                        save_status.set_text(str(exc))
                    except (OSError, sqlite3.Error):
                        save_status.set_text('저장하지 못했어요. 대시보드 데이터 폴더를 확인하세요.')
                    finally:
                        save_btn.enable()

                save_btn = ui.button('메타 저장', icon='save', on_click=save)
                if snapshot.warning or not snapshot.details_loaded:
                    save_btn.disable()
                    save_status.set_text('최신 메타를 조회한 뒤 저장하세요.')
        _metadata_grid(snapshot)
    dialog.on('hide', lambda: dialog.delete())
    dialog.open()


def catalog_card():
    sources = configured_catalog_sources()
    catalog = Catalog(data_root() / 'local-tools' / 'catalog.sqlite3')
    tables = []
    snapshot = None
    busy = False
    with ui.column().classes('w-full gap-3 p-3'):
        ui.label('DB CRUD 예시').classes('text-lg font-bold')
        ui.label('로컬 도구 결과 · 카탈로그만 조회 · SQL 실행 안 함').classes('text-sm text-gray-500')
        if not sources:
            ui.label(
                'DB2는 기존 DASHBOARD_CODEGEN_DB2_CONNECT 또는 DASHBOARD_DB2_CONNECT를 사용해요. '
                'SQLite는 DASHBOARD_LOCAL_TOOLS_SQLITE에 파일 경로를 지정하세요. 설정 후 앱을 다시 시작하세요.'
            ).classes('text-sm')
            return
        with ui.row().classes('w-full items-center gap-2'):
            engine = ui.select(list(sources), value=next(iter(sources)), label='연결').classes('min-w-32')
            schema = ui.input('스키마 (선택)').props('maxlength=128 dense').classes('w-36')
            keyword = ui.input('테이블명 일부').props('maxlength=128 dense').classes('grow min-w-36')
            search_btn = ui.button('테이블 검색', icon='search')
        with ui.row().classes('w-full items-center gap-2'):
            offline = ui.switch('저장본만', value=False)
            table = ui.select({}, label='테이블 선택').classes('grow min-w-40')
            load_btn = ui.button('메타 조회')
            refresh_btn = ui.button('새로고침', icon='refresh').props('outline')
        status = ui.label('테이블 이름으로 검색하세요.').props('aria-live=polite').classes('text-sm')
        optional = ui.switch('기본값이 있는 컬럼도 INSERT에 포함', value=False)
        optional.set_visibility(False)
        result = ui.column().classes('w-full gap-2')

    def clear():
        nonlocal snapshot
        snapshot = None
        optional.set_visibility(False)
        result.clear()

    def reset():
        tables.clear()
        table.set_options({}, value=None)
        clear()
        status.set_text('테이블을 다시 검색하세요.')

    def controls(disabled):
        for element in (engine, schema, keyword, search_btn, offline, table, load_btn, refresh_btn):
            element.set_enabled(not disabled)
        refresh_btn.set_enabled(not disabled and not offline.value)

    async def search():
        nonlocal busy
        if busy:
            return
        busy = True
        controls(True)
        reset()
        status.set_text('테이블 검색 중…')
        try:
            found = await asyncio.to_thread(
                catalog.search, sources[engine.value], keyword.value or '', schema.value or '',
                cached_only=offline.value, limit=30,
            )
            tables.extend(found)
            table.set_options({i: f'{item.schema}.{item.name}' for i, item in enumerate(tables)}, value=None)
            status.set_text(f'{len(tables)}개 · 최대 30개 표시' if tables else '일치하는 테이블이 없어요.')
        except CatalogError as exc:
            status.set_text(str(exc))
        except (OSError, ValueError, sqlite3.Error):
            status.set_text('테이블 목록을 읽지 못했어요. 연결 설정 또는 로컬 저장소를 확인하세요.')
        finally:
            busy = False
            controls(False)

    async def load(refresh=False):
        nonlocal busy, snapshot
        index = table.value
        if busy or not isinstance(index, int) or not 0 <= index < len(tables):
            return
        busy = True
        controls(True)
        clear()
        status.set_text('컬럼과 키 정보 읽는 중…')
        try:
            source, table_ref = sources[engine.value], tables[index]
            if offline.value:
                # A cache-only request must not open an external connection.
                snapshot = await asyncio.to_thread(catalog.load, source, table_ref, cached_only=True)
            else:
                snapshot = await asyncio.to_thread(catalog.load, source, table_ref, refresh=refresh)
            status.set_text(('저장본' if snapshot.cached else '방금 조회') + f' · {snapshot.synced_at}')
            optional.set_visibility(True)
            draw()
        except CatalogError as exc:
            status.set_text(str(exc))
        except (OSError, ValueError, sqlite3.Error):
            status.set_text('메타를 읽지 못했어요. 연결 설정 또는 로컬 저장소를 확인하세요.')
        finally:
            busy = False
            controls(False)

    def draw():
        result.clear()
        if snapshot is None:
            return
        examples = crud(snapshot, include_defaults=optional.value)
        columns = snapshot.columns
        keys = sorted((c for c in columns if c.pk_order), key=lambda c: c.pk_order)
        with result:
            if getattr(snapshot, 'warning', None):
                ui.label(snapshot.warning).classes('text-sm text-orange-700')
            ui.label(f'컬럼 {len(columns)}개 · PK: ' + (', '.join(c.name for c in keys) or '없음')).classes('font-semibold')
            selected, selected_source = snapshot, sources[engine.value]
            profile = catalog_profile_label(engine.value)
            ui.button('메타 보기', icon='table_view', on_click=lambda: open_metadata_dialog(
                selected, save_metadata=lambda: catalog.save_explicit(selected_source, selected, profile)
            )).props('outline no-caps')
            ui.label('CRUD SQL 예시').classes('font-semibold mt-2')
            with ui.tabs().classes('w-full') as tabs:
                select_tab = ui.tab('SELECT')
                insert_tab = ui.tab('INSERT')
                update_tab = ui.tab('UPDATE')
                delete_tab = ui.tab('DELETE')
            if 'UPDATE' not in examples:
                update_tab.disable()
            if 'DELETE' not in examples:
                delete_tab.disable()
            if not keys:
                ui.label('PK를 확인할 수 없어 UPDATE와 DELETE 예시를 만들지 않아요.').classes('text-sm')
            def example(label):
                e = examples.get(label)
                if e is None:
                    ui.label('안전하게 생성할 수 없는 예시입니다. PK와 수정 가능한 컬럼을 확인하세요.').classes('text-sm')
                    return
                ui.code(e.sql, language='sql').classes('w-full')
                with ui.row().classes('w-full justify-between items-center'):
                    ui.label('바인딩 순서: ' + (', '.join(f'{i}. {name}' for i, name in enumerate(e.bindings, 1)) or '없음')).classes('text-sm')
                    copy_button('SQL 복사', e.sql, 'flat dense')
            with ui.tab_panels(tabs, value=select_tab).classes('w-full'):
                with ui.tab_panel(select_tab):
                    example('SELECT')
                    if 'SELECT ONE' in examples:
                        ui.label('PK 단건 조회').classes('font-semibold')
                        example('SELECT ONE')
                with ui.tab_panel(insert_tab):
                    example('INSERT')
                with ui.tab_panel(update_tab):
                    example('UPDATE')
                with ui.tab_panel(delete_tab):
                    example('DELETE')
                    if 'DELETE CHECK' in examples:
                        ui.label('삭제 대상 확인용 SELECT').classes('font-semibold')
                        example('DELETE CHECK')
            if examples:
                export = '\n\n'.join(f'-- {name}\n{item.sql}' for name, item in examples.items())
                copy_button('전체 SQL 복사', export)

    engine.on_value_change(lambda _: reset())
    offline.on_value_change(lambda _: (reset(), controls(False)))
    table.on_value_change(lambda _: clear())
    optional.on_value_change(lambda _: draw())
    keyword.on('keydown.enter', search, js_handler='e => { if (!e.isComposing && e.keyCode !== 229) emit(); }')
    search_btn.on('click', search)
    load_btn.on('click', load)
    async def refresh():
        await load(True)
    refresh_btn.on('click', refresh)


def document_card(db):
    from html import escape
    import re

    from app.ai_chat.local_documents import LocalDocumentIndex, gather_sources, load_preview
    from app.ai_chat.markdown import COPY_CODE, render_answer

    key = hashlib.sha256(str(db.path.resolve()).encode()).hexdigest()[:16]
    index = None

    def get_index():
        nonlocal index
        if index is None:
            index = LocalDocumentIndex(data_root() / 'local-tools' / f'documents-{key}.sqlite3')
        return index
    policy_key = 'ai_chat.document_index.folder_policies'
    busy = False

    def policies():
        try:
            raw = json.loads(db.setting(policy_key, '{}'))
            return {int(k): v for k, v in raw.items() if v in ('title', 'body', 'off')}
        except (ValueError, TypeError, AttributeError):
            return {}

    with ui.column().classes('w-full gap-3 p-3'):
        ui.label('문서찾기').classes('text-lg font-bold')
        ui.label('로컬 도구 결과 · MD 보기 저장 문서와 등록 폴더만 검색').classes('text-sm text-gray-500')
        with ui.row().classes('w-full items-center gap-2'):
            query = ui.input('문서 검색어').props('maxlength=180 dense').classes('grow')
            find = ui.button('찾기', icon='search')
        with ui.row().classes('w-full items-center gap-2'):
            title = ui.checkbox('제목', value=True)
            group = ui.checkbox('그룹', value=True)
            body = ui.checkbox('본문', value=True)
            order = ui.select({'relevance': '일치도순', 'recent': '최신순'}, value='relevance', label='정렬').classes('w-28')
            group_filter = ui.input('그룹 제한 (선택)').props('dense maxlength=128').classes('grow min-w-32')
        status = ui.label('검색어를 입력하세요.').props('aria-live=polite').classes('text-sm')
        details = ui.label('색인 준비 중').classes('text-xs text-gray-500')
        with ui.expansion('색인 설정', icon='manage_search').classes('w-full'):
            ui.label('등록 폴더는 기본으로 제목만 저장해요. 본문을 켜면 PC의 검색 DB에 텍스트 사본이 저장돼요.').classes('text-sm')
            folder_settings = ui.column().classes('w-full')
            with ui.row().classes('w-full gap-2'):
                update_btn = ui.button('지금 갱신', icon='refresh').props('outline')
                clear_btn = ui.button('색인 비우기', color='negative').props('flat')
        results = ui.column().classes('w-full gap-2')
    with ui.dialog() as viewer, ui.card().classes('w-[min(64rem,92vw)] max-h-[82vh] overflow-auto'):
        with ui.row().classes('w-full justify-between items-center'):
            viewer_title = ui.label('').classes('text-lg font-bold')
            ui.button('닫기', on_click=viewer.close).props('flat')
        ui.label('읽기 전용 · 외부 이미지와 링크는 불러오지 않아요.').classes('text-sm text-gray-500')
        viewer_body = ui.html('', sanitize=True).classes('ai-md-answer w-full')
        viewer_body.on('click', js_handler=COPY_CODE)
    with ui.dialog() as clear_dialog, ui.card():
        ui.label('색인만 비울까요? 저장 문서와 파일은 그대로 남아요.')
        with ui.row():
            ui.button('취소', on_click=clear_dialog.close).props('flat')
            confirm_clear = ui.button('색인만 비우기', color='negative')

    def show_status():
        state = get_index().status()
        stamp = state.get('updated_at')
        engine = 'FTS5' if state.get('fts') else '기본 검색'
        details.set_text(f"{state.get('count', 0):,}건 · {engine} · 갱신 {stamp or '아직 없음'}")

    def configure_rows():
        folder_settings.clear()
        rules = policies()
        with folder_settings:
            for folder in db.folders():
                folder_id = folder['id']
                with ui.row().classes('w-full items-center'):
                    ui.label(Path(folder['path']).name).tooltip(folder['path']).classes('grow break-all')
                    ui.select({'title': '제목만', 'body': '본문까지', 'off': '색인 제외'},
                              value=rules.get(folder_id, 'title'),
                              on_change=lambda e, f=folder_id: set_policy(f, e.value)).classes('w-32')

    async def set_policy(folder_id, value):
        if value not in ('title', 'body', 'off'):
            return
        saved = policies()
        saved[folder_id] = value
        db.set_setting(policy_key, json.dumps(saved))
        results.clear()
        await synchronize()

    async def synchronize():
        nonlocal busy
        if busy:
            return
        busy = True
        find.disable()
        update_btn.disable()
        clear_btn.disable()
        for field in folder_settings.descendants():
            if isinstance(field, ui.select):
                field.disable()
        details.set_text('바뀐 문서 확인 중…')
        try:
            rules = policies()
            await asyncio.to_thread(lambda: get_index().sync(gather_sources(db, rules)))
            show_status()
        except (ValueError, OSError, sqlite3.Error):
            details.set_text('색인을 갱신하지 못했어요. 파일 또는 로컬 저장소를 확인하세요.')
        finally:
            busy = False
            find.enable()
            update_btn.enable()
            clear_btn.enable()
            for field in folder_settings.descendants():
                if isinstance(field, ui.select):
                    field.enable()

    async def open_docs(prefill=''):
        configure_rows()
        if prefill:
            query.set_value(prefill[:180])
        await synchronize()
        if prefill:
            await search()

    async def preview(item):
        try:
            text = await asyncio.to_thread(load_preview, db, item.id, policies())
        except (ValueError, OSError, sqlite3.Error, UnicodeError):
            text = None
        if text is None:
            ui.notify('문서가 이동·삭제되었거나 읽기 정책이 바뀌었어요.', type='warning')
            return
        viewer_title.set_text(item.title)
        viewer_body.set_content(render_answer(text))
        viewer.open()

    def highlighted(snippet, term):
        parts = sorted(set(term.split()), key=len, reverse=True)
        if not parts:
            return escape(snippet)
        split = re.compile('(' + '|'.join(re.escape(part) for part in parts) + ')', re.IGNORECASE)
        return ''.join(f'<mark>{escape(piece)}</mark>' if i % 2 else escape(piece)
                       for i, piece in enumerate(split.split(snippet)))

    async def search():
        if busy:
            return
        raw = (query.value or '').strip()
        fields = tuple(name for name, check in (('title', title), ('group', group), ('body', body)) if check.value)
        if not raw or not fields:
            status.set_text('검색어와 검색 범위를 확인하세요.')
            return
        args = (raw, fields, (group_filter.value or '').strip() or None, order.value)
        find.disable()
        try:
            items = await asyncio.to_thread(get_index().search, raw, fields=fields, group=args[2],
                                            order=args[3], limit=30)
            if args != ((query.value or '').strip(),
                        tuple(n for n, c in (('title', title), ('group', group), ('body', body)) if c.value),
                        (group_filter.value or '').strip() or None, order.value):
                return
            results.clear()
            status.set_text(f'{len(items)}건 · 최대 30건 표시' if items else '검색 결과가 없어요.')
            if not items:
                return
            with results:
                for item in items:
                    with ui.card().classes('w-full gap-1 border'):
                        with ui.row().classes('w-full justify-between items-center'):
                            ui.label(item.title).classes('font-semibold break-all')
                            ui.button('미리보기', icon='visibility',
                                      on_click=lambda hit=item: preview(hit)).props('flat dense')
                        ui.label(f'{item.group or "그룹 없음"} · {item.modified or "수정일 미상"}').classes('text-xs text-gray-500 break-all')
                        if item.snippet:
                            ui.html(highlighted(item.snippet, raw), sanitize=True).classes('text-sm break-all')
                export = '\n'.join(f'- {m.title} · {m.group or "그룹 없음"}' for m in items)
                copy_button('Markdown 복사', export)
        except (ValueError, OSError, sqlite3.Error):
            status.set_text('검색을 완료하지 못했어요. 색인을 갱신한 뒤 다시 검색하세요.')
        finally:
            find.enable()

    async def clear_index():
        if busy:
            return
        clear_dialog.close()
        try:
            await asyncio.to_thread(get_index().clear)
            results.clear()
            status.set_text('색인을 비웠어요. 지금 갱신을 누르면 다시 만들 수 있어요.')
            show_status()
        except (ValueError, OSError, sqlite3.Error):
            status.set_text('색인을 비우지 못했어요.')
    find.on('click', search)
    query.on('keydown.enter', search, js_handler='e => { if (!e.isComposing && e.keyCode !== 229) emit(); }')
    update_btn.on('click', synchronize)
    clear_btn.on('click', clear_dialog.open)
    confirm_clear.on('click', clear_index)
    return open_docs


def tools_panel(db, *, stage_scenario=None):
    """Local tools: only the explicit scenario generation button calls Pi."""
    from app.ai_chat.scenario_ui import scenario_card
    with ui.column().classes('w-full rounded border gap-1') as panel:
        with ui.row().classes('w-full justify-between items-center px-3 pt-2'):
            ui.label('로컬 도구').classes('font-bold')
            ui.button('닫기', icon='close', on_click=lambda: panel.set_visibility(False)).props('flat dense')
        with ui.tabs().classes('w-full') as tabs:
            crud_tab = ui.tab('DB CRUD 예시')
            docs_tab = ui.tab('문서찾기')
            scenario_tab = ui.tab('UI 시나리오 만들기')
        with ui.tab_panels(tabs, value=crud_tab).classes('w-full'):
            with ui.tab_panel(crud_tab).classes('p-1'):
                catalog_card()
            with ui.tab_panel(docs_tab).classes('p-1'):
                open_docs = document_card(db)
            with ui.tab_panel(scenario_tab).classes('p-1'):
                prefill_scenario = scenario_card(db, stage=stage_scenario)
    panel.set_visibility(False)

    opening = False

    async def launch(command):
        nonlocal opening
        key, _, text = command.strip().partition(' ')
        panel.set_visibility(True)
        if key in {'/문서찾기', '/docs'}:
            opening = True
            try:
                tabs.set_value('문서찾기')
                await open_docs(text.strip())
            finally:
                opening = False
        elif key == '/시나리오':
            tabs.set_value('UI 시나리오 만들기')
            prefill_scenario(text.strip())
        else:
            tabs.set_value('DB CRUD 예시')

    async def changed(event):
        if event.value == '문서찾기' and not opening:
            await open_docs()

    tabs.on_value_change(changed)
    return launch
