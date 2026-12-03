"""MD menu: local library, editor, preview, index and navigation."""
import asyncio
import json
import re
from pathlib import Path
from nicegui import run, ui
from app.common.database import Database, LAST_MARKDOWN_DOCUMENT
from app.common.document_tree import DocumentTree, split_title
from app.common.markdown_viewer import MarkdownViewer, MermaidRenderer
from app.common.local_library import local_library
from app.common.document_index import headings
from app.common.markdown_file import MarkdownFile, normalize_newlines
from app.common.markdown_odt import export_markdown_odt, odt_mermaid_sources, odt_web_image_sources

SAMPLE_PATH = Path(__file__).resolve().parents[2] / 'examples' / 'main-test.md'
SAMPLE = SAMPLE_PATH.read_text(encoding='utf-8')
COMMON_DIR = Path(__file__).resolve().parents[1] / 'common'
PRINT_SCRIPT = (COMMON_DIR / 'markdown_print.js').read_text(encoding='utf-8')
ODT_IMAGE_SCRIPT = (COMMON_DIR / 'markdown_odt_images.js').read_text(encoding='utf-8')
ODT_MERMAID_SCRIPT = (COMMON_DIR / 'markdown_odt_mermaid.js').read_text(encoding='utf-8')


def render(db: Database):
    state = {'mode': 'render', 'document_id': None, 'local_file': None, 'generation': 0,
             'saving': False, 'theme': db.setting('mermaid_theme', 'default')}
    if state['theme'] not in MermaidRenderer.THEMES:
        state['theme'] = 'default'
    dark = ui.dark_mode(db.setting('app_theme', 'light') == 'dark')

    @ui.refreshable
    def preview():
        MarkdownViewer.render(editor.value or '', state['theme'])

    def change_theme(e):
        state['theme'] = e.value
        db.set_setting('mermaid_theme', e.value)
        preview.refresh()

    def change_app_theme(e):
        dark.set_value(e.value == 'dark')
        editor.set_theme('vscodeDark' if e.value == 'dark' else 'vscodeLight')
        db.set_setting('app_theme', e.value)

    ui.label('YOUR PRIVATE STUDIO').classes('eyebrow')
    ui.label('Markdown Workspace').classes('page-title')
    ui.label('문서와 다이어그램을 한 곳에서 관리하세요.').classes('text-gray-500')
    with ui.row().classes('w-full items-start gap-6 flex-wrap lg:flex-nowrap'):
        with ui.card().classes('w-full lg:w-80 shrink-0') as library_panel:
            def select_document(item_id):
                document = db.document(item_id)
                if document is None:
                    document_tree.refresh(state['document_id'])
                    ui.notify('문서가 삭제되었습니다. 다른 문서를 선택하세요.', type='warning')
                    return
                open_document(document)

            document_tree = DocumentTree(db, select_document, compact=True)
            ui.separator()
            def new_document():
                state['generation'] += 1
                state['local_file'] = None
                state['document_id'] = None
                save_location.set_text('저장 위치: SQLite 문서')
                title.set_value('새 문서')
                refresh_location()
                document_tree.refresh()
                editor.set_value('')
                preview.refresh()
            def open_local_file(path, *, remember=True):
                try:
                    if path.stat().st_size > 2 * 1024 * 1024:
                        raise ValueError('2MB 이하 파일만 지원합니다.')
                    local = MarkdownFile.open(path)
                except (OSError, UnicodeError, ValueError) as exc:
                    ui.notify(f'파일을 읽을 수 없습니다: {exc}', type='warning')
                    return
                state['document_id'] = None
                state['local_file'] = local
                state['generation'] += 1
                save_location.set_text(f'저장 위치: {local.path}')
                title.set_value(path.stem)
                refresh_location()
                document_tree.refresh()
                editor.set_value(local.content)
                preview.refresh()
                if remember:
                    db.set_setting(LAST_MARKDOWN_DOCUMENT, f'file:{path}')

            local_library(db, open_local_file)
            async def upload(e):
                if e.file.size() > 2 * 1024 * 1024:
                    ui.notify('2MB 이하 파일을 선택하세요.', type='warning'); return
                try:
                    content = (await e.file.read()).decode('utf-8-sig')
                except UnicodeDecodeError:
                    ui.notify('UTF-8 형식의 MD 파일이 필요합니다.', type='warning'); return
                state['document_id'] = None
                state['local_file'] = None
                state['generation'] += 1
                save_location.set_text('저장 위치: SQLite 문서 (불러온 파일의 원본 경로는 제공되지 않습니다)')
                title.set_value(Path(e.file.name).stem)
                refresh_location()
                document_tree.refresh()
                editor.set_value(normalize_newlines(content))
                preview.refresh()
            ui.upload(label='MD 불러오기', on_upload=upload, auto_upload=True,
                      max_file_size=2 * 1024 * 1024).props('accept=.md,.markdown,text/markdown').classes('w-full')
        with ui.column().classes('w-full min-w-0 gap-4'):
            async def editor_snapshot():
                return await ui.run_javascript(
                    f'return getElement({editor.id}).editor.state.doc.toString(); /* markdown-save-snapshot */', timeout=10)

            with ui.row().classes('w-full items-center'):
                title = ui.input('문서 제목', value='시작하기').classes('grow')
                async def save_document():
                    if state['saving']:
                        return
                    state['saving'] = True
                    generation = state['generation']
                    save_button.disable()
                    try:
                        content = await editor_snapshot()
                        if not isinstance(content, str):
                            raise ValueError('편집기 내용을 확인하지 못했습니다. 다시 저장해 주세요.')
                        if generation != state['generation']:
                            raise ValueError('저장 중 문서가 전환되었습니다. 현재 문서를 다시 저장해 주세요.')
                        if state['local_file'] is not None:
                            state['local_file'].save(content)
                            ui.notify('원본 MD 파일을 저장했습니다.', type='positive')
                        else:
                            state['document_id'] = db.save_document(title.value, content, state['document_id'])
                            db.set_setting(LAST_MARKDOWN_DOCUMENT, f"document:{state['document_id']}")
                            document_tree.refresh(state['document_id'])
                            ui.notify('문서를 저장했습니다.', type='positive')
                    except (OSError, ValueError, TimeoutError) as exc:
                        ui.notify(str(exc), type='warning')
                    finally:
                        state['saving'] = False
                        save_button.enable()
                save_button = ui.button('저장', icon='save', on_click=save_document)

                async def print_document():
                    if not print_button.enabled:
                        return
                    print_button.disable()
                    generation = state['generation']
                    name = export_title().strip() or '문서'
                    try:
                        content = await editor_snapshot()
                        if not isinstance(content, str) or generation != state['generation']:
                            ui.notify('현재 문서를 확인한 뒤 다시 PDF 출력해 주세요.', type='warning')
                            return
                        with print_stage:
                            article = MarkdownViewer.render(content, 'default', for_print=True)
                        result = await ui.run_javascript(
                            f'return await ({PRINT_SCRIPT})({article.id}, {json.dumps(name)});', timeout=20)
                        if result == 'empty':
                            ui.notify('출력할 Markdown 본문이 없습니다.', type='warning')
                        elif result == 'asset-error':
                            ui.notify('출력에 필요한 이미지나 글꼴을 불러오지 못했습니다.', type='warning')
                        elif result != 'ready':
                            ui.notify('본문 렌더링을 완료하지 못했습니다. 다시 PDF 출력해 주세요.', type='warning')
                    except TimeoutError:
                        ui.notify('PDF 출력 준비 시간이 초과되었습니다. 다시 시도해 주세요.', type='warning')
                    finally:
                        print_stage.clear()
                        print_button.enable()

                print_button = ui.button('PDF 출력', icon='picture_as_pdf', on_click=print_document).props('outline')

                async def export_odt():
                    if not odt_button.enabled:
                        return
                    odt_button.disable()
                    generation = state['generation']
                    local = state['local_file']
                    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', export_title()).strip(' .') or '문서'
                    try:
                        content = await editor_snapshot()
                        if not isinstance(content, str) or generation != state['generation']:
                            raise ValueError('현재 문서를 확인한 뒤 다시 ODT 내보내기를 해 주세요.')
                        sources = await run.io_bound(odt_mermaid_sources, content)
                        images = []
                        if sources:
                            with odt_stage:
                                diagrams = [MermaidRenderer.render(source, show_controls=False) for source in sources]
                            for diagram in diagrams:
                                image = await ui.run_javascript(
                                    f'return await ({ODT_MERMAID_SCRIPT})({diagram.id});', timeout=12)
                                images.append(image if isinstance(image, str) else None)
                        urls = (await run.io_bound(odt_web_image_sources, content))[:24]
                        client = ui.context.client

                        async def fetch_image(url):
                            try:
                                result = await client.run_javascript(
                                    f'return await ({ODT_IMAGE_SCRIPT})({json.dumps(url)}); /* odt-web-images */',
                                    timeout=6)
                            except TimeoutError:
                                return None
                            return result if isinstance(result, str) else None

                        web_images = {}
                        for start in range(0, len(urls), 4):
                            if generation != state['generation']:
                                raise ValueError('문서가 전환되었습니다. 현재 문서를 다시 내보내 주세요.')
                            batch = urls[start:start + 4]
                            web_images.update(zip(batch, await asyncio.gather(*(fetch_image(url) for url in batch))))
                        payload, missing = await run.io_bound(
                            export_markdown_odt, content, tuple(images), local.path.parent if local else None, web_images)
                        if generation != state['generation']:
                            raise ValueError('문서가 전환되었습니다. 현재 문서를 다시 내보내 주세요.')
                        ui.download.content(payload, filename=f'{name}.odt',
                                            media_type='application/vnd.oasis.opendocument.text')
                        if missing:
                            ui.notify(f'이미지 {missing}개를 불러오지 못했습니다. ODT 본문에 위치를 표시했습니다.',
                                      type='warning')
                        if None in images:
                            ui.notify('일부 Mermaid 흐름도를 변환하지 못했습니다. ODT 본문에 위치를 표시했습니다.',
                                      type='warning')
                    except ValueError as exc:
                        ui.notify(str(exc), type='warning')
                    except TimeoutError:
                        ui.notify('ODT 출력 준비 시간이 초과되었습니다. 다시 시도해 주세요.', type='warning')
                    finally:
                        odt_stage.clear()
                        odt_button.enable()

                odt_button = ui.button('ODT 내보내기', icon='download', on_click=export_odt).props('outline')

                async def delete_document():
                    if state['document_id'] is None:
                        return
                    with ui.dialog() as dialog, ui.card():
                        ui.label('이 문서를 삭제할까요?')
                        with ui.row():
                            ui.button('취소', on_click=lambda: dialog.submit(False))
                            ui.button('삭제', color='negative', on_click=lambda: dialog.submit(True))
                    if await dialog:
                        db.delete('documents', state['document_id'])
                        new_document()
                ui.button(icon='delete', on_click=delete_document).props('flat color=negative')
            print_stage = ui.element('div').props('aria-hidden=true').style(
                'position: fixed; left: -10000px; top: 0; width: 760px; pointer-events: none;')
            odt_stage = ui.element('div').props('aria-hidden=true').style(
                'position: fixed; left: -10000px; top: 0; width: 760px; pointer-events: none;')
            save_location = ui.label('저장 위치: SQLite 문서').classes('text-xs text-gray-500 break-all')
            with ui.row().classes('w-full items-center gap-2 rounded-lg border border-slate-500/25 px-3 py-2') as location:
                ui.icon('folder_open').classes('text-primary')
                group_location = ui.label('').classes('text-sm font-medium break-all').mark('md-group-location')
                ui.label('[그룹/하위그룹] 문서 제목').classes('text-xs text-gray-500')

            def refresh_location():
                location.set_visibility(state['local_file'] is None)
                info = split_title(title.value or '')
                group_location.set_text(f'저장될 위치: {info.location}' if info.title else '문서 제목을 입력하세요.')

            title.on_value_change(lambda _: refresh_location())
            refresh_location()

            def export_title():
                raw = title.value or ''
                return split_title(raw).title if state['local_file'] is None else raw
            def set_mode(mode):
                state['mode'] = mode
                text_panel.set_visibility(mode == 'text')
                render_panel.set_visibility(mode == 'render')
                text_button.props('unelevated' if mode == 'text' else 'flat')
                render_button.props('unelevated' if mode == 'render' else 'flat')
                if mode == 'render':
                    preview.refresh()
                else:
                    ui.run_javascript(f"setTimeout(() => document.querySelector('#c{editor.id} .cm-content')?.focus(), 100)")

            async def jump_heading(ordinal, line):
                index_dialog.close()
                if state['mode'] == 'text':
                    editor.reveal_line(line)
                    await ui.run_javascript(f"""
                        const view = getElement({editor.id}).editor;
                        const line = view.state.doc.line({line});
                        view.dispatch({{selection: {{anchor: line.from}}}});
                        view.focus();
                    """)
                else:
                    preview.refresh()
                    await ui.run_javascript(f"""
                        await new Promise(resolve => setTimeout(resolve, 200));
                        const root = document.getElementById('c{render_panel.id}');
                        const heading = root?.querySelectorAll('.nicegui-markdown h1, .nicegui-markdown h2, .nicegui-markdown h3, .nicegui-markdown h4, .nicegui-markdown h5, .nicegui-markdown h6')[{ordinal}];
                        if (heading) {{
                            heading.style.scrollMarginTop = '150px';
                            heading.setAttribute('tabindex', '-1');
                            heading.scrollIntoView({{behavior: 'instant', block: 'start'}});
                            heading.focus({{preventScroll: true}});
                        }}
                    """)

            def show_index():
                index_entries.clear()
                entries = headings(editor.value or '')
                with index_entries:
                    if not entries:
                        ui.label('문서에 제목이 없습니다.')
                    for ordinal, (level, label, line) in enumerate(entries):
                        ui.button(f'H{level} · {label}', color=None,
                                  on_click=lambda n=ordinal, l=line: jump_heading(n, l)).props(
                            'flat no-caps align=left').classes(f'w-full text-left toc-entry toc-level-{level}').style(
                                f'padding-left: {12 + (level - 1) * 16}px').tooltip(f'{line}행으로 이동')
                index_dialog.open()

            with ui.dialog() as index_dialog, ui.card().classes('w-full max-w-xl'):
                with ui.row().classes('w-full items-center justify-between'):
                    ui.label('문서 목차 · Index').classes('text-lg font-semibold')
                    ui.button(icon='close', on_click=index_dialog.close).props('flat round aria-label="목차 닫기"')
                index_entries = ui.column().classes('w-full gap-1 overflow-auto').style('max-height: 65vh')

            def toggle_library():
                visible = not library_panel.visible
                library_panel.set_visibility(visible)
                library_toggle.props(
                    f'icon={"menu_open" if visible else "menu"} '
                    f'aria-expanded={str(visible).lower()} '
                    f'aria-label="왼쪽 목록 {"접기" if visible else "펼치기"}"')
                library_toggle.set_text('')

            with ui.row().classes('w-full items-center gap-2'):
                library_toggle = ui.button(icon='menu_open', on_click=toggle_library).props(
                    f'flat round aria-label="왼쪽 목록 접기" aria-expanded=true aria-controls="c{library_panel.id}"')
                text_button = ui.button(icon='code', on_click=lambda: set_mode('text')).props(
                    'flat round aria-label="텍스트 모드"').mark('text-mode')
                text_button.tooltip('텍스트 모드')
                render_button = ui.button(icon='visibility', on_click=lambda: set_mode('render')).props(
                    'unelevated round aria-label="렌더 모드"').mark('render-mode')
                render_button.tooltip('렌더 모드')
                ui.button(icon='format_list_bulleted', on_click=show_index).props(
                    'flat round aria-label="문서 목차 열기" aria-haspopup="dialog"').tooltip('Index · 제목으로 이동')

                ui.space()
                ui.button(icon='refresh', on_click=preview.refresh).props(
                    'flat round aria-label="미리보기 새로고침"').tooltip('미리보기 새로고침')
            with ui.card().classes('w-full min-w-0') as text_panel:
                ui.label('Ctrl+F 찾기 · F3 다음 · Shift+F3 이전 · Esc 닫기').classes('text-xs text-gray-500')
                editor = ui.codemirror(
                    value=SAMPLE, language='Markdown',
                    theme='vscodeDark' if db.setting('app_theme', 'light') == 'dark' else 'vscodeLight',
                    line_wrapping=True,
                ).classes('w-full').style('height: 65vh; min-height: 480px')
                search_script = (Path(__file__).resolve().parent.parent / 'common' / 'search_overview.js').read_text(encoding='utf-8')
                ui.timer(0.5, lambda: ui.run_javascript(
                    search_script.replace('EDITOR_ID', str(editor.id))), once=True)

            with ui.card().classes('w-full min-w-0 overflow-auto') as render_panel:
                preview()
            text_panel.set_visibility(False)

            async def jump_document(end=False):
                if state['mode'] == 'text':
                    await ui.run_javascript(f"""
                        const view = getElement({editor.id}).editor;
                        const position = {'view.state.doc.length' if end else '0'};
                        const CM = await import('nicegui-codemirror');
                        view.dispatch({{selection: {{anchor: position}},
                            effects: CM.EditorView.scrollIntoView(position, {{y: '{'end' if end else 'start'}'}})}});
                        view.focus();
                    """)
                else:
                    await ui.run_javascript(f"""
                        const root = document.getElementById('c{render_panel.id}');
                        if (!root) return;
                        const target = {'root.lastElementChild?.lastElementChild || root' if end else 'root'};
                        target.style.scrollMarginTop = '140px';
                        target.style.scrollMarginBottom = '24px';
                        target.setAttribute('tabindex', '-1');
                        target.scrollIntoView({{behavior: 'instant', block: '{'end' if end else 'start'}'}});
                        target.focus({{preventScroll: true}});
                    """)

            with ui.column().classes('document-jump-widget gap-1').props(
                    'role="navigation" aria-label="문서 처음과 끝으로 이동"'):
                ui.button(icon='vertical_align_top', on_click=lambda: jump_document()).props(
                    'flat round aria-label="문서 맨 위로 이동"').tooltip('문서 맨 위로')
                ui.separator()
                ui.button(icon='vertical_align_bottom', on_click=lambda: jump_document(True)).props(
                    'flat round aria-label="문서 맨 아래로 이동"').tooltip('문서 맨 아래로')

            def open_document(doc, *, remember=True):
                state['local_file'] = None
                state['generation'] += 1
                state['document_id'] = doc['id']
                save_location.set_text('저장 위치: SQLite 문서')
                title.set_value(doc['title'])
                refresh_location()
                document_tree.refresh(doc['id'])
                editor.set_value(normalize_newlines(doc['content']))
                preview.refresh()
                if remember:
                    db.set_setting(LAST_MARKDOWN_DOCUMENT, f"document:{doc['id']}")

    kind, _, selection = db.setting(LAST_MARKDOWN_DOCUMENT).partition(':')
    if kind == 'document':
        document = db.document(selection)
        if document is not None:
            open_document(document, remember=False)
    elif kind == 'file':
        path = Path(selection)
        if any(path.parent == Path(folder['path']) for folder in db.folders()):
            open_local_file(path, remember=False)

    return {'app_theme': change_app_theme, 'mermaid_theme': change_theme}
