"""Pipeline monitor in the Work page."""
from nicegui import ui

from app.common.ado_client import AdoConfig
from app.common.pipeline_telegram import EVENT_LABELS, local_listener, valid_name
from app.common.pipelines import (
    POLL_SECONDS, RESULT_LABELS, ado_page, read_time, state_label, timeline_details,
)

COLUMNS = {
    'name': '파이프라인', 'definition_id': 'Definition ID', 'branch': '브랜치',
    'run': '최근 실행', 'status': '상태', 'stage': '현재 단계', 'alerts': '알림', 'enabled': '감시',
}
ALERT_OPTIONS = {key: RESULT_LABELS[key] for key in ('failed', 'succeeded', 'canceled')}
STATUS_COLORS = {
    '성공': 'positive', '실패': 'negative', '실행 중': 'info', '부분 성공': 'warning',
}


def _time(value):
    parsed = read_time(value)
    return parsed.astimezone().strftime('%m-%d %H:%M:%S') if parsed else '—'


def _duration(run):
    start, end = read_time(run['started']), read_time(run['finished'])
    if not start or not end:
        return ''
    minutes, seconds = divmod(max(0, int((end - start).total_seconds())), 60)
    return f' · 소요 {minutes}분 {seconds}초'


def _grid_row(watch):
    recent = watch['history'][0] if watch['history'] else {}
    run_label = '—'
    if recent:
        run_label = f"#{recent['number']}"
        started = _time(recent.get('started'))
        queued = _time(recent.get('queued'))
        if started != '—':
            run_label += f' · {started}'
        elif queued != '—':
            run_label += f' · 대기 등록 {queued}'
    return {
        'id': watch['id'], 'name': watch['name'], 'definition_id': watch['definition_id'],
        'branch': watch['branch'].removeprefix('refs/heads/') or '전체',
        'run': run_label,
        'status': state_label(recent.get('status'), recent.get('result')),
        'stage': recent.get('stage') or '—',
        'alerts': ' / '.join(ALERT_OPTIONS[item] for item in watch['results']) or '꺼짐',
        'enabled': '켜짐' if watch['enabled'] else '꺼짐',
    }


def render(monitor, *, local_telegram=False):
    store = monitor.store
    watches = {}
    selected_id = None
    selected_run_id = None
    detail_key = None
    detail = {}
    detail_error = ''
    initialized = False

    def get_selected():
        return watches.get(selected_id)

    def get_run():
        watch = get_selected()
        if watch is None or not watch['history']:
            return None
        return next((run for run in watch['history'] if run['id'] == selected_run_id), watch['history'][0])

    def target_for(watch, run=None):
        if run is None and watch['url']:
            return watch['url']
        try:
            return ado_page(AdoConfig.from_env(), definition_id=watch['definition_id'],
                            build_id=run['id'] if run else None)
        except ValueError:
            return ''

    def link_button(label, target):
        ui.link(label, target, new_tab=True).props('rel="noopener noreferrer"').classes(
            'rounded-lg border px-3 py-2 no-underline font-semibold text-positive')

    @ui.refreshable
    def toolbar_link():
        watch = get_selected()
        if watch and (target := target_for(watch)):
            link_button('웹페이지 열기 ↗', target)

    @ui.refreshable
    def show_editor(mode='closed'):
        watch = get_selected() if mode == 'edit' else None
        with ui.card().classes('w-full gap-3'):
            if mode == 'closed':
                ui.label('감시 대상 관리').classes('text-lg font-semibold')
                ui.label('대상을 선택하고 수정하거나 새 파이프라인을 추가하세요.').classes('text-sm text-grey-7')
                return
            ui.label('파이프라인 수정' if watch else '파이프라인 추가').classes('text-lg font-semibold')
            values = watch or {'name': '', 'definition_id': '', 'branch': '', 'url': '',
                               'enabled': True, 'results': ['failed']}
            name = ui.input('표시 이름', value=values['name']).props('outlined dense').classes('w-full')
            definition = ui.input('Definition ID', value=str(values['definition_id'])).props(
                'outlined dense inputmode=numeric').classes('w-full')
            branch = ui.input('브랜치 (비우면 전체)', value=values['branch'].removeprefix('refs/heads/')).props(
                'outlined dense').classes('w-full')
            url = ui.input('웹페이지 URL (선택)', value=values['url']).props(
                'outlined dense').classes('w-full')
            enabled = ui.switch('감시 켜기', value=bool(values['enabled']))
            ui.label('Windows 알림 · hotkeys.exe notify').classes('text-sm font-semibold')
            with ui.row().classes('gap-1'):
                checks = {key: ui.checkbox(label, value=key in values['results'])
                          for key, label in ALERT_OPTIONS.items()}

            async def save():
                nonlocal selected_id, selected_run_id
                try:
                    selected_id = store.save(
                        definition_id=definition.value, name=name.value, branch=branch.value,
                        url=url.value, enabled=enabled.value,
                        results=[key for key, checkbox in checks.items() if checkbox.value],
                        watch_id=watch['id'] if watch else None,
                    )
                except ValueError as error:
                    ui.notify(str(error), type='warning')
                    return
                selected_run_id = None
                show_editor.refresh()
                await refresh_view()
                await check_now()

            with ui.row().classes('w-full justify-end gap-2'):
                ui.button('취소', on_click=lambda: show_editor.refresh()).props('flat')
                ui.button('저장', on_click=save).mark('pipeline-save')

    async def show_failure_log(build_id, log_id):
        with ui.dialog() as dialog, ui.card().classes('w-full max-w-5xl'):
            ui.label('실패 로그 · 마지막 120줄').classes('text-lg font-semibold')
            content = ui.label('조회 중…').classes('w-full whitespace-pre-wrap break-all font-mono text-xs')
            ui.button('닫기', on_click=dialog.close).props('flat')
        dialog.open()
        try:
            async with monitor.client_factory() as client:
                content.set_text(await client.build_log(build_id, log_id) or '표시할 로그가 없습니다.')
        except (ValueError, RuntimeError) as error:
            content.set_text(str(error))

    @ui.refreshable
    def show_detail():
        watch, run = get_selected(), get_run()
        with ui.card().classes('w-full min-w-0 gap-3'):
            if not watch:
                ui.label('등록된 파이프라인이 없습니다.').classes('text-grey-7')
                return
            if watch['error']:
                ui.label(watch['error']).classes('text-negative')
            if not run:
                ui.label('아직 조회된 실행이 없습니다.').classes('text-grey-7')
                return

            status = state_label(run['status'], run['result'])
            with ui.row().classes('w-full items-center justify-between'):
                with ui.row().classes('items-center'):
                    ui.label(watch['name']).classes('text-lg font-semibold')
                    ui.badge(status, color=STATUS_COLORS.get(status, 'grey'))
                with ui.row().classes('items-center'):
                    if (log_id := detail.get('log_id')) is not None:
                        ui.button('실패 로그 보기', on_click=lambda: show_failure_log(
                            run['id'], log_id)).props('outline dense')
                    if target := target_for(watch, run):
                        link_button('ADO에서 실행 열기 ↗', target)
            branch = run['branch'].removeprefix('refs/heads/') or '—'
            ui.label(f"실행 #{run['number']} · {branch}{_duration(run)}").classes('text-sm text-grey-7')
            if detail_error:
                ui.label(f'실행 단계 조회 실패 · {detail_error}').classes('text-negative')
            if detail.get('stages'):
                with ui.row().classes('w-full gap-2'):
                    for name, stage_status in detail['stages']:
                        with ui.row().classes('items-center gap-2 rounded-lg border px-3 py-2'):
                            ui.label(name).classes('font-semibold')
                            ui.badge(stage_status, color=STATUS_COLORS.get(stage_status, 'grey'))
            if task := detail.get('task') or run.get('task'):
                ui.label(f'진행 중 · {task}').classes('text-info')
            if failure := detail.get('failure') or run.get('failure'):
                issue = detail.get('issue')
                ui.label(f'{failure} · {issue}' if issue else failure).classes(
                    'text-negative whitespace-pre-wrap break-words')
            with ui.row().classes('items-center gap-2'):
                ui.label('최근 결과').classes('text-sm font-semibold')
                for item in watch['history'][:8]:
                    result = state_label(item['status'], item['result'])
                    ui.button(f"#{item['number']} {result}", on_click=lambda _, i=item['id']: select_run(i)).props(
                        'dense ' + ('outline' if item['id'] == run['id'] else 'flat'))

    @ui.refreshable
    def show_alert(alert=None):
        with ui.card().classes('w-full gap-2'):
            ui.label('최근 알림').classes('text-lg font-semibold')
            if not alert:
                ui.label('전송한 알림이 없습니다.').classes('text-grey-7')
                return
            labels = {'pending': '대기', 'dispatching': '실행 요청 중', 'sent': '팝업 실행 요청됨', 'error': '실행 실패'}
            ui.label(f"{labels[alert['state']]} · {_time(alert['created'])}").classes('text-xs text-grey-7')
            ui.label(alert['title']).classes('font-semibold')
            ui.label(alert['message']).classes('whitespace-pre-wrap break-words')
            if alert['error']:
                ui.label(alert['error']).classes('text-negative')

    @ui.refreshable
    def show_telegram_alert(alert=None):
        if not can_manage_telegram:
            return
        with ui.card().classes('w-full gap-2'):
            ui.label('최근 텔레그램 알림').classes('text-lg font-semibold')
            if not alert:
                ui.label('발송 이력 없음').classes('text-grey-7')
                return
            labels = {'pending': '대기', 'dispatching': 'Pi 접수 요청 중', 'queued': 'Pi 접수',
                      'error': '접수 미확인', 'canceled': '발송 취소'}
            ui.label(f"{labels[alert['state']]} · {_time(alert['created'])}").classes('text-xs text-grey-7')
            if alert['is_test']:
                ui.label('대시보드 텔레그램 테스트 알림')
            else:
                ui.label(f"이름: {alert['name']}\n실행 시각: {alert['start_kst']}\n상태: {EVENT_LABELS[alert['result']]}").classes(
                    'whitespace-pre-wrap break-words')
            if alert['error']:
                ui.label(alert['error']).classes('text-negative')

    def show_telegram_settings():
        if not can_manage_telegram:
            return
        config = store.telegram.settings()
        targets = {w['id']: w['name'] for w in store.watches()}
        selected_targets = [i for i in config.watch_ids if i in targets]
        with ui.dialog() as dialog, ui.card().classes('w-full max-w-xl gap-3'):
            ui.label('텔레그램 알림 설정').classes('text-lg font-semibold')
            enabled = ui.switch('자동 발송', value=config.enabled).mark('telegram-auto')
            port = ui.input('PicoLink 데이터 COM', value=config.port, placeholder='COM4').props(
                'outlined dense').classes('w-full').mark('telegram-com')
            chosen = ui.select(targets, value=selected_targets, multiple=True,
                               label='자동 발송할 감시 대상').classes('w-full').props('outlined dense use-chips').mark('telegram-watches')
            with ui.row().classes('gap-1'):
                checks = {key: ui.checkbox(label, value=key in config.results).mark(f'telegram-result-{key}')
                          for key, label in EVENT_LABELS.items()}
            ui.label('선택한 대상의 표시 이름·실행 시작 시각(KST)·상태만 보내요. 브랜치·URL·로그는 보내지 않아요.').classes(
                'text-xs text-grey-7 whitespace-normal')
            ui.label('PicoLink 0.6.1 Windows EXE와 Pi 웹의 텔레그램 중계가 필요해요.').classes('text-xs text-grey-7')
            with ui.column().classes('w-full rounded border p-3 gap-1'):
                ui.label('외부로 보내는 내용 · 미리보기').classes('text-sm font-semibold')
                preview = ui.label('').classes('whitespace-pre-wrap text-sm')
            def update_preview():
                selected = next(iter(chosen.value or []), None)
                alias = targets.get(selected) or '예시 파이프라인'
                if not valid_name(alias):
                    alias = '표시 이름을 확인하세요'
                label = next((EVENT_LABELS[key] for key, checkbox in checks.items() if checkbox.value), '실패')
                preview.set_text(f'이름: {alias}\n실행 시각: 2026-12-17 17:30:12\n상태: {label}')
            chosen.on_value_change(lambda _: update_preview())
            for checkbox in checks.values():
                checkbox.on_value_change(lambda _: update_preview())
            update_preview()

            def save():
                try:
                    store.telegram.save(enabled=enabled.value, port=port.value, watch_ids=chosen.value or [],
                                        results=[key for key, checkbox in checks.items() if checkbox.value])
                except ValueError as error:
                    ui.notify(str(error), type='warning')
                    return
                ui.notify('텔레그램 알림 설정을 저장했습니다.', type='positive')
                dialog.close()

            async def test():
                saved = store.telegram.settings()
                if (port.value or '').strip().upper() != saved.port:
                    ui.notify('변경한 데이터 COM을 먼저 저장하세요.', type='warning')
                    return
                with ui.dialog() as confirm, ui.card():
                    ui.label('Pi에 연결된 1:1 텔레그램 채팅으로 고정 테스트 문구를 보낼까요?')
                    ui.label('파이프라인 정보는 보내지 않습니다.')
                    with ui.row().classes('justify-end w-full'):
                        ui.button('취소', on_click=lambda: confirm.submit(False)).props('flat')
                        ui.button('테스트 알림 전송', on_click=lambda: confirm.submit(True)).mark('telegram-test-confirm')
                if await confirm:
                    ok = await monitor.test_telegram()
                    ui.notify('Pi 접수 · 텔레그램에서 수신을 확인하세요.' if ok else 'Pi 접수 미확인 · 최근 알림을 확인하세요.',
                              type='positive' if ok else 'warning')
                    show_telegram_alert.refresh(store.telegram.latest())

            with ui.row().classes('w-full justify-end'):
                ui.button('닫기', on_click=dialog.close).props('flat')
                ui.button('테스트 발송', on_click=test).props('outline').mark('telegram-test')
                ui.button('설정 저장', on_click=save).mark('telegram-save')
        dialog.open()

    async def refresh_view():
        nonlocal watches, selected_id, selected_run_id, detail_key, detail, detail_error, initialized
        new_watches = {watch['id']: watch for watch in store.watches()}
        previous = get_selected()
        watches = new_watches
        if selected_id not in watches:
            selected_id = next(iter(watches), None)
            selected_run_id = None
        watch, run = get_selected(), get_run()
        rows = [_grid_row(item) for item in watches.values()]
        selection = [row for row in rows if row['id'] == selected_id]
        if rows != grid.rows:
            grid.update_rows(rows, clear_selection=False)
        if selection != grid.selected:
            grid.selected = selection
        edit_button.set_enabled(watch is not None)
        delete_button.set_enabled(watch is not None)
        paused = store.paused
        timestamps = [item['checked'] for item in watches.values() if item['checked']]
        enabled = any(item['enabled'] for item in watches.values())
        health = '일시정지' if paused else '감시 중' if enabled else '감시 대상 없음'
        status_label.set_text(f'{health} · {POLL_SECONDS}초 간격 · 최근 확인 {_time(max(timestamps, default=None))}')
        pause_button.set_text('감시 재개' if paused else '일시정지')
        check_button.set_enabled(enabled and not paused)
        if previous != watch or not initialized:
            toolbar_link.refresh()
        initialized = True
        alert = store.latest_alert()
        if alert != show_alert_state[0]:
            show_alert_state[0] = alert
            show_alert.refresh(alert)

        if can_manage_telegram:
            telegram_alert = store.telegram.latest()
            if telegram_alert != telegram_alert_state[0]:
                telegram_alert_state[0] = telegram_alert
                show_telegram_alert.refresh(telegram_alert)

        key = (selected_id, run['id'], run['status'], run['result'],
               run['stage'], run.get('task'), run['failure']) if run else None
        if key == detail_key:
            if previous != watch:
                show_detail.refresh()
            return
        detail_key, detail, detail_error = key, {}, ''
        show_detail.refresh()
        if run and run['started']:
            try:
                async with monitor.client_factory() as client:
                    fetched = timeline_details(await client.build_timeline(run['id']))
                if detail_key == key:
                    detail = fetched
            except (ValueError, RuntimeError) as error:
                if detail_key == key:
                    detail_error = str(error)
            if detail_key == key:
                show_detail.refresh()

    async def select_watch(watch_id):
        nonlocal selected_id, selected_run_id
        if watch_id not in watches:
            return
        selected_id, selected_run_id = watch_id, None
        show_editor.refresh()
        toolbar_link.refresh()
        show_detail.refresh()
        await refresh_view()

    async def select_checkbox(event):
        if event.selection:
            await select_watch(event.selection[0]['id'])

    async def select_run(run_id):
        nonlocal selected_run_id
        selected_run_id = run_id
        await refresh_view()

    async def delete_selected():
        watch = get_selected()
        if not watch:
            return
        with ui.dialog() as dialog, ui.card():
            ui.label(f"‘{watch['name']}’ 감시를 삭제할까요?")
            with ui.row().classes('justify-end w-full'):
                ui.button('취소', on_click=lambda: dialog.submit(False)).props('flat')
                ui.button('삭제', on_click=lambda: dialog.submit(True), color='negative').mark(
                    'pipeline-confirm-delete')
        if await dialog:
            store.delete(watch['id'])
            show_editor.refresh()
            await refresh_view()

    async def check_now():
        await monitor.poll()
        await refresh_view()

    async def toggle_pause():
        store.set_paused(not store.paused)
        await refresh_view()
        if not store.paused:
            await check_now()

    show_alert_state = [None]
    telegram_alert_state = [None]
    can_manage_telegram = local_telegram and local_listener()
    with ui.row().classes('w-full items-center justify-end gap-2'):
        status_label = ui.label('감시 상태 확인 중').classes('text-sm')
        check_button = ui.button('지금 확인', on_click=check_now).props('outline dense')
        pause_button = ui.button('일시정지', on_click=toggle_pause).props('outline dense')
    with ui.row().classes('w-full items-start gap-4 flex-wrap xl:flex-nowrap'):
        with ui.column().classes('min-w-0 grow basis-full xl:basis-0 gap-4'):
            with ui.card().classes('w-full min-w-0 gap-3'):
                with ui.row().classes('w-full items-center justify-between'):
                    ui.label('파이프라인 모니터').classes('text-lg font-semibold')
                    with ui.row().classes('items-center gap-2'):
                        toolbar_link()
                        if can_manage_telegram:
                            ui.button('알림 설정', icon='notifications', on_click=show_telegram_settings).props(
                                'outline').mark('telegram-settings')
                        ui.button('추가', icon='add', on_click=lambda: show_editor.refresh('add')).mark('pipeline-add')
                        edit_button = ui.button('수정', on_click=lambda: show_editor.refresh('edit')).props('outline')
                        delete_button = ui.button('삭제', on_click=delete_selected, color='negative').props(
                            'outline').mark('pipeline-delete')
                grid = ui.table(
                    columns=[{'name': key, 'field': key, 'label': label, 'align': 'left', 'sortable': True}
                             for key, label in COLUMNS.items()],
                    rows=[], row_key='id', pagination=10, selection='single',
                ).classes('w-full').props('flat dense no-data-label="등록된 파이프라인이 없습니다."').mark('pipeline-grid')
                grid.add_slot('body-cell-status', '''
                    <q-td :props="props">
                      <q-badge :color="({
                        '성공': 'positive', '실패': 'negative',
                        '실행 중': 'info', '부분 성공': 'warning'
                      })[props.value] || 'grey'">{{ props.value }}</q-badge>
                    </q-td>
                ''')
                grid.on('rowClick', lambda event: select_watch(event.args),
                        js_handler='(_event, row) => emit(row.id)')
                grid.on_select(select_checkbox)

            show_detail()
        with ui.column().classes('w-full xl:w-80 shrink-0 gap-4'):
            show_editor()
            show_alert()
            show_telegram_alert()

    ui.timer(3, refresh_view)
