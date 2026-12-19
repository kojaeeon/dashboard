"""Local Script launchpad and human-reviewed signal inbox."""
from datetime import datetime, timedelta, timezone
from sqlite3 import Error as DatabaseError

from nicegui import run, ui
from app.script_runner import list_scripts, resolve, run_script
from app.script_signals import ScriptSignals, binding_kind, display_kind

SIGNAL_STATES = {'pending': '대기', 'running': '실행 중', 'succeeded': '완료',
                 'failed': '실패', 'dismissed': '건너뜀'}
KST = timezone(timedelta(hours=9))


def _kst(value):
    try:
        return datetime.fromisoformat(value).astimezone(KST).strftime('%m-%d %H:%M:%S')
    except (ValueError, TypeError, OverflowError):
        return '—'


def _execution_time(item):
    started = item['started_at']
    label = _kst(started)
    if label == '—' or not item['finished_at']:
        return label
    try:
        seconds = (datetime.fromisoformat(item['finished_at']) - datetime.fromisoformat(started)).total_seconds()
        return f'{label} · {seconds:.2f}초' if seconds >= 0 else label
    except (ValueError, TypeError, OverflowError):
        return label


def render(db, *, local=False):
    if not local:
        with ui.card().classes('w-full'):
            ui.label('Script').classes('text-lg font-semibold')
            ui.label('로컬 Dashboard에서만 스크립트 목록과 실행을 사용할 수 있습니다.')
        return
    signals = ScriptSignals(db)
    busy = False
    rows = {}

    def refresh_scripts():
        rows.clear()
        rows.update({row['id']: row for row in list_scripts()})
        scripts.rows = list(rows.values())
        scripts.update()

    def refresh_inbox():
        auto = signals.auto_runs()

        def auto_label(kind):
            try:
                return '예' if auto.get(binding_kind(kind)) else '아니요'
            except ValueError:
                return '아니요'

        data = [dict(item, received_kst=_kst(item['received']), state_label=SIGNAL_STATES[item['state']],
                     execution_time=_execution_time(item), auto_run_label=auto_label(item['kind']))
                for item in signals.items()]
        if data != inbox.rows:
            inbox.rows = data
            inbox.update()

    async def execute(key, signal=None, remember=False):
        nonlocal busy
        if busy:
            return
        entry = rows.get(key)
        if not entry or not entry['enabled']:
            return
        try:
            resolve(key)
            if signal is not None:
                signals.claim(signal['id'], entry['name'])
                if remember:
                    try:
                        signals.set_binding(signal['kind'], key)
                    except (ValueError, DatabaseError):
                        ui.notify('작업키 연결을 저장하지 못했습니다.', type='warning')
        except (OSError, ValueError, DatabaseError) as error:
            ui.notify(str(error), type='warning')
            refresh_inbox()
            return
        busy = True
        scripts.props('loading')
        status.set_text(f"{entry['name']} 실행 중")
        output.set_content('')
        refresh_inbox()
        success, exit_code = False, None
        try:
            result = await run.io_bound(run_script, key)
            exit_code = result.exit_code
            success = exit_code == 0
            status.set_text(f"{entry['name']} · " + ('완료' if success else f'실패 (종료 코드 {exit_code})'))
            output.set_content(result.output or '출력 없음')
        except (OSError, ValueError) as error:
            status.set_text(f"{entry['name']} · 실행 실패")
            output.set_content(str(error))
        finally:
            busy = False
            scripts.props(remove='loading')
            if signal is not None:
                signals.finish(signal['id'], success, exit_code)
            refresh_inbox()

    def script_choices():
        return {k: f"{e['title']} · {e['folder']}/{e['name']}" for k, e in rows.items() if e['enabled']}

    async def confirm_run(event):
        if busy or type(event.args) is not int:
            return
        signal = next((item for item in signals.items() if item['id'] == event.args and item['state'] == 'pending'), None)
        if signal is None:
            refresh_inbox()
            return
        refresh_scripts()
        choices = script_choices()
        previous = signals.binding(signal['kind'])
        with ui.dialog() as dialog, ui.card().classes('w-full max-w-lg gap-3'):
            ui.label(f"실행 요청 · {signal['kind']}").classes('text-lg font-semibold')
            ui.label('직접 고른 로컬 파일만 실행합니다. 신호의 내용은 실행 인수로 전달하지 않습니다.')
            picker = ui.select(choices, value=previous if previous in choices else None, label='로컬 스크립트').classes(
                'w-full').mark('script-signal-script')
            remember = ui.checkbox('이 작업키에 파일 연결 기억하기')
            with ui.row().classes('w-full justify-end'):
                ui.button('취소', on_click=lambda: dialog.submit(None)).props('flat')
                ui.button('확인 후 실행', on_click=lambda: dialog.submit((picker.value, remember.value))).mark(
                    'script-signal-confirm')
        result = await dialog
        if result and result[0] in choices:
            await execute(result[0], signal, result[1])

    def dismiss(event):
        if type(event.args) is not int:
            return
        try:
            signals.dismiss(event.args)
        except (ValueError, DatabaseError) as error:
            ui.notify(str(error), type='warning')
        refresh_inbox()

    def column(name, label):
        return {'name': name, 'label': label, 'field': name, 'align': 'left', 'sortable': True}

    def manage_bindings():
        refresh_scripts()
        choices = script_choices()
        editing = None

        def reload():
            auto = signals.auto_runs()
            mapping.rows = [
                {'id': kind, 'work_key': display_kind(kind),
                 'file': choices.get(key, '파일 없음 또는 사용할 수 없음'),
                 'auto_run_label': '예' if auto.get(kind) else '아니요'}
                for kind, key in signals.bindings().items()
            ]
            mapping.update()

        def reset():
            nonlocal editing
            editing = None
            work_key.enable()
            work_key.set_value('')
            picker.set_value(None)
            auto_run.set_value(False)
            remove.disable()

        def edit(event):
            nonlocal editing
            kind = event.args
            current = signals.bindings()
            if not isinstance(kind, str) or kind not in current:
                reload()
                return
            editing = kind
            work_key.set_value(display_kind(kind))
            work_key.disable()
            picker.set_value(current[kind] if current[kind] in choices else None)
            auto_run.set_value(signals.auto_run(kind))
            remove.enable()

        def save():
            try:
                kind = editing or binding_kind(work_key.value)
                key = picker.value
                if key not in choices:
                    raise ValueError('로컬 스크립트를 선택하세요.')
                resolve(key)
                if editing is None and kind in signals.bindings():
                    raise ValueError('이미 연결된 작업키예요. 목록에서 수정하세요.')
                signals.set_binding(kind, key)
                signals.set_auto_run(kind, bool(auto_run.value))
            except (ValueError, OSError, DatabaseError) as error:
                ui.notify(str(error), type='warning')
                return
            reload()
            reset()
            refresh_inbox()
            ui.notify('작업키 연결을 저장했습니다.')

        def delete():
            if editing is None:
                return
            try:
                signals.remove_binding(editing)
            except (ValueError, DatabaseError) as error:
                ui.notify(str(error), type='warning')
                return
            reload()
            reset()
            refresh_inbox()
            ui.notify('작업키 연결을 해제했습니다.')

        with ui.dialog() as dialog, ui.card().classes('w-full max-w-2xl gap-3'):
            ui.label('작업키 · 스크립트 연결 관리').classes('text-lg font-semibold')
            ui.label('자동실행을 켠 작업키는 신호가 도착하면 연결된 파일을 바로 실행합니다. '
                     '대기 중인 신호도 곧 실행되니, 켜기 전에 대기함을 확인하세요. '
                     'Pi의 공개 키 목록은 바꾸지 않습니다.').classes('text-sm')
            mapping = ui.table(
                columns=[column('work_key', '작업키(ID)'), column('file', '스크립트 파일'),
                         column('auto_run_label', '자동실행 여부'), column('action', '관리')],
                rows=[], row_key='id', pagination=8,
            ).classes('w-full').mark('script-binding-table').props('no-data-label="연결된 작업키가 없습니다."')
            mapping.add_slot('body-cell-action', """
                <q-td :props="props"><q-btn flat dense label="수정"
                  @click.stop="$parent.$emit('edit-binding', props.row.id)" /></q-td>
            """)
            mapping.on('edit-binding', edit)
            work_key = ui.input('작업키(ID)', placeholder='042731').classes('w-full').mark('script-binding-kind')
            picker = ui.select(choices, label='스크립트 파일').classes('w-full').mark('script-binding-file')
            auto_run = ui.checkbox('자동실행 (신호 도착 시 확인 없이 실행)').mark('script-binding-auto-run')
            with ui.row().classes('w-full justify-end'):
                ui.button('새 연결', on_click=reset).props('flat')
                remove = ui.button('연결 해제', on_click=delete).props('flat').mark('script-binding-remove')
                remove.disable()
                ui.button('연결 저장', on_click=save).mark('script-binding-save')
                ui.button('닫기', on_click=dialog.close).props('flat').mark('script-binding-close')
            reload()
        dialog.open()

    with ui.card().classes('w-full'):
        with ui.row().classes('w-full items-center justify-between'):
            with ui.column().classes('gap-0'):
                ui.label('Script').classes('text-lg font-semibold')
                ui.label('app/script/ · 기존 app/pyscript/ 호환').classes('text-sm text-grey-7')
            ui.button('새로고침', icon='refresh', on_click=refresh_scripts).props('flat')
        scripts = ui.table(
            columns=[column('title', '제목'), column('name', '파일명'), column('type', '유형'),
                     column('folder', '폴더'), column('action', '실행')],
            rows=[], row_key='id', pagination=15,
        ).classes('w-full').mark('script-list').props('no-data-label="app/script/에 로컬 파일을 추가하세요."')
        scripts.add_slot('body-cell-action', """
            <q-td :props="props"><q-btn flat dense icon="play_arrow" label="실행"
              :disable="$parent.$props.loading || !props.row.enabled"
              @click.stop="$parent.$emit('run-local-script', props.row.id)" /></q-td>
        """)
        scripts.on('run-local-script', lambda event: execute(event.args) if isinstance(event.args, str) else None)
        status = ui.label('실행할 스크립트를 선택하세요.').classes('text-sm')
        output = ui.code('', language=None).classes('w-full max-h-96 overflow-auto')
    with ui.card().classes('w-full'):
        with ui.row().classes('w-full items-center justify-between'):
            ui.label('신호 대기함').classes('text-lg font-semibold')
            with ui.row().classes('gap-2'):
                ui.button('관리', icon='settings', on_click=manage_bindings).props('flat').mark('script-binding-manage')
                ui.button('새로고침', icon='refresh', on_click=refresh_inbox).props('flat')
        ui.label('텔레그램 /list → /run <작업키> · 자동실행 작업키는 도착 즉시 실행, 그 외는 확인 후 실행').classes('text-sm text-grey-7')
        inbox = ui.table(
            columns=[column('kind', '작업키'), column('source', '출처'), column('received_kst', '도착(KST)'),
                     column('state_label', '상태'), column('execution_time', '실행시간 (KST)'),
                     column('script', '선택한 파일'),
                     column('auto_run_label', '자동실행 여부'), column('action', '처리')],
            rows=[], row_key='id', pagination=10,
        ).classes('w-full').mark('script-signals').props('no-data-label="수신한 신호가 없습니다."')
        inbox.add_slot('body-cell-action', """
            <q-td :props="props" v-if="props.row.state === 'pending'">
              <q-btn flat dense label="실행 검토" @click.stop="$parent.$emit('review-script-signal', props.row.id)" />
              <q-btn flat dense label="건너뛰기" @click.stop="$parent.$emit('dismiss-script-signal', props.row.id)" />
            </q-td>
            <q-td :props="props" v-else>—</q-td>
        """)
        inbox.on('review-script-signal', confirm_run)
        inbox.on('dismiss-script-signal', dismiss)
    refresh_scripts()
    refresh_inbox()
    ui.timer(4, refresh_inbox)
