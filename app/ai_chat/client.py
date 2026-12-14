"""Local-only dashboard adapter for pico-link's AI JSON event stream."""
import asyncio
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import shutil
from datetime import datetime, timezone

from app.ai_chat.history import MAX_CONTEXT

MAX_IMAGE = 5 * 1024 * 1024
MAX_EVENT = 1024 * 1024
MAX_GOAL = 20_000
PORT = re.compile(r'COM[1-9][0-9]{0,3}\Z')
MODEL = re.compile(r'[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.:+-]+\Z')
from app.runtime import workspace_root


@dataclass
class Settings:
    port: str = 'COM4'
    executable: str = ''
    model: str = ''
    java_path: str = 'java'

    @classmethod
    def load(cls, db):
        try:
            saved = json.loads(db.setting('ai_chat.settings', '{}'))
            return cls(**{key: value for key, value in saved.items()
                          if key in ('port', 'executable', 'model', 'java_path') and isinstance(value, str)})
        except (AttributeError, ValueError, TypeError):
            return cls()

    def save(self, db):
        db.set_setting('ai_chat.settings', json.dumps(asdict(self), ensure_ascii=False))

    def tool(self):
        executable = self.executable or os.environ.get('KJA_PORTABLE_PICO_LINK')
        if executable:
            path = Path(executable)
            if not path.is_absolute() or path.suffix.lower() not in ('.exe', '.jar'):
                raise ValueError('PicoLink EXE 또는 JAR의 전체 경로를 지정하세요.')
        else:
            path = workspace_root() / 'tools' / 'pico-link' / 'pico-link.exe'
        if os.name != 'nt':
            raise ValueError('COM 연결은 Pico가 꽂힌 Windows PC에서만 사용할 수 있어요.')
        if not path.is_file():
            raise ValueError('PicoLink 파일을 찾지 못했습니다. 연결 설정에서 경로를 지정하세요.')
        return str(path)

    def launcher(self):
        tool = self.tool()
        if Path(tool).suffix.lower() == '.jar':
            java = self.java_path.strip() or 'java'
            if not shutil.which(java):
                raise ValueError('Java 실행 파일을 찾지 못했습니다. java.exe 경로를 확인하세요.')
            return [java, '-Dfile.encoding=UTF-8', '-jar', tool]
        return [tool]

    def command(self, operation):
        if operation not in ('list', 'ai-check', 'ai-models', 'ai-ask', 'ai-ask-context'):
            raise ValueError('지원하지 않는 작업입니다.')
        if operation == 'list':
            return [*self.launcher(), 'list']
        if not PORT.fullmatch(self.port):
            raise ValueError('COM 포트를 다시 선택하세요.')
        return [*self.launcher(), operation, '--port', self.port]


def image_type(data):
    if not data or len(data) > MAX_IMAGE:
        raise ValueError('이미지 한 장은 최대 5 MiB까지 첨부할 수 있어요.')
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    raise ValueError('PNG, JPG, WebP만 첨부할 수 있어요.')


def model_rows(value):
    if not isinstance(value, list) or not 1 <= len(value) <= 4096:
        raise ValueError('원격 모델 목록을 확인할 수 없습니다.')
    rows = {}
    for row in value:
        if not isinstance(row, dict):
            raise ValueError('원격 모델 목록 형식이 잘못됐습니다.')
        mid, name, supported = row.get('id'), row.get('name'), row.get('image')
        if not isinstance(mid, str) or len(mid) > 160 or not MODEL.fullmatch(mid):
            raise ValueError('원격 모델 ID가 올바르지 않습니다.')
        if not isinstance(name, str) or not isinstance(supported, bool):
            raise ValueError('원격 모델 목록 형식이 잘못됐습니다.')
        rows[mid] = {'id': mid, 'name': name[:160] or mid, 'image': supported}
    return list(rows.values())


def load_catalog(db):
    try:
        saved = json.loads(db.setting('ai_chat.catalog', '{}'))
        return model_rows(saved['models']), str(saved['updated_at'])
    except (ValueError, TypeError, KeyError):
        return [], ''


def save_catalog(db, event):
    rows = model_rows(event.get('models'))
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    db.set_setting('ai_chat.catalog', json.dumps({'models': rows, 'updated_at': now}, ensure_ascii=False))
    return rows, now


def request_bytes(goal, model, data, context=b''):
    if not goal.strip() or len(goal) > MAX_GOAL:
        raise ValueError(f'질문은 최대 {MAX_GOAL:,}자예요. 초과한 원문은 입력창에 남아 있어요.')
    if not MODEL.fullmatch(model) or len(model) > 160:
        raise ValueError('모델을 확인하세요.')
    mime = image_type(data) if data else None
    if len(context) > MAX_CONTEXT:
        raise ValueError('이전 맥락은 최대 1MB까지 보낼 수 있어요.')
    meta = {'goal': goal.strip(), 'model': model, 'mime': mime, 'size': len(data)}
    if context:
        meta['context_size'] = len(context)
    return json.dumps(meta, ensure_ascii=False, separators=(',', ':')).encode() + b'\n' + context + data


class Link:
    def __init__(self):
        self.proc = None
        self.cancel_requested = False
        self.request_sent = asyncio.Event()

    async def events(self, command, payload=b'', cancelable=False):
        proc = self.proc = subprocess.Popen(command, stdin=subprocess.PIPE if cancelable else subprocess.DEVNULL,
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        def write():
            try:
                if cancelable:
                    proc.stdin.write(payload)
                    proc.stdin.flush()
            finally:
                loop.call_soon_threadsafe(self.request_sent.set)
        loop = asyncio.get_running_loop()
        # Writing the entire input must not block the UI. Pipe stdout is
        # drained concurrently and every event has a strict size limit.
        writer = asyncio.create_task(asyncio.to_thread(write)) if cancelable else None
        try:
            async with asyncio.timeout(300):
                while raw := await asyncio.to_thread(proc.stdout.readline, MAX_EVENT + 1):
                    if len(raw) > MAX_EVENT:
                        raise ValueError('pico-link 응답이 너무 큽니다.')
                    if command[-1] == 'list':
                        match = re.match(rb'^(COM[1-9][0-9]{0,3})(?:\s|$)', raw, re.I)
                        if match:
                            yield {'type': 'port', 'port': match[1].decode().upper()}
                        continue
                    event = json.loads(raw)
                    if not isinstance(event, dict):
                        raise ValueError('pico-link 응답 형식을 확인하세요.')
                    yield event
                if writer:
                    await writer
                if await asyncio.to_thread(proc.wait) and not self.cancel_requested:
                    raise ValueError('pico-link 실행이 실패했습니다. 포트와 버전을 확인하세요.')
        finally:
            if proc.poll() is None:
                proc.kill()
                await asyncio.to_thread(proc.wait)
            if writer:
                await asyncio.gather(writer, return_exceptions=True)
            if proc.stdin:
                proc.stdin.close()
            proc.stdout.close()
            self.proc = None

    async def cancel(self):
        self.cancel_requested = True
        proc = self.proc
        if not proc:
            return
        try:
            await asyncio.wait_for(self.request_sent.wait(), 3)
            if proc.poll() is None and proc.stdin:
                await asyncio.to_thread(proc.stdin.write, b'CANCEL\n')
                await asyncio.to_thread(proc.stdin.flush)
        except (OSError, TimeoutError):
            if proc.poll() is None:
                proc.kill()
