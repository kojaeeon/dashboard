from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import httpx
import pytest
from nicegui import ui

from app.common import pipeline_telegram as telegram, pipelines
from app.common.ado_client import AdoClient, AdoConfig
from app.common.database import Database
from app.common.pipelines import PipelineMonitor
from app.pages import work


CONFIG = AdoConfig('https://private.example.test/group', 'Internal Project', 'secret-pat', '7.0')


def make_watch(monitor, definition=84, name='표시용 이름', results=()):
    return monitor.store.save(definition_id=definition, name=name, branch='main',
                              url='https://private.example.test/browse',
                              enabled=True, results=list(results))


def raw_build(build_id, definition, result, finish, start=True):
    return {'id': build_id, 'definition': {'id': definition}, 'sourceBranch': 'refs/heads/main',
            'status': 'completed', 'result': result, 'buildNumber': 'internal-1234',
            'queueTime': (finish - timedelta(days=1)).isoformat(),
            'startTime': (finish - timedelta(seconds=4)).isoformat() if start else None,
            'finishTime': finish.isoformat()}


async def test_real_polling_routes_only_opted_in_fields_and_deduplicates(tmp_path, monkeypatch):
    at = datetime(2026, 12, 17, 8, 30, 0, tzinfo=timezone.utc)
    clock = [at]
    monkeypatch.setattr(pipelines, 'now', lambda: clock[0])
    monkeypatch.setattr(telegram, 'utcnow', lambda: clock[0])
    monkeypatch.delenv('DASHBOARD_HOST', raising=False)
    data = []
    calls, popups = [], []

    def ado(request):
        if request.url.path.endswith('/timeline'):
            return httpx.Response(200, json={'records': [{'type': 'Task', 'name': 'private-log', 'result': 'failed'}]})
        chosen = int(request.url.params['definitions'])
        return httpx.Response(200, json={'value': [b for b in data if b['definition']['id'] == chosen]})

    db = Database(tmp_path / 'app.sqlite3')
    client_factory = lambda: AdoClient(CONFIG, transport=httpx.MockTransport(ado))
    make_monitor = lambda: PipelineMonitor(db, client_factory=client_factory,
                                          notifier=lambda *args: popups.append(args),
                                          telegram_notifier=lambda _, port, payload: calls.append((port, payload)))
    monitor = make_monitor()
    chosen = make_watch(monitor, results=('failed',))
    make_watch(monitor, 85, '미선택 이름')
    assert monitor.store.telegram.settings().results == ('failed',)
    assert not monitor.store.telegram.settings().enabled
    clock[0] += timedelta(seconds=1)
    data.append(raw_build(101, 84, 'failed', clock[0]))
    await monitor.poll()
    assert len(popups) == 1
    assert not calls

    clock[0] += timedelta(seconds=1)
    monitor.store.telegram.save(enabled=True, port='com4', results=['failed', 'partiallySucceeded'],
                                watch_ids=[chosen])
    data.append(raw_build(102, 84, 'failed', at + timedelta(seconds=5)))
    data.append(raw_build(103, 84, 'succeededWithIssues', at + timedelta(seconds=6), start=False))
    data.append(raw_build(104, 84, 'succeeded', at + timedelta(seconds=7)))
    data.append(raw_build(105, 85, 'failed', at + timedelta(seconds=8)))
    clock[0] += timedelta(seconds=15)
    await monitor.poll()
    await make_monitor().poll()
    assert len(calls) == 2
    first = calls[0][1]
    assert calls[0][0] == 'COM4'
    assert first == {'id': first['id'], 'name': '표시용 이름', 'start_kst': '2026-12-17 17:30:01', 'status': 'failed'}
    assert calls[1][1]['status'] == 'partiallySucceeded'
    assert calls[1][1]['start_kst'] == '미확인'
    assert monitor.store.telegram.latest()['state'] == 'queued'
    assert len(popups) == 2 and 'private-log' in popups[1][1]

    monitor.store.telegram.save(enabled=False, port='COM4', results=['failed'], watch_ids=[chosen])
    clock[0] += timedelta(seconds=2)
    data.append(raw_build(106, 84, 'failed', clock[0]))
    await monitor.poll()
    assert len(calls) == 2
    clock[0] += timedelta(seconds=2)
    monitor.store.telegram.save(enabled=True, port='COM4', results=['failed'], watch_ids=[chosen])
    await monitor.poll()
    assert len(calls) == 2  # turning ON never replays the run from OFF
    assert await monitor.test_telegram()
    assert calls[-1][1] == {'id': calls[-1][1]['id'], 'test': True}


async def test_send_error_does_not_retry_or_affect_hotkeys(tmp_path, monkeypatch):
    at = datetime(2026, 12, 17, tzinfo=timezone.utc)
    clock = [at]
    monkeypatch.setattr(pipelines, 'now', lambda: clock[0])
    monkeypatch.setattr(telegram, 'utcnow', lambda: clock[0])
    monkeypatch.delenv('DASHBOARD_HOST', raising=False)
    calls, notices = [], []

    def reject(*args):
        calls.append(args)
        raise OSError('Pi 접수 미확인')

    def ado(request):
        if request.url.path.endswith('/timeline'):
            return httpx.Response(200, json={'records': []})
        return httpx.Response(200, json={'value': [raw_build(1, 84, 'failed', at + timedelta(seconds=5))]})

    monitor = PipelineMonitor(Database(tmp_path / 'app.db'),
                              client_factory=lambda: AdoClient(CONFIG, transport=httpx.MockTransport(ado)),
                              notifier=lambda *args: notices.append(args), telegram_notifier=reject)
    watch = make_watch(monitor, results=('failed',))
    monitor.store.telegram.save(enabled=True, port='COM4', results=['failed'], watch_ids=[watch])
    clock[0] += timedelta(seconds=10)
    await monitor.poll()
    await monitor.poll()
    assert len(calls) == len(notices) == 1
    assert monitor.store.telegram.latest()['state'] == 'error'
    assert '접수 미확인' in monitor.store.telegram.latest()['error']


def test_subprocess_is_bounded_and_does_not_share_credentials(tmp_path, monkeypatch):
    path = tmp_path / 'Windows PicoLink 0.6.1.exe'
    path.touch()
    monkeypatch.setenv('DASHBOARD_TELEGRAM_PICO_LINK_EXE', str(path))
    monkeypatch.setenv('ADO_PAT', 'local-secret')
    monkeypatch.delenv('DASHBOARD_HOST', raising=False)
    # Do not change os.name on the real pathlib module.
    os_module = telegram.os
    monkeypatch.setattr(telegram, 'os', SimpleNamespace(name='nt', environ=os_module.environ, getenv=os_module.getenv))
    calls = []

    def fake(args, **kw):
        calls.append((args, kw))
        return SimpleNamespace(returncode=0, stdout=b'QUEUED\n', stderr=b'secret log')

    monkeypatch.setattr(telegram.subprocess, 'run', fake)
    data = {'id': 'pipeline-id', 'name': '테스트', 'start_kst': '2026-12-17 17:30:01', 'status': 'failed'}
    telegram.send_telegram_pipeline(Database(tmp_path / 'app.db'), 'COM4', data)
    args, kw = calls[0]
    assert args == [str(path), 'telegram-pipeline', '--port', 'COM4']
    assert json.loads(kw['input']) == data
    assert not kw['shell'] and kw['timeout'] == 12 and 'ADO_PAT' not in kw['env']
    monkeypatch.setenv('DASHBOARD_HOST', '0.0.0.0')
    with pytest.raises(OSError, match='Windows 로컬'):
        telegram.send_telegram_pipeline(Database(tmp_path / 'app.db'), 'COM4', data)
    assert len(calls) == 1


async def test_work_settings_preview_save_and_explicit_test(user, tmp_path, monkeypatch):
    monkeypatch.delenv('DASHBOARD_HOST', raising=False)
    db = Database(tmp_path / 'app.db')
    outputs = []
    monitor = PipelineMonitor(db, telegram_notifier=lambda _, port, payload: outputs.append((port, payload)))
    watch_id = make_watch(monitor)
    monitor.store.set_paused(True)

    @ui.page('/pipeline-telegram')
    def page():
        work.render(db, monitor, local_telegram=True)

    await user.open('/pipeline-telegram')
    user.find(marker='telegram-settings').click()
    await user.should_see('텔레그램 알림 설정')
    next(iter(user.find(marker='telegram-watches').elements)).set_value([watch_id])
    next(iter(user.find(marker='telegram-auto').elements)).set_value(True)
    next(iter(user.find(marker='telegram-com').elements)).set_value('COM7')
    user.find(marker='telegram-save').click()
    await user.should_see('텔레그램 알림 설정을 저장했습니다.')
    cfg = monitor.store.telegram.settings()
    assert cfg.enabled and cfg.port == 'COM7' and cfg.watch_ids == (watch_id,)
    assert cfg.results == ('failed',) and not outputs
    user.find(marker='telegram-settings').click()
    user.find(marker='telegram-test').click()
    await user.should_see('파이프라인 정보는 보내지 않습니다.')
    assert not outputs
    user.find(marker='telegram-test-confirm').click()
    await user.should_see('Pi 접수')
    assert len(outputs) == 1 and outputs[0][0] == 'COM7' and outputs[0][1]['test'] is True
