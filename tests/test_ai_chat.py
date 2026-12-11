import asyncio
import json
import sys

import pytest

from app.ai_chat.client import Link, Settings, load_catalog, request_bytes, save_catalog
from app.common.database import Database


def test_settings_and_cache_persist_and_preserve_on_invalid_response(tmp_path):
    path = str(tmp_path / 'test.db')
    db = Database(path)
    Settings('COM7', r'C:\tools\pico-link.exe', 'sample/demo').save(db)
    save_catalog(db, {'models': [{'id': 'sample/demo', 'name': 'Demo', 'image': True}]})
    with pytest.raises(ValueError):
        save_catalog(db, {'models': [{'id': 'bad model', 'name': 'Bad', 'image': 'yes'}]})
    reload = Database(path)
    assert Settings.load(reload).port == 'COM7'
    rows, stamp = load_catalog(reload)
    assert rows[0]['id'] == 'sample/demo' and rows[0]['image'] is True and 'T' in stamp


def test_request_only_exposes_manual_text_and_one_bounded_image():
    image = b'\x89PNG\r\n\x1a\n' + b'x'
    frame = request_bytes('질문', 'sample/demo', image)
    meta, data = frame.split(b'\n', 1)
    assert json.loads(meta) == {'goal': '질문', 'model': 'sample/demo', 'mime': 'image/png', 'size': len(image)}
    assert data == image
    with pytest.raises(ValueError):
        request_bytes('질문', 'sample/demo', b'\x89PNG\r\n\x1a\n' + b'x' * (5 * 1024 * 1024))


@pytest.mark.asyncio
async def test_cli_uses_stdin_and_can_receive_cancel(tmp_path):
    script = tmp_path / 'mock.py'
    script.write_text('''
import json,sys
head=json.loads(sys.stdin.buffer.readline())
assert sys.stdin.buffer.read(head['size']).startswith(b'RIFF')
print(json.dumps({'type':'waiting'}), flush=True)
assert sys.stdin.buffer.readline()==b'CANCEL\\\\n'
print(json.dumps({'type':'cancelled'}), flush=True)
'''.replace('\\\\n', '\\n'))
    data = request_bytes('질문', 'sample/demo', b'RIFFabcdWEBP_fake')
    link = Link()
    async def run():
        seen = []
        command = [sys.executable, str(script)]
        async for event in link.events(command, data, True):
            seen.append(event['type'])
            if event['type'] == 'waiting':
                await link.cancel()
        return seen
    assert await asyncio.wait_for(run(), 8) == ['waiting', 'cancelled']

@pytest.mark.parametrize('char', ['한', '😀', '\x01'])
def test_long_question_round_trip(char):
    goal = char * 20_000
    meta = json.loads(request_bytes(goal, 'sample/demo', b'').partition(b'\n')[0])
    assert meta['goal'] == goal
    with pytest.raises(ValueError, match='20,000'):
        request_bytes(goal + char, 'sample/demo', b'')
