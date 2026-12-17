import asyncio
import json

import pytest
from nicegui import ui
from app.common.database import Database
from app.common.work_telegram import WorkTelegram, read_history, valid_text
from app.pages import work, work_telegram

ROW = dict(seq=42, direction='in', text='확인해 주세요', at=1_800_000_000, status='received')


def test_history_is_bounded_and_renders_plain_text():
    second = dict(seq=43, direction='out', text='<b>plain</b>\u202e', at=ROW['at'], status='queued')
    data = read_history(json.dumps({'items': [second, ROW]}))
    assert [r['seq'] for r in data] == [42, 43]
    assert data[1]['text'] == '<b>plain</b>'
    assert data[1]['status'] == 'queued'
    for bad in ([ROW, second], [dict(ROW, status='sent')], [ROW] * 101, [dict(ROW, at=True)]):
        with pytest.raises(ValueError):
            read_history(json.dumps({'items': bad}))
    assert valid_text('한글\n끝') and not valid_text('a\x00b')
    assert not valid_text('가' * 534)


async def test_bound_input_no_send_without_queue(monkeypatch, tmp_path):
    link = WorkTelegram(Database(tmp_path / 'chat.db'))
    calls = []

    async def mock(operation, body=None):
        calls.append((operation, body))
        return b'OK' if operation == 'send' else json.dumps({'items': [ROW]}).encode()

    monkeypatch.setattr(link, '_request', mock)
    assert (await link.history())[0]['text'] == ROW['text']
    with pytest.raises(OSError, match='접수'):
        await link.send('chat-one', '한글 테스트')
    assert json.loads(calls[-1][1]) == {'id': 'chat-one', 'text': '한글 테스트'}


class FakeLink:
    def __init__(self):
        self.reads, self.sends, self.cancelled = 0, [], False
        self.slow = False

    async def history(self):
        self.reads += 1
        if self.slow:
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                self.cancelled = True
                raise
        return read_history(json.dumps({'items': [ROW]}))

    async def send(self, ident, text):
        self.sends.append((ident, text))


async def test_work_drawer_only_reads_when_open_and_cancels(user, tmp_path):
    db = Database(tmp_path / 'app.db')
    link = FakeLink()

    @ui.page('/telegram-sidebar-test')
    def page():
        open_, close = work_telegram.render(db, link=link)
        work.render(db, open_telegram=open_)

    await user.open('/telegram-sidebar-test')
    await user.should_see('텔레그램 열기')
    assert link.reads == 0 and not link.sends
    user.find(marker='work-telegram-open').click()
    await user.should_see('확인해 주세요')
    assert link.reads == 1
    box = next(iter(user.find(marker='work-telegram-input').elements))
    box.set_value('직접 입력한 답장')
    assert not link.sends
    user.find(marker='work-telegram-send').click()
    await user.should_see('Pi 접수 · 최종 발송과는 별개입니다.')
    assert len(link.sends) == 1 and link.sends[0][1] == '직접 입력한 답장'
    await asyncio.sleep(0)
    link.slow = True
    user.find(marker='work-telegram-refresh').click()
    await asyncio.sleep(0.05)
    user.find(marker='work-telegram-close').click()
    await asyncio.sleep(0.05)
    assert link.cancelled
    old = link.reads
    await asyncio.sleep(0.05)
    assert link.reads == old


async def test_retry_preserves_manual_message_id(user, tmp_path):
    db = Database(tmp_path / 'retry.db')
    link = FakeLink()

    async def uncertain(ident, message):
        link.sends.append((ident, message))
        raise OSError('접수 여부 미확인')

    link.send = uncertain

    @ui.page('/telegram-retry')
    def page():
        open_, _ = work_telegram.render(db, link=link)
        ui.button('열기', on_click=open_,).mark('test-tg-open')

    await user.open('/telegram-retry')
    user.find(marker='test-tg-open').click()
    await user.should_see('확인해 주세요')
    next(iter(user.find(marker='work-telegram-input').elements)).set_value('수동 발송')
    user.find(marker='work-telegram-send').click()
    await user.should_see('접수 여부 미확인')
    assert len(link.sends) == 1
    user.find(marker='work-telegram-send').click()
    await asyncio.sleep(0.05)
    assert len(link.sends) == 2 and link.sends[0] == link.sends[1]
