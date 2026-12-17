"""UI_TEST menu: inspect a Markdown scenario and run its ordered steps."""
import json
from pathlib import Path

from nicegui import run, ui
from app.common.database import LAST_UI_TEST_DOCUMENT
from app.common.document_tree import DocumentPicker
from app.common.local_library import markdown_files
from app.testing.runner import UITestRun
from app.runtime import SOURCE_ROOT as ROOT
from app.testing.scenario import BrowserConfig, effective_browser, parse_browser_config, parse_scenario, scenario_preview

SAMPLE_PATH = ROOT / 'examples' / 'ui-test-smoke.md'
GUIDE_PATH = ROOT / 'docs' / 'ui-test-actions.md'
BROWSER_SETTING = 'ui_test.last_browser'
UPLOADED_BROWSER = 'uploaded'
DEFAULT_START_URL = 'base_url'


def render(db):
    ui.label('AUTOMATION STUDIO').classes('eyebrow')
    ui.label('UI_TEST').classes('page-title')
    ui.label('프론트메터로 정의하는 UI 테스트').classes('text-gray-500')
    session = UITestRun()
    last_report = None
    stopping = False
    browser_override = None
    browser_error = False
    start_urls = {}
    applied_browser = None
    scenario_source = SAMPLE_PATH.read_text(encoding='utf-8')
    kind, _, saved_doc_id = db.setting(LAST_UI_TEST_DOCUMENT).partition(':')
    restored_document = db.document(saved_doc_id) if kind == 'document' else None
    try:
        saved_browser = json.loads(db.setting(BROWSER_SETTING, 'null') or 'null')
        if saved_browser is not None:
            browser_override = BrowserConfig.model_validate(saved_browser['config'])
            if not isinstance(saved_browser['selection'], str) or not isinstance(saved_browser['label'], str):
                raise ValueError('Invalid saved browser selection')
    except (KeyError, TypeError, ValueError):
        saved_browser = None
        browser_override = None

    def scan_files():
        files = {str(SAMPLE_PATH): '기본 예시 · ui-test-smoke.md'}
        for folder in db.folders():
            try:
                for path in markdown_files(folder['path']):
                    files.setdefault(str(path), f'{path.parent.name} / {path.name}')
            except OSError:
                continue
        return files

    def browser_files():
        files = scan_files()
        example = ROOT / 'examples' / 'browser.md'
        if example.exists():
            files[str(example)] = '브라우저 설정 예시 · browser.md'
        if saved_browser:
            files.setdefault(saved_browser['selection'], saved_browser['label'])
        return files

    def scenario_documents():
        options = {}
        for path, label in scan_files().items():
            options[path] = label if path == str(SAMPLE_PATH) else f'등록 폴더 · {label}'
        return options

    def refresh_scenario_documents():
        if session.running:
            return
        options = scenario_documents()
        if options != file_select.options:
            value = file_select.value
            file_select.set_options(options, value=value if value in options else None)

    def choose_start_url(key):
        if key not in start_urls or applied_browser is None:
            return
        value = start_urls[key]
        base_url.set_value(value)
        if key == DEFAULT_START_URL:
            base_url.props(remove='readonly')
        else:
            base_url.props('readonly')
        browser_preview.set_content(applied_browser.model_copy(update={'base_url': value}).model_dump_json(indent=2))

    def sync_browser(scenario, *, reset_start_url=False):
        nonlocal applied_browser, start_urls
        applied_browser = effective_browser(scenario.browser, browser_override)
        start_urls = {DEFAULT_START_URL: applied_browser.base_url, **scenario.start_urls}
        options = {key: ('기본 (base_url) / 직접 입력' if key == DEFAULT_START_URL else key)
                   for key in start_urls}
        selected = start_url_select.value
        if reset_start_url or selected not in options:
            selected = DEFAULT_START_URL
        start_url_select.set_options(options, value=selected)
        start_url_select.set_visibility(bool(scenario.start_urls))
        choose_start_url(selected)
        headed.set_value(not applied_browser.headless)

    def apply_browser(config):
        nonlocal browser_override, browser_error
        browser_override = config
        browser_error = False
        scenario = validate()
        if scenario:
            sync_browser(scenario)
        browser_message.set_text('브라우저 MD 적용 완료 · 실행 시 이 설정을 사용합니다.' if config is not None
                                 else '시나리오의 browser 설정을 사용합니다.')
        run_button.enable()

    def remember_browser(config, selection, label):
        nonlocal saved_browser
        record = {
            'selection': selection,
            'label': label,
            'config': config.model_dump(exclude_unset=True, mode='json'),
        }
        db.set_setting(BROWSER_SETTING, json.dumps(record, ensure_ascii=False))
        saved_browser = record
        apply_browser(config)

    def refresh_browser_files():
        options = browser_files()
        value = browser_select.value
        if value is not None and value not in options:
            options[value] = browser_select.options[value]
        browser_select.set_options(options, value=value)

    def load_browser(path):
        nonlocal saved_browser, browser_error
        if session.running or path == UPLOADED_BROWSER:
            return
        try:
            if not path:
                db.set_setting(BROWSER_SETTING, '')
                saved_browser = None
                apply_browser(None)
                refresh_browser_files()
                return
            selected = Path(path)
            if selected.stat().st_size > 2 * 1024 * 1024:
                raise ValueError('2MB 이하 파일만 지원합니다.')
            config = parse_browser_config(selected.read_text(encoding='utf-8-sig'))
            remember_browser(config, path, browser_select.options[path])
        except (OSError, UnicodeError, ValueError) as exc:
            # Never silently fall back to a different browser after a failed selection.
            browser_message.set_text(f'브라우저 MD 오류: {exc}')
            browser_error = True
            run_button.disable()
            ui.notify(str(exc), type='warning')

    async def upload_browser(e):
        nonlocal browser_error
        if session.running:
            return
        try:
            if e.file.size() > 2 * 1024 * 1024:
                raise ValueError('2MB 이하 파일만 지원합니다.')
            content = (await e.file.read()).decode('utf-8-sig')
            if session.running:
                return
            config = parse_browser_config(content)
            remember_browser(config, UPLOADED_BROWSER, f'업로드 · {e.file.name}')
            browser_select.set_options(browser_files(), value=UPLOADED_BROWSER)
        except (UnicodeError, ValueError) as exc:
            browser_message.set_text(f'브라우저 MD 오류: {exc}')
            browser_error = True
            run_button.disable()
            ui.notify(str(exc), type='warning')

    def validate():
        try:
            scenario = parse_scenario(scenario_source)
            plan.rows = [
                {'number': i, 'action': s.action, 'target': s.label or s.name or s.selector or s.id or s.text or s.url,
                 'status': '대기', 'duration_ms': '', 'strategy': '', 'error': ''}
                for i, s in enumerate(scenario.steps, 1)]
            plan.update()
            scenario_title.set_text(scenario.title)
            message.set_text(f'{len(scenario.steps)}단계 · 프론트메터 검증 완료')
            return scenario
        except (ValueError, TypeError) as exc:
            plan.rows = []
            plan.update()
            message.set_text(str(exc))
            return None

    def apply_source(content):
        nonlocal scenario_source
        scenario_source = content
        try:
            preview = scenario_preview(content)
        except ValueError:
            preview = ''
        source_preview.set_content(preview)
        scenario = validate()
        if scenario:
            sync_browser(scenario, reset_start_url=True)
        else:
            start_url_select.set_options({}, value=None)
            start_url_select.set_visibility(False)
            base_url.props(remove='readonly')
            base_url.set_value('')
            browser_preview.set_content('')

    def load_saved_document(item_id, *, remember=True):
        if session.running:
            return False
        document = db.document(item_id)
        if document is None:
            document_picker.tree.refresh(document_picker.selected_id)
            ui.notify('저장 문서를 찾을 수 없습니다.', type='warning')
            return False
        apply_source(document['content'])
        file_select.set_value(None)
        document_picker.set_document(document)
        if remember:
            db.set_setting(LAST_UI_TEST_DOCUMENT, f"document:{item_id}")
        return True

    def clear_saved_selection():
        document_picker.set_document(None)
        db.set_setting(LAST_UI_TEST_DOCUMENT, '')

    def load_source(selection):
        if session.running or selection is None:
            return
        try:
            selected = Path(selection)
            if selected.stat().st_size > 2 * 1024 * 1024:
                raise ValueError('2MB 이하 파일만 지원합니다.')
            apply_source(selected.read_text(encoding='utf-8-sig'))
            clear_saved_selection()
        except (OSError, UnicodeError, ValueError) as exc:
            ui.notify(str(exc), type='warning')

    async def upload(e):
        if session.running:
            return
        try:
            if e.file.size() > 2 * 1024 * 1024:
                raise ValueError('2MB 이하 파일만 지원합니다.')
            apply_source((await e.file.read()).decode('utf-8-sig'))
            clear_saved_selection()
            file_select.set_value(None)
        except (UnicodeError, ValueError) as exc:
            ui.notify(str(exc), type='warning')

    with ui.row().classes('w-full items-start gap-6 flex-wrap xl:flex-nowrap'):
        with ui.card().classes('w-full xl:w-1/2 min-w-0'):
            ui.label('시나리오 문서').classes('text-lg font-semibold')
            document_picker = DocumentPicker(db, load_saved_document)
            with ui.row().classes('w-full items-center'):
                file_select = ui.select(scenario_documents(), value=None if restored_document else str(SAMPLE_PATH),
                                        label='시나리오 선택',
                                        on_change=lambda e: load_source(e.value)).classes('grow min-w-0')
                file_select.on('popup-show', refresh_scenario_documents)
                scenario_refresh = ui.button(icon='refresh', on_click=refresh_scenario_documents).props(
                    'flat round aria-label="시나리오 문서 목록 갱신"').mark('ui-test-scenario-refresh')
            uploader = ui.upload(label='시나리오 MD 불러오기', on_upload=upload, auto_upload=True,
                                 max_file_size=2 * 1024 * 1024).props('accept=.md,.markdown').classes('w-full')
            source_preview = ui.code('', language='yaml').classes('w-full h-[480px]').mark('ui-test-scenario-preview')
            with ui.row().classes('items-center'):
                ui.button('단계 확인', icon='checklist', on_click=validate).props('flat')
                if GUIDE_PATH.is_file():
                    with ui.dialog() as guide, ui.card().classes('w-full max-w-4xl'):
                        ui.button('닫기', icon='close', on_click=guide.close).props('flat').classes('self-end')
                        ui.markdown(GUIDE_PATH.read_text(encoding='utf-8')).classes('w-full')
                    ui.button('액션 가이드', icon='help_outline', on_click=guide.open).props('flat')
        with ui.column().classes('w-full xl:w-1/2 min-w-0 gap-4'):
            with ui.card().classes('w-full'):
                ui.label('브라우저 MD 설정').classes('text-lg font-semibold')
                with ui.row().classes('w-full items-center gap-2'):
                    browser_select = ui.select(browser_files(), value=saved_browser['selection'] if saved_browser else None,
                                               label='브라우저 설정 MD', clearable=True,
                                               with_input=True, on_change=lambda e: load_browser(e.value)).classes('grow min-w-0').mark('ui-test-browser-md')
                    browser_refresh = ui.button(icon='refresh', on_click=refresh_browser_files).props(
                        'flat round aria-label="브라우저 MD 목록 새로고침"')
                browser_upload = ui.upload(label='브라우저 MD 불러오기', on_upload=upload_browser, auto_upload=True,
                                           max_file_size=2 * 1024 * 1024).props('accept=.md,.markdown').classes('w-full')
                browser_message = ui.label('마지막 브라우저 MD 설정을 복원했습니다.' if saved_browser else
                                           '시나리오의 browser 설정을 사용합니다.').classes('text-sm whitespace-pre-wrap break-all')
                with ui.expansion('적용할 브라우저 설정', icon='settings').classes('w-full'):
                    browser_preview = ui.code('', language='json').classes('w-full')
            with ui.card().classes('w-full').mark('ui-test-run-settings'):
                scenario_title = ui.label('').classes('text-lg font-semibold')
                start_url_select = ui.select({}, label='시작 URL 선택',
                                             on_change=lambda e: choose_start_url(e.value)).classes('w-full').mark('ui-test-start-url-select')
                start_url_select.set_visibility(False)
                base_url = ui.input('시작 URL').classes('w-full').mark('ui-test-start-url')
                headed = ui.switch('브라우저 표시', value=True)
                with ui.row().classes('items-center'):
                    run_button = ui.button('테스트 실행', icon='play_arrow')
                    stop_button = ui.button('중지', icon='stop', color='negative').props('flat')
                    stop_button.disable()
                message = ui.label('시나리오를 확인하고 실행하세요.').classes('text-sm whitespace-pre-wrap break-all')
                output_label = ui.label('').classes('text-xs text-gray-500 break-all')
            plan = ui.table(columns=[
                {'name': key, 'label': label, 'field': key, 'align': 'left'}
                for key, label in [('number', '#'), ('action', '동작'), ('target', '대상'),
                                   ('status', '결과'), ('duration_ms', 'ms'), ('strategy', '요소 찾기'),
                                   ('return_value', 'JS 반환값'), ('error', '오류')]],
                rows=[], row_key='number', pagination=15).classes('w-full')
            evidence = ui.column().classes('w-full')

    def controls(enabled):
        for element in (run_button, document_picker.button, file_select, scenario_refresh, uploader, start_url_select, base_url, headed,
                        browser_select, browser_upload, browser_refresh):
            element.set_enabled(enabled)
        stop_button.set_enabled(not enabled)
        if browser_error:
            run_button.disable()

    async def start():
        nonlocal last_report, stopping
        if session.running or browser_error or validate() is None:
            return
        stopping = False
        last_report = None
        evidence.clear()
        controls(False)
        try:
            selected = start_url_select.value
            url = start_urls[selected] if selected != DEFAULT_START_URL and selected in start_urls else base_url.value
            run_id = await run.io_bound(session.start, scenario_source, url, headed.value, browser_override)
            message.set_text(f'실행 준비 중 · {run_id}')
            output_label.set_text(str(session.output))
            poller.activate()
        except (OSError, ValueError) as exc:
            message.set_text(str(exc))
            controls(True)

    def stop():
        nonlocal stopping
        stopping = True
        session.stop()
        stop_button.disable()
        message.set_text('중지 요청 중 · 브라우저를 정리하고 있습니다.')

    async def poll():
        nonlocal last_report
        try:
            report = await run.io_bound(session.snapshot)
        except (OSError, ValueError):
            return
        if report is None:
            return
        if report != last_report:
            last_report = report
            labels = {'pending': '대기', 'starting': '준비', 'running': '실행 중', 'passed': '성공',
                      'failed': '실패', 'skipped': '건너뜀', 'cancelled': '중지'}
            plan.rows = [dict(step, status=labels.get(step['status'], step['status'])) for step in report['steps']]
            plan.update()
            passed = sum(s['status'] == 'passed' for s in report['steps'])
            status = labels.get(report['status'], report['status'])
            message.set_text(f'{status} · {passed}/{len(report["steps"])} 성공\n{report.get("error", "")}')
        if not session.running:
            poller.deactivate()
            controls(True)
            stop_button.disable()
            evidence.clear()
            with evidence:
                ui.label('실행 결과').classes('text-lg font-semibold')
                with ui.row().classes('gap-2'):
                    for path in sorted(session.output.iterdir()):
                        if path.suffix in {'.json', '.zip', '.png', '.log'}:
                            ui.button(path.name, icon='download',
                                      on_click=lambda p=path: ui.download(str(p))).props('flat dense no-caps')
                screenshot = session.output / 'failure.png'
                if not screenshot.exists():
                    screenshot = session.output / 'final.png'
                if screenshot.exists():
                    ui.image(str(screenshot)).classes('w-full rounded-lg')
        elif stopping:
            message.set_text('중지 요청 중 · 브라우저를 정리하고 있습니다.')

    run_button.on_click(start)
    stop_button.on_click(stop)
    poller = ui.timer(.5, poll, active=False)
    if not restored_document or not load_saved_document(restored_document['id'], remember=False):
        apply_source(scenario_source)

    def stage_draft(content):
        if session.running:
            return False
        target = parse_scenario(content).browser.base_url
        apply_source(content)
        # The reviewed draft URL takes priority over any last browser MD's URL.
        start_urls[DEFAULT_START_URL] = target
        choose_start_url(DEFAULT_START_URL)
        file_select.set_value(None)
        document_picker.set_document(None)
        message.set_text('Pi 초안을 불러왔어요. 단계와 URL을 확인한 뒤 테스트 실행을 누르세요.')
        return True

    return stage_draft

