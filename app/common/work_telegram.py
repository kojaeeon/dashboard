"""Local Work chat client for the existing private PicoLink Telegram route."""
import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import unicodedata

from app.ai_chat.client import PORT, Settings as PicoSettings
from app.common.pipeline_telegram import SETTING, TelegramSettings, local_listener
from app.runtime import workspace_root

MAX_TEXT_BYTES = 1600
MAX_HISTORY = 100
MAX_RESPONSE = 512 * 1024
STATUSES = {
    'received': '수신', 'queued': 'Pi 접수', 'sending': '발송 중', 'sent': '발송 완료',
    'failed': '발송 실패', 'canceled': '취소됨', 'expired': '만료됨',
}
KST = timezone(timedelta(hours=9))


def settings_for(db):
    existing = PicoSettings.load(db)
    return TelegramSettings.parse(db.setting(SETTING, '{}'), existing.port)


def valid_text(value):
    if not isinstance(value, str) or not value.strip() or any(
            (unicodedata.category(char)[0] == 'C' and char not in '\n\t' and char not in '\u200c\u200d') or char in '\u2028\u2029'
            for char in value):
        return False
    try:
        return len(value.encode('utf-8')) <= MAX_TEXT_BYTES
    except UnicodeError:
        return False


def read_history(raw):
    try:
        value = json.loads(raw)
        items = value['items']
        if set(value) != {'items'} or not isinstance(items, list) or len(items) > MAX_HISTORY:
            raise ValueError
        last = 2**63
        result = []
        for row in items:
            if set(row) != {'seq', 'direction', 'text', 'at', 'status'}:
                raise ValueError
            seq, direction, text, stamp, status = (
                row['seq'], row['direction'], row['text'], row['at'], row['status'])
            if (type(seq) is not int or not 0 < seq < last
                    or direction not in ('in', 'out') or status not in STATUSES
                    or (status == 'received') != (direction == 'in')
                    or type(stamp) is not int or not 0 <= stamp <= 253402268399
                    or not isinstance(text, str) or not text.strip() or len(text.encode()) > 4096):
                raise ValueError
            display = datetime.fromtimestamp(stamp, KST).strftime('%m-%d %H:%M')
            safe_text = ''.join(char for char in text if unicodedata.category(char)[0] != 'C'
                                or char in '\n\t\u200c\u200d')
            if not safe_text.strip():
                raise ValueError
            result.append({'seq': seq, 'direction': direction, 'text': safe_text,
                           'time': display, 'status': status})
            last = seq
        return list(reversed(result))
    except (KeyError, TypeError, ValueError, OverflowError, OSError, RecursionError):
        raise ValueError('PicoLink 대화 응답 형식을 확인하세요.') from None


class WorkTelegram:
    def __init__(self, db):
        self.db = db

    @property
    def port(self):
        return settings_for(self.db).port

    def _command(self, operation):
        if os.name != 'nt' or not local_listener():
            raise OSError('텔레그램 대화는 Windows 로컬 Dashboard에서만 사용할 수 있습니다.')
        port = self.port
        if not PORT.fullmatch(port):
            raise OSError('Work 알림 설정 또는 AI Chat 연결 설정에서 데이터 COM 번호를 확인하세요.')
        shared = os.environ.get('KJA_PORTABLE_PICO_LINK', '') or PicoSettings.load(self.db).executable
        configured = os.environ.get('DASHBOARD_TELEGRAM_PICO_LINK_EXE', '').strip()
        path = Path(configured or shared or workspace_root() / 'tools' / 'pico-link' / 'pico-link.exe')
        if path.suffix.lower() != '.exe' or not path.is_absolute() or not path.is_file():
            raise OSError('PicoLink 0.6.3 EXE의 절대 경로를 설정하세요. Java JAR는 지원하지 않습니다.')
        launch = {'history': 'telegram-history', 'send': 'telegram-chat-send'}[operation]
        return [str(path), launch, '--port', port]

    async def _request(self, operation, body=None):
        command = self._command(operation)
        try:
            proc = subprocess.Popen(
                command, stdin=subprocess.PIPE if body is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, shell=False,
                env={key: os.environ[key] for key in ('SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'LOCALAPPDATA')
                     if key in os.environ},
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        except OSError:
            raise OSError('PicoLink를 실행하지 못했습니다. EXE 경로를 확인하세요.') from None

        def write_input():
            with proc.stdin as stdin:
                stdin.write(body)

        try:
            async with asyncio.timeout(15 if operation == 'history' else 12):
                if body is not None:
                    await asyncio.to_thread(write_input)
                raw = await asyncio.to_thread(proc.stdout.read, MAX_RESPONSE + 1)
                if len(raw) > MAX_RESPONSE:
                    raise ValueError('최신 100건 응답이 허용 크기를 넘었습니다.')
                if await asyncio.to_thread(proc.wait):
                    raise OSError
                return raw
        except TimeoutError:
            hint = '송신 접수 여부 미확인 · 자동 재전송하지 않았습니다.' if body else '대화 조회 시간이 초과됐습니다.'
            raise OSError(hint) from None
        except OSError:
            hint = ('송신 접수 여부 미확인 · PicoLink 버전·COM·Pi 중계 설정을 확인하세요.'
                    if body else '대화를 읽지 못했습니다. PicoLink 버전·COM·Pi 대화 기록 설정을 확인하세요.')
            raise OSError(hint) from None
        finally:
            if proc.poll() is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await asyncio.to_thread(proc.wait)
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
            proc.stdout.close()

    async def history(self):
        return read_history(await self._request('history'))

    async def send(self, identifier, text):
        if not valid_text(text):
            raise ValueError('메시지는 UTF-8 기준 1,600바이트 이하의 텍스트로 입력하세요.')
        body = json.dumps({'id': identifier, 'text': text}, ensure_ascii=False, separators=(',', ':')).encode()
        if len(body) > 4096:
            raise ValueError('메시지가 너무 큽니다.')
        if (await self._request('send', body)).strip() != b'QUEUED':
            raise OSError('Pi 접수를 확인하지 못했습니다. 최근 이력을 확인하세요.')
