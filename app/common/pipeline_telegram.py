"""Opt-in, local-only pipeline notifications through PicoLink PL5."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import unicodedata
from uuid import uuid4

from app.ai_chat.client import PORT, Settings as PicoSettings
from app.runtime import workspace_root

SETTING = 'pipeline_monitor.telegram'
EVENT_LABELS = {'failed': '실패', 'partiallySucceeded': '부분 성공', 'succeeded': '성공', 'canceled': '취소'}
KST = timezone(timedelta(hours=9))
LOOPBACK_NAMES = {'127.0.0.1', '::1', 'localhost'}


def utcnow():
    return datetime.now(timezone.utc)


def local_listener():
    return os.getenv('DASHBOARD_HOST', '127.0.0.1').strip().lower() in LOOPBACK_NAMES


def valid_name(name):
    return (isinstance(name, str) and 1 <= len(name) <= 80 and name == name.strip()
            and all(unicodedata.category(char)[0] != 'C' and char not in '\u2028\u2029' for char in name))


def kst_start(value):
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.replace(tzinfo=stamp.tzinfo or timezone.utc).astimezone(KST).strftime('%Y-%m-%d %H:%M:%S')
    except (ValueError, TypeError, OverflowError):
        return '미확인'


def normalize_result(result):
    return 'partiallySucceeded' if result == 'succeededWithIssues' else result


@dataclass(frozen=True)
class TelegramSettings:
    enabled: bool = False
    port: str = 'COM4'
    results: tuple = ('failed',)
    watch_ids: tuple = ()
    since: str = ''

    @classmethod
    def parse(cls, raw, default_port='COM4'):
        try:
            value = json.loads(raw)
            enabled, port, results, watches = value['enabled'], value['port'], value['results'], value['watch_ids']
            since = value['since']
            if (type(enabled) is not bool or not PORT.fullmatch(port)
                    or not isinstance(results, list) or not set(results) <= EVENT_LABELS.keys()
                    or not isinstance(watches, list) or not all(type(i) is int and i > 0 for i in watches)
                    or not isinstance(since, str)):
                raise ValueError
            return cls(enabled, port, tuple(results), tuple(watches), since)
        except (ValueError, TypeError, KeyError):
            return cls(port=default_port if PORT.fullmatch(default_port) else 'COM4')


class TelegramStore:
    def __init__(self, db):
        self.db = db
        with db.connect() as con:
            con.executescript('''
                CREATE TABLE IF NOT EXISTS pipeline_telegram_alerts (
                    id TEXT PRIMARY KEY, project TEXT NOT NULL, build_id INTEGER,
                    watch_id INTEGER, name TEXT NOT NULL, start_kst TEXT NOT NULL,
                    result TEXT NOT NULL, is_test INTEGER NOT NULL DEFAULT 0,
                    state TEXT NOT NULL DEFAULT 'pending', error TEXT NOT NULL DEFAULT '',
                    created TEXT NOT NULL, dispatch_started TEXT, UNIQUE(project, build_id));
                CREATE INDEX IF NOT EXISTS pipeline_telegram_pending ON pipeline_telegram_alerts(state, created);
            ''')

    def settings(self, con=None):
        if con is not None:
            row = con.execute('SELECT value FROM settings WHERE key=?', (SETTING,)).fetchone()
            return TelegramSettings.parse(row['value']) if row else TelegramSettings()
        return TelegramSettings.parse(self.db.setting(SETTING, '{}'), PicoSettings.load(self.db).port)

    def save(self, *, enabled, port, results, watch_ids):
        port = str(port or '').strip().upper()
        if not PORT.fullmatch(port):
            raise ValueError('PicoLink 데이터 COM 번호를 입력하세요. 예: COM4')
        if not set(results) <= EVENT_LABELS.keys():
            raise ValueError('텔레그램 알림 조건을 확인하세요.')
        if any(type(i) is not int or i <= 0 for i in watch_ids):
            raise ValueError('자동 발송할 감시 대상을 다시 선택하세요.')
        with self.db.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            available = {row['id']: row['name'] for row in con.execute('SELECT id,name FROM pipeline_watches')}
            if not set(watch_ids) <= available.keys():
                raise ValueError('자동 발송할 감시 대상을 다시 선택하세요.')
            if enabled and (not results or not watch_ids):
                raise ValueError('자동 발송할 감시 대상과 알림 조건을 선택하세요.')
            if enabled and any(not valid_name(available[i]) for i in watch_ids):
                raise ValueError('알림 대상의 표시 이름은 한 줄, 최대 80자로 설정하세요.')
            old = self.settings(con)
            values = dict(enabled=bool(enabled), port=port, results=tuple(k for k in EVENT_LABELS if k in results),
                          watch_ids=tuple(sorted(set(watch_ids))))
            if values == {k: getattr(old, k) for k in values}:
                # Persist an explicit saved port even when matching defaults.
                since = old.since
            else:
                since = utcnow().isoformat()
                con.execute("UPDATE pipeline_telegram_alerts SET state='canceled' WHERE state='pending'")
            con.execute('INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                        (SETTING, json.dumps({**values, 'since': since})))

    def enqueue(self, con, watch, project, events, checked):
        config = self.settings(con)
        if not config.enabled or watch['id'] not in config.watch_ids or not valid_name(watch['name']):
            return
        for event in events:
            status = normalize_result(event['result'])
            if status not in config.results or not config.since or event['finished_at'] < config.since:
                continue
            con.execute('''
                INSERT OR IGNORE INTO pipeline_telegram_alerts
                  (id, project, build_id, watch_id, name, start_kst, result, created)
                VALUES (?,?,?,?,?,?,?,?)''',
                ('pipeline-' + uuid4().hex, project, event['id'], watch['id'], watch['name'],
                 kst_start(event.get('started')), status, checked))

    def cancel_watch(self, con, watch_id):
        con.execute("UPDATE pipeline_telegram_alerts SET state='canceled' WHERE watch_id=? AND state='pending'",
                    (watch_id,))

    def claim(self):
        with self.db.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            config = self.settings(con)
            stamp = utcnow()
            con.execute("""
                UPDATE pipeline_telegram_alerts SET state='error', error='접수 여부 미확인 · 자동 재발송 안 함'
                WHERE state='dispatching' AND dispatch_started < ?""", ((stamp - timedelta(minutes=2)).isoformat(),))
            if (not config.enabled or not config.watch_ids or not local_listener()
                    or con.execute("SELECT 1 FROM settings WHERE key='pipeline_monitor.paused' AND value='1'").fetchone()):
                return None
            # No old notification flood after a long outage.
            con.execute("UPDATE pipeline_telegram_alerts SET state='canceled' WHERE state='pending' AND created < ?",
                        ((stamp - timedelta(minutes=10)).isoformat(),))
            marks = ','.join('?' for _ in config.watch_ids)
            row = con.execute(f'''
                UPDATE pipeline_telegram_alerts SET state='dispatching', dispatch_started=?
                WHERE id=(
                  SELECT a.id FROM pipeline_telegram_alerts a JOIN pipeline_watches w ON a.watch_id=w.id
                  WHERE a.state='pending' AND a.is_test=0 AND w.enabled AND w.id IN ({marks})
                  ORDER BY a.created, a.rowid LIMIT 1
                ) RETURNING *''', (stamp.isoformat(), *config.watch_ids)).fetchone()
            return (config, dict(row)) if row else None

    def create_test(self):
        identifier, stamp = 'test-' + uuid4().hex, utcnow().isoformat()
        with self.db.connect() as con:
            row = con.execute('''
                INSERT INTO pipeline_telegram_alerts
                    (id,project,name,start_kst,result,is_test,state,created,dispatch_started)
                VALUES (?,'','테스트','','',1,'dispatching',?,?) RETURNING *''', (identifier, stamp, stamp)).fetchone()
            return dict(row)

    def finish(self, identifier, error=''):
        with self.db.connect() as con:
            con.execute('UPDATE pipeline_telegram_alerts SET state=?, error=? WHERE id=? AND state=\'dispatching\'',
                        ('error' if error else 'queued', error, identifier))

    def latest(self):
        with self.db.connect() as con:
            row = con.execute('SELECT * FROM pipeline_telegram_alerts ORDER BY rowid DESC LIMIT 1').fetchone()
            return dict(row) if row else None


def send_telegram_pipeline(db, port, payload):
    if os.name != 'nt' or not local_listener():
        raise OSError('텔레그램 전송은 Windows 로컬 Dashboard에서만 사용할 수 있습니다.')
    if not PORT.fullmatch(port):
        raise OSError('데이터 COM 번호를 확인하세요.')
    shared = os.environ.get('KJA_PORTABLE_PICO_LINK', '') or PicoSettings.load(db).executable
    configured = os.environ.get('DASHBOARD_TELEGRAM_PICO_LINK_EXE', '').strip()
    path = Path(configured or shared or workspace_root() / 'tools' / 'pico-link' / 'pico-link.exe')
    if path.suffix.lower() != '.exe' or not path.is_absolute() or not path.is_file():
        raise OSError('PicoLink 0.6.1 EXE의 전체 경로를 설정하세요. Java JAR는 지원하지 않습니다.')
    body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(body) > 4096:
        raise OSError('알림 크기를 확인하세요.')
    try:
        proc = subprocess.run(
            [str(path), 'telegram-pipeline', '--port', port], input=body,
            capture_output=True, timeout=12, check=False, shell=False,
            env={key: os.environ[key] for key in ('SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'LOCALAPPDATA')
                 if key in os.environ},
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except subprocess.TimeoutExpired:
        raise OSError('Pi 접수 여부 미확인 · 시간 초과 · 자동 재발송 안 함') from None
    except OSError:
        raise OSError('PicoLink 실행 실패 · EXE 경로와 실행 권한을 확인하세요.') from None
    if proc.returncode or proc.stdout.strip() != b'QUEUED':
        # Never show process stderr; it can contain local information.
        raise OSError('Pi 접수 미확인 · PicoLink 버전, 데이터 COM과 Pi 중계 설정을 확인하세요.')
