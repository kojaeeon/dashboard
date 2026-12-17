"""Persistent watches and polling for Azure DevOps pipeline runs."""
import asyncio
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase
import json
import os
import shutil
import sqlite3
import subprocess
from urllib.parse import quote, urlencode, urlsplit

from app.common.ado_client import AdoClient, AdoConfig
from app.common.pipeline_telegram import TelegramStore, local_listener, send_telegram_pipeline

POLL_SECONDS = 15
RESULT_LABELS = {
    'succeeded': '성공', 'partiallySucceeded': '부분 성공', 'succeededWithIssues': '부분 성공',
    'failed': '실패', 'canceled': '취소', 'skipped': '건너뜀', 'abandoned': '중단',
}
STATE_LABELS = {
    'notStarted': '대기', 'pending': '대기', 'inProgress': '실행 중',
    'cancelling': '취소 중', 'postponed': '보류', 'completed': '완료',
}
ALERT_RESULTS = {'succeeded', 'failed', 'canceled'}
PAUSE_SETTING = 'pipeline_monitor.paused'
MAX_HISTORY = 30


def now():
    return datetime.now(timezone.utc)


def read_time(value):
    try:
        parsed = datetime.fromisoformat(value or '')
        return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc).astimezone(timezone.utc)
    except ValueError:
        return None


def state_label(state, result):
    return RESULT_LABELS.get(result) or STATE_LABELS.get(state, state or '—')


def branch_ref(branch):
    branch = branch.strip()
    return f'refs/heads/{branch}' if branch and not branch.startswith('refs/') else branch


def web_url(value):
    value = value.strip()
    if not value:
        return ''
    try:
        parsed = urlsplit(value)
        if parsed.scheme in {'http', 'https'} and parsed.hostname and parsed.username is None:
            if not any(char.isspace() or ord(char) < 32 for char in value) and '\\' not in value:
                return value
    except ValueError:
        pass
    raise ValueError('웹페이지 URL은 올바른 HTTP 또는 HTTPS 주소여야 합니다.')


def ado_project_url(config):
    return f'{config.base_url.rstrip("/")}/{quote(config.project, safe="")}'


def ado_page(config, *, definition_id=None, build_id=None):
    root = ado_project_url(config)
    if build_id is not None:
        return f'{root}/_build/results?{urlencode({"buildId": build_id})}'
    return f'{root}/_build?{urlencode({"definitionId": definition_id})}'


def run_summary(build):
    build_id = int(build['id'])
    return {
        'id': build_id, 'number': build.get('buildNumber') or str(build_id),
        'branch': build.get('sourceBranch') or '', 'status': build.get('status') or '',
        'result': build.get('result') or '', 'queued': build.get('queueTime') or '',
        'started': build.get('startTime') or '', 'finished': build.get('finishTime') or '',
        'stage': '', 'task': '', 'failure': '',
    }


def timeline_details(records):
    by_id = {record.get('id'): record for record in records if record.get('id')}
    stages = [record for record in records if record.get('type') == 'Stage']
    stages = sorted(stages or [record for record in records if record.get('type') == 'Job'],
                    key=lambda record: record.get('order') or 0)
    failure = next((record for record in records
                    if record.get('type') == 'Task' and record.get('result') == 'failed'), None)
    if failure is None:
        failure = next((record for record in reversed(stages) if record.get('result') == 'failed'), None)
    running = next((stage for stage in stages if stage.get('state') == 'inProgress'), None)
    stage_name = (running or next((stage for stage in reversed(stages)
                                  if stage.get('result') not in ('skipped', None)), {})).get('name') or ''
    task = next((record for record in records
                 if record.get('type') == 'Task' and record.get('state') == 'inProgress'), None)
    if failure or task:
        record = failure or task
        parent_id = record.get('parentId')
        while parent_id in by_id:
            parent = by_id.pop(parent_id)
            if parent.get('type') in ('Stage', 'Job'):
                stage_name = parent.get('name') or stage_name
            parent_id = parent.get('parentId')
    errors = (failure or {}).get('issues') or []
    issue = next((str(issue.get('message')) for issue in errors
                  if str(issue.get('type')).lower() == 'error' and issue.get('message')), '')
    return {
        'stages': [(stage.get('name') or '', state_label(stage.get('state'), stage.get('result')))
                   for stage in stages],
        'stage': stage_name, 'task': (task or {}).get('name') or '',
        'failure': (failure or {}).get('name') or '', 'issue': issue,
        'log_id': ((failure or {}).get('log') or {}).get('id'),
    }


def send_popup(title, message):
    if os.name != 'nt':
        raise OSError('Windows 데스크톱에서만 Hotkeys 팝업을 표시할 수 있습니다.')
    configured = os.getenv('DASHBOARD_HOTKEYS_EXE', '').strip()
    command = configured or 'hotkeys.exe'
    executable = command if os.path.dirname(command) and os.path.isfile(command) else shutil.which(command)
    if not executable:
        if configured:
            raise OSError(f'알림 실행 파일을 찾을 수 없습니다. DASHBOARD_HOTKEYS_EXE={configured}')
        raise OSError('DASHBOARD_HOTKEYS_EXE가 로드되지 않았고 PATH에서 hotkeys.exe를 찾을 수 없습니다.')
    subprocess.Popen([os.path.abspath(executable), 'notify', '--title', title, '--message', message],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class PipelineStore:
    def __init__(self, db):
        self.db = db
        with db.connect() as con:
            con.executescript('''
                CREATE TABLE IF NOT EXISTS pipeline_watches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    definition_id INTEGER NOT NULL, name TEXT NOT NULL,
                    branch TEXT NOT NULL, url TEXT NOT NULL, enabled INTEGER NOT NULL,
                    results TEXT NOT NULL, since TEXT NOT NULL,
                    checked TEXT, error TEXT NOT NULL DEFAULT '',
                    history TEXT NOT NULL DEFAULT '[]', revision INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(definition_id, branch));
                CREATE TABLE IF NOT EXISTS pipeline_alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project TEXT NOT NULL, build_id INTEGER NOT NULL, watch_id INTEGER NOT NULL,
                    title TEXT NOT NULL, message TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'pending', error TEXT NOT NULL DEFAULT '',
                    created TEXT NOT NULL, UNIQUE(project, build_id));
            ''')

        self.telegram = TelegramStore(db)

    def watches(self):
        with self.db.connect() as con:
            rows = [dict(row) for row in con.execute('SELECT * FROM pipeline_watches ORDER BY id')]
        for row in rows:
            row['history'] = json.loads(row['history'])
            row['results'] = json.loads(row['results'])
        return rows

    def save(self, *, definition_id, name, branch, url, enabled, results, watch_id=None):
        definition_id = str(definition_id).strip()
        if (not definition_id.isascii() or not definition_id.isdecimal()
                or len(definition_id) > 10 or not 0 < int(definition_id) <= 2147483647):
            raise ValueError('Definition ID에는 Azure DevOps에서 확인한 양의 정수를 입력하세요.')
        definition_id = int(definition_id)
        if not name.strip():
            raise ValueError('표시 이름을 입력하세요.')
        if not set(results) <= ALERT_RESULTS:
            raise ValueError('Windows 알림 유형을 확인하세요.')
        branch = branch_ref(branch)
        values = (definition_id, name.strip(), branch, web_url(url), int(enabled), json.dumps(results))
        stamp = now().isoformat()
        try:
            with self.db.connect() as con:
                if watch_id is None:
                    return con.execute('''
                        INSERT INTO pipeline_watches (definition_id,name,branch,url,enabled,results,since)
                        VALUES (?,?,?,?,?,?,?)''', (*values, stamp)).lastrowid
                old = con.execute('SELECT * FROM pipeline_watches WHERE id=?', (watch_id,)).fetchone()
                if old is None:
                    raise ValueError('감시 대상이 이미 삭제되었습니다.')
                changed = (definition_id, branch) != (old['definition_id'], old['branch'])
                reset = changed or (enabled and not old['enabled'])
                con.execute('''
                    UPDATE pipeline_watches SET definition_id=?, name=?, branch=?, url=?, enabled=?,
                        results=?, since=?, checked=?, history=?, error='', revision=revision+1 WHERE id=?''',
                    (*values, stamp if reset else old['since'], None if reset else old['checked'],
                     '[]' if changed else old['history'], watch_id))
                if changed or not enabled:
                    con.execute("DELETE FROM pipeline_alerts WHERE watch_id=? AND state='pending'", (watch_id,))
                    self.telegram.cancel_watch(con, watch_id)
                return watch_id
        except sqlite3.IntegrityError:
            raise ValueError('같은 Definition ID와 브랜치가 이미 등록되어 있습니다.') from None

    def delete(self, watch_id):
        with self.db.connect() as con:
            con.execute('DELETE FROM pipeline_watches WHERE id=?', (watch_id,))
            self.telegram.cancel_watch(con, watch_id)
            con.execute("DELETE FROM pipeline_alerts WHERE watch_id=? AND state='pending'", (watch_id,))

    @property
    def paused(self):
        return self.db.setting(PAUSE_SETTING) == '1'

    def set_paused(self, paused):
        self.db.set_setting(PAUSE_SETTING, '1' if paused else '0')

    def record_error(self, watch, message):
        with self.db.connect() as con:
            con.execute('UPDATE pipeline_watches SET error=? WHERE id=? AND revision=? AND checked IS ?',
                        (message, watch['id'], watch['revision'], watch['checked']))

    def update(self, watch, checked, history, project, alerts, telegram_events=()):
        with self.db.connect() as con:
            changed = con.execute('''
                UPDATE pipeline_watches SET checked=?, error='', history=?
                WHERE id=? AND revision=? AND checked IS ?
                AND NOT EXISTS (SELECT 1 FROM settings WHERE key=? AND value='1')''',
                (checked, json.dumps(history, ensure_ascii=False), watch['id'], watch['revision'],
                 watch['checked'], PAUSE_SETTING)).rowcount
            if changed:
                con.executemany('''
                    INSERT OR IGNORE INTO pipeline_alerts (project,build_id,watch_id,title,message,created)
                    VALUES (?,?,?,?,?,?)''',
                    [(project, build_id, watch['id'], title, message, checked) for build_id, title, message in alerts])
                if telegram_events:
                    self.telegram.enqueue(con, watch, project, telegram_events, checked)

    def claim_alert(self):
        with self.db.connect() as con:
            row = con.execute('''
                UPDATE pipeline_alerts SET state='dispatching' WHERE id=(
                    SELECT a.id FROM pipeline_alerts a JOIN pipeline_watches w ON w.id=a.watch_id
                    WHERE a.state='pending' AND w.enabled
                    AND NOT EXISTS (SELECT 1 FROM settings WHERE key=? AND value='1') ORDER BY a.id LIMIT 1
                ) RETURNING *''', (PAUSE_SETTING,)).fetchone()
            return dict(row) if row else None

    def finish_alert(self, alert_id, error=''):
        with self.db.connect() as con:
            con.execute('UPDATE pipeline_alerts SET state=?, error=? WHERE id=?',
                        ('error' if error else 'sent', error, alert_id))

    def latest_alert(self):
        with self.db.connect() as con:
            row = con.execute('''
                SELECT a.* FROM pipeline_alerts a JOIN pipeline_watches w ON w.id=a.watch_id
                ORDER BY a.id DESC LIMIT 1''').fetchone()
            return dict(row) if row else None


def pipeline_client():
    # The Work pipeline monitor has its own TLS policy; leave shared ADO clients unchanged.
    verify_tls = os.getenv('ADO_PIPELINE_VERIFY_TLS', '0').strip().lower() not in {'0', 'false'}
    return AdoClient(verify_tls=verify_tls)


class PipelineMonitor:
    def __init__(self, db, *, client_factory=pipeline_client, notifier=send_popup,
                 telegram_notifier=send_telegram_pipeline):
        self.store = PipelineStore(db)
        self.client_factory = client_factory
        self.notifier = notifier
        self.telegram_notifier = telegram_notifier
        self._telegram_lock = asyncio.Lock()
        self._lock = asyncio.Lock()

    async def poll(self):
        if self._lock.locked() or self.store.paused:
            return
        async with self._lock:
            watches = [watch for watch in self.store.watches() if watch['enabled']]
            active = asyncio.Semaphore(4)

            async def scan_watch(watch):
                async with active:
                    if self.store.paused:
                        return
                    try:
                        async with self.client_factory() as client:
                            await self._scan(client, watch)
                    except (ValueError, RuntimeError) as error:
                        self.store.record_error(watch, str(error))

            await asyncio.gather(*(scan_watch(watch) for watch in watches))
            while alert := self.store.claim_alert():
                try:
                    self.notifier(alert['title'], alert['message'])
                except OSError as error:
                    self.store.finish_alert(alert['id'], str(error))
                else:
                    self.store.finish_alert(alert['id'])
            async with self._telegram_lock:
                # Bound each dispatch pass so alerts cannot monopolize the UI timer.
                for _ in range(6):
                    claimed = self.store.telegram.claim()
                    if claimed is None:
                        break
                    settings, alert = claimed
                    current = self.store.telegram.settings()
                    if (not current.enabled or current.port != settings.port or current.since != settings.since
                            or alert['watch_id'] not in current.watch_ids or self.store.paused
                            or not any(w['enabled'] and w['id'] == alert['watch_id'] for w in self.store.watches())):
                        self.store.telegram.finish(alert['id'], '설정이 바뀌어 전송하지 않았습니다.')
                        continue
                    payload = {'id': alert['id'], 'name': alert['name'],
                               'start_kst': alert['start_kst'], 'status': alert['result']}
                    await self._send_telegram(current.port, alert, payload)

    async def _send_telegram(self, port, alert, payload):
        try:
            await asyncio.to_thread(self.telegram_notifier, self.store.db, port, payload)
        except OSError as error:
            self.store.telegram.finish(alert['id'], str(error))
            return False
        self.store.telegram.finish(alert['id'])
        return True

    async def test_telegram(self):
        if not local_listener():
            return False
        async with self._telegram_lock:
            settings = self.store.telegram.settings()
            alert = self.store.telegram.create_test()
            return await self._send_telegram(settings.port, alert, {'id': alert['id'], 'test': True})

    async def _scan(self, client, watch):
        stamp = now()
        since = read_time(watch['since'])
        cursor = read_time(watch['checked']) or since
        branch = watch['branch']
        exact = '' if any(symbol in branch for symbol in '*?[') else branch
        recent, completed = await asyncio.gather(
            client.list_pipeline_builds(watch['definition_id'], branch=exact),
            client.list_pipeline_builds(watch['definition_id'], branch=exact,
                                        finished_since=max(since, cursor - timedelta(seconds=30)).isoformat()),
        )
        history = {item['id']: item for item in watch['history']}
        candidates = {}
        telegram_events = {}
        telegram = self.store.telegram.settings() if local_listener() else None
        for raw in [*recent, *completed]:
            run = run_summary(raw)
            if branch and not fnmatchcase(run['branch'], branch):
                continue
            old = history.get(run['id'], {})
            run.update(stage=old.get('stage', ''), task=old.get('task', ''), failure=old.get('failure', ''))
            history[run['id']] = run
            finished = read_time(run['finished'])
            if run['status'] == 'completed' and finished and since <= finished <= stamp:
                if run['result'] in watch['results']:
                    candidates[run['id']] = run
                if telegram and telegram.enabled and watch['id'] in telegram.watch_ids:
                    telegram_events[run['id']] = {
                        'id': run['id'], 'result': run['result'], 'started': run['started'],
                        'finished_at': finished.isoformat(),
                    }

        latest = sorted(history.values(), key=lambda run: (run['queued'], run['id']), reverse=True)[:MAX_HISTORY]
        detail_runs = {run['id']: run for run in candidates.values()
                       if run['result'] == 'failed' and not run['failure']}
        if (latest and latest[0]['started']
                and (latest[0]['status'] == 'inProgress' or not latest[0]['stage'])):
            detail_runs[latest[0]['id']] = latest[0]
        for run in detail_runs.values():
            try:
                detail = timeline_details(await client.build_timeline(run['id']))
            except RuntimeError:
                continue
            run['stage'] = detail['stage']
            run['task'] = detail['task']
            run['failure'] = detail['failure']

        alerts = []
        for run in sorted(candidates.values(), key=lambda item: (item['finished'], item['id'])):
            result = RESULT_LABELS[run['result']]
            step = ' › '.join(part for part in (run['stage'], run['failure']) if part)
            message = f"{watch['name']} #{run['number']}"
            if step:
                message += f'\n{step}'
            alerts.append((run['id'], f'파이프라인 {result}', message.replace('\0', '')))
        self.store.update(watch, stamp.isoformat(), latest, ado_project_url(client.config), alerts,
                          sorted(telegram_events.values(), key=lambda event: (event['finished_at'], event['id'])))
