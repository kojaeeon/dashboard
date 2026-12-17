"""Local AI Chat UI for a purpose-first, reviewed Playwright scenario draft."""
import json

from nicegui import run, ui

from app.ai_chat.scenario_draft import generate_draft, inspect_page, pi_executable, target_url
from app.testing.scenario import BrowserConfig, parse_scenario


PATH_SETTING = 'ai_chat.pi_scenario_executable'


def scenario_card(db, *, stage=None):
    snapshot = ()
    observed_at = None
    markdown = ''
    busy = False

    def config():
        try:
            saved = json.loads(db.setting('ui_test.last_browser', 'null') or 'null')
            if isinstance(saved, dict):
                return BrowserConfig.model_validate(saved['config'])
        except (TypeError, ValueError, KeyError):
            pass
        return BrowserConfig()

    def normalized_url():
        return target_url(str(url.value or ''))

    def set_draft(value=''):
        nonlocal markdown
        markdown = value
        preview.set_content(markdown)
        preview.set_visibility(bool(markdown))
        output_row.set_visibility(bool(markdown))

    def controls(active):
        nonlocal busy
        busy = active
        for el in (goal, url, executable, observe, remember, download, open_test):
            el.set_enabled(not active)
        write.set_enabled(not active and bool(snapshot))

    def changed(_=None):
        nonlocal snapshot, observed_at
        snapshot = ()
        observed_at = None
        found.set_content('')
        found.set_visibility(False)
        set_draft()
        if not busy:
            write.disable()

    async def collect():
        nonlocal snapshot, observed_at
        if busy:
            return
        changed()
        controls(True)
        try:
            target = normalized_url()
            browser = config()
            status.set_text('Playwright로 테스트 화면 요소 확인 중…')
            snapshot = await run.io_bound(inspect_page, target, browser)
            observed_at = (target, browser)
            found.set_content('\n'.join(f'{x.id} · {x.role} · {x.name}' for x in snapshot))
            found.set_visibility(True)
            status.set_text(f'{len(snapshot)}개 요소 확인 · 아래 목록을 검토한 뒤 초안을 생성하세요.')
        except (ValueError, OSError) as exc:
            status.set_text(str(exc))
        finally:
            controls(False)

    async def write_draft():
        if busy or not observed_at or not snapshot:
            return
        set_draft()
        controls(True)
        try:
            target = normalized_url()
            if target != observed_at[0]:
                raise ValueError('테스트 주소가 바뀌었어요. 화면 요소를 다시 확인하세요.')
            purpose = str(goal.value or '').strip()
            if not 1 <= len(purpose) <= 2000:
                raise ValueError('테스트 목적을 2,000자 이하로 입력하세요.')
            status.set_text('Pi로 시나리오 초안 생성 중…')
            value = await run.io_bound(generate_draft, str(executable.value or ''), purpose, target,
                                       snapshot, observed_at[1].browser)
            set_draft(value)
            status.set_text(f'{len(parse_scenario(value).steps)}단계 · 형식 검증 완료 · 실행하지 않았어요.')
        except (ValueError, OSError) as exc:
            status.set_text(str(exc))
        finally:
            controls(False)

    def save_path():
        try:
            path = pi_executable(str(executable.value or ''))
            db.set_setting(PATH_SETTING, path)
            executable.set_value(path)
            status.set_text('Pi 실행 파일 경로를 저장했어요.')
        except ValueError as exc:
            status.set_text(str(exc))

    def open_draft():
        if not busy and markdown and stage is not None:
            if not stage(markdown):
                status.set_text('현재 테스트가 실행 중이에요. 완료되면 다시 불러오세요.')

    ui.label('목적 → 화면 요소 확인 → 시나리오 MD').classes('font-semibold')
    ui.label('Playwright는 테스트 주소에서 화면 요소만 읽어요. 초안 생성 시 목적과 아래 요소 이름이 Pi의 설정 모델에 전달돼요. 외부 모델을 쓰면 이 정보도 외부로 전송됩니다. 회사 자료·실데이터·비밀번호는 입력하지 마세요.').classes('text-sm')
    goal = ui.textarea('테스트 목적', placeholder='예: 문서 목차를 열고 Index 제목이 보이는지 확인').classes('w-full').mark('pi-scenario-goal')
    url = ui.input('테스트 시작 URL', placeholder='http://127.0.0.1:8080', on_change=changed).classes('w-full').mark('pi-scenario-url')
    with ui.expansion('Pi 연결 설정', icon='settings').classes('w-full'):
        executable = ui.input('Pi 실행 파일 전체 경로', value=db.setting(PATH_SETTING, '') or '',
                              placeholder='Windows: pi.exe 전체 경로 · 비우면 PATH 검색').classes('w-full').mark('pi-scenario-executable')
        ui.label('Pi Toolkit에 미리 로그인하고 기본 모델을 설정하세요. PicoLink의 모델 설정과는 별개예요.').classes('text-sm')
        remember = ui.button('경로 저장', on_click=save_path).props('flat')
    with ui.row().classes('items-center'):
        observe = ui.button('화면 요소 확인', on_click=collect, icon='visibility').mark('pi-scenario-observe')
        write = ui.button('Pi로 초안 생성', on_click=write_draft, icon='auto_awesome').mark('pi-scenario-generate')
        write.disable()
    status = ui.label('').classes('text-sm whitespace-pre-wrap break-words').mark('pi-scenario-status')
    found = ui.code('', language='text').classes('w-full max-h-52 overflow-auto').mark('pi-scenario-elements')
    found.set_visibility(False)
    preview = ui.code('', language='markdown').classes('w-full max-h-96 overflow-auto').mark('pi-scenario-preview')
    preview.set_visibility(False)
    with ui.row() as output_row:
        download = ui.button('MD 다운로드', icon='download',
                             on_click=lambda: ui.download(markdown.encode('utf-8'), 'ui-scenario-draft.md')).mark('pi-scenario-download')
        open_test = ui.button('UI_TEST에 불러오기', icon='playlist_add_check', on_click=open_draft).mark('pi-scenario-stage')
        open_test.set_visibility(stage is not None)
    output_row.set_visibility(False)

    def prefill(text):
        if text and not busy:
            goal.set_value(text)

    return prefill
