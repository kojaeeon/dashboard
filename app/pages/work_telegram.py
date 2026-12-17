"""On-demand private Telegram conversation drawer for Work."""
import asyncio
from uuid import uuid4

from nicegui import ui

from app.common.work_telegram import MAX_HISTORY, STATUSES, WorkTelegram, valid_text


def render(db, *, link=None):
    link = link or WorkTelegram(db)
    read_task = None
    generation = 0
    draft_id, draft_text = '', None
    sending = False

    def busy():
        return sending or (read_task is not None and not read_task.done())

    def buttons():
        send_button.set_enabled(not busy() and valid_text(composer.value))
        refresh_button.set_enabled(not busy())

    def reset_view():
        messages.clear()
        count.set_text(f'최근 {MAX_HISTORY}건')

    def show(rows):
        reset_view()
        count.set_text(f'{len(rows)}건 · 최신 {MAX_HISTORY}건까지')
        with messages:
            if not rows:
                ui.label('아직 이력이 없습니다.').classes('text-sm text-grey-6')
            for row in rows:
                out = row['direction'] == 'out'
                with ui.column().classes('w-full gap-1 ' + ('items-end' if out else 'items-start')):
                    ui.label(row['text']).classes(
                        'max-w-[90%] px-3 py-2 rounded-lg whitespace-pre-wrap break-words'
                        + (' bg-blue-1 text-blue-10' if out else ' bg-grey-2 text-grey-9'))
                    note = row['time'] + (f" · {STATUSES[row['status']]}" if out else '')
                    ui.label(note).classes('text-xs text-grey-6')
        history_box.scroll_to(percent=1.0, duration=0)

    async def load(my_generation):
        nonlocal read_task
        status.set_text('대화 조회 중…')
        try:
            rows = await link.history()
            if drawer.value and generation == my_generation:
                show(rows)
                status.set_text('새로고침하면 최신 이력을 확인할 수 있어요.')
        except asyncio.CancelledError:
            raise
        except (ValueError, OSError) as error:
            if drawer.value and generation == my_generation:
                # An OFF/unpaired/rebound session must not leave stale chat visible.
                reset_view()
                status.set_text(str(error))
        finally:
            if generation == my_generation:
                read_task = None
                buttons()

    def refresh():
        nonlocal read_task
        if drawer.value and not busy():
            read_task = asyncio.create_task(load(generation))
            buttons()

    def stop(clear=True):
        nonlocal read_task, generation
        generation += 1
        if read_task and not read_task.done():
            read_task.cancel()
        read_task = None
        if clear:
            reset_view()
            buttons()

    def set_drawer(event):
        if event.value:
            status.set_text('대화를 불러옵니다.')
            refresh()
        else:
            stop()

    def close():
        if drawer.value:
            drawer.hide()

    def open_():
        drawer.show()

    async def send():
        nonlocal sending, draft_id, draft_text
        if not drawer.value or busy() or not valid_text(composer.value):
            return
        text = composer.value
        if text != draft_text:
            draft_id, draft_text = 'chat-' + uuid4().hex, text
        my_generation = generation
        sending = True
        buttons()
        status.set_text('Pi에 송신 요청 중…')
        ok = False
        try:
            await link.send(draft_id, text)
            ok = True
            if composer.value == text:
                composer.set_value('')
            draft_id, draft_text = '', None
            if drawer.value and my_generation == generation:
                status.set_text('Pi 접수 · 텔레그램 최종 발송은 이력에서 확인하세요.')
                ui.notify('Pi 접수 · 최종 발송과는 별개입니다.', type='positive')
        except (OSError, ValueError) as error:
            if drawer.value and my_generation == generation:
                status.set_text(str(error))
        finally:
            sending = False
            buttons()
        if ok and drawer.value and my_generation == generation:
            refresh()

    with ui.right_drawer(value=False, fixed=True, bordered=True).props('width=420 breakpoint=800').classes(
            'bg-surface p-0').mark('work-telegram-drawer') as drawer:
        with ui.column().classes('w-full h-full p-3 gap-2 no-wrap'):
            with ui.row().classes('w-full items-center justify-between'):
                ui.label('텔레그램 대화').classes('text-lg font-semibold')
                with ui.row().classes('items-center gap-0'):
                    refresh_button = ui.button(icon='refresh', on_click=refresh).props(
                        'flat round dense aria-label="대화 새로고침"').tooltip('대화 새로고침').mark('work-telegram-refresh')
                    ui.button(icon='close', on_click=close).props(
                        'flat round dense aria-label="대화 닫기"').tooltip('닫기').mark('work-telegram-close')
            count = ui.label(f'최근 {MAX_HISTORY}건').classes('text-sm text-grey-6')
            with ui.scroll_area().classes('w-full grow min-h-0').mark('work-telegram-history') as history_box:
                messages = ui.column().classes('w-full gap-3 p-1')
            composer = ui.textarea(placeholder='메시지 입력', on_change=lambda _: buttons()).props(
                'outlined dense rows=2 aria-label="메시지 입력"').classes('w-full').mark('work-telegram-input')
            with ui.row().classes('w-full justify-end'):
                send_button = ui.button('보내기', on_click=send).mark('work-telegram-send').disable()
            status = ui.label('').classes('text-xs break-words text-grey-7').mark('work-telegram-status')
    drawer.on_value_change(set_drawer)
    ui.context.client.on_disconnect(lambda: stop(clear=False))
    return open_, close
