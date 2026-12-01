"""List local Python scripts and show their execution results."""
from nicegui import run, ui

from app.pyscript_runner import list_scripts, run_script


def render() -> None:
    columns = [
        {'name': 'title', 'label': '제목', 'field': 'title', 'align': 'left', 'sortable': True},
        {'name': 'name', 'label': '파일명', 'field': 'name', 'align': 'left', 'sortable': True},
        {'name': 'run', 'label': '실행', 'field': 'name', 'align': 'center'},
    ]

    def refresh() -> None:
        table.rows = list_scripts()

    async def execute(event) -> None:
        name = event.args
        if table.props.get('loading'):
            return
        if not isinstance(name, str) or not any(row['name'] == name for row in table.rows):
            return
        table.props('loading')
        refresh_button.disable()
        status.set_text(f'{name} 실행 중')
        output.set_content('')
        try:
            result = await run.io_bound(run_script, name)
            outcome = '완료' if result.exit_code == 0 else f'실패 (종료 코드 {result.exit_code})'
            status.set_text(f'{name} · {outcome}')
            output.set_content(result.output or '출력 없음')
        except (OSError, ValueError) as exc:
            status.set_text(f'{name} · 실행 실패')
            output.set_content(str(exc))
        finally:
            table.props(remove='loading')
            refresh_button.enable()

    with ui.card().classes('w-full'):
        with ui.row().classes('w-full items-center justify-between'):
            with ui.column().classes('gap-0'):
                ui.label('PyScript').classes('text-lg font-semibold')
                ui.label('app/pyscript/').classes('text-sm text-gray-500')
            refresh_button = ui.button('새로고침', icon='refresh', on_click=refresh).props('flat')
        table = ui.table(columns=columns, rows=[], row_key='name', pagination=15).classes('w-full')
        table.props('no-data-label="app/pyscript/에 Python 파일을 추가하세요."')
        table.add_slot('body-cell-run', '''
            <q-td :props="props">
                <q-btn flat dense icon="play_arrow" label="실행"
                    :disable="$parent.$props.loading"
                    @click.stop="$parent.$emit('run-script', props.row.name)" />
            </q-td>
        ''')
        table.on('run-script', execute)
        status = ui.label('실행할 스크립트를 선택하세요.').classes('text-sm')
        output = ui.code('', language=None).classes('w-full max-h-96 overflow-auto')
    refresh()
