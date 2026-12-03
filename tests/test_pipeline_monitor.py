from datetime import datetime, timedelta
import os
import ssl
from types import SimpleNamespace

import httpx
import pytest
from nicegui import ui

from app.common import ado_client, pipelines
from app.common.ado_client import AdoClient, AdoConfig
from app.common.database import Database
from app.common.pipelines import PipelineMonitor
from app.pages import pipeline_monitor, work

CONFIG = AdoConfig('https://ado.example.test/collection', 'Demo Project', 'secret', '7.0')
TIMELINE = [
    {'id': 'stage', 'type': 'Stage', 'name': 'Dev', 'state': 'completed', 'result': 'failed'},
    {'id': 'job', 'parentId': 'stage', 'type': 'Job', 'name': 'Deploy', 'result': 'failed'},
    {'id': 'task', 'parentId': 'job', 'type': 'Task', 'name': 'Deploy_ansible', 'result': 'failed',
     'issues': [{'type': 'error', 'message': 'Exit code 2'}], 'log': {'id': 5}},
]


def test_settings_update_preserves_runs_and_blocks_duplicate_watches(tmp_path):
    db = Database(str(tmp_path / 'app.db'))
    old_id = db.save_work('기존 데이터')
    store = PipelineMonitor(db).store
    args = dict(definition_id=84, name='CDD', branch='develop', url='https://app.example.test',
                enabled=True, results=['failed'])
    watch_id = store.save(**args)
    watch = store.watches()[0]
    assert watch['branch'] == 'refs/heads/develop'
    for bad_url in ('javascript:alert(1)', 'https://foo.example\\@bar.example', 'https://user:pw@host'):
        with pytest.raises(ValueError):
            store.save(**(args | {'url': bad_url}), watch_id=watch_id)
    with pytest.raises(ValueError, match='이미 등록'):
        store.save(**args)
    store.update(watch, '2026-12-02T12:00:00+00:00', [{'id': 4}], 'project', [])
    store.save(**(args | {'name': 'CDD 수정'}), watch_id=watch_id)
    assert store.watches()[0]['history'] == [{'id': 4}]
    store.save(**(args | {'branch': 'master'}), watch_id=watch_id)
    assert store.watches()[0]['history'] == []
    store.delete(watch_id)
    assert store.watches() == []
    assert db.list('work_items')[0]['id'] == old_id


async def test_scan_tracks_paginated_completions_without_old_or_duplicate_alerts(tmp_path, monkeypatch):
    at = pipelines.now()
    clock = [at]
    monkeypatch.setattr(pipelines, 'now', lambda: clock[0])

    def build(build_id, result, offset):
        finish = at + timedelta(seconds=offset)
        return {
            'id': build_id, 'buildNumber': f'20261202.{build_id}', 'sourceBranch': 'refs/heads/develop',
            'status': 'completed', 'result': result, 'finishTime': finish.isoformat(),
            'startTime': (finish - timedelta(seconds=4)).isoformat(),
            'queueTime': (finish - timedelta(seconds=7)).isoformat(),
        }

    old = build(1, 'failed', -1)
    first = build(2, 'failed', 1)
    second = build(3, 'succeeded', 2)
    other_branch = build(4, 'failed', 2) | {'sourceBranch': 'refs/heads/main'}
    request_paths = []

    def handle(request):
        path = request.url.path
        params = request.url.params
        request_paths.append((path, params))
        assert path.startswith('/collection/Demo Project/_apis/')
        assert params['api-version'] == '7.0'
        if path.endswith('/timeline'):
            return httpx.Response(200, json={'records': TIMELINE})
        assert params['definitions'] == '84'
        if 'minTime' not in params:
            return httpx.Response(200, json={'value': [second, other_branch, old]})
        if 'continuationToken' in params:
            assert params['continuationToken'] == 'next'
            return httpx.Response(200, json={'value': [second, other_branch]})
        return httpx.Response(200, json={'value': [first]}, headers={'x-ms-continuationtoken': 'next'})

    transport = httpx.MockTransport(handle)
    client_factory = lambda: AdoClient(CONFIG, transport=transport)
    notices = []
    notifier = lambda *notice: notices.append(notice)
    db = Database(str(tmp_path / 'app.db'))
    monitor = PipelineMonitor(db, client_factory=client_factory, notifier=notifier)
    for branch in ('develop', 'dev*'):
        monitor.store.save(definition_id=84, name='CDD', branch=branch, url='', enabled=True,
                           results=['failed', 'succeeded'])

    clock[0] = at + timedelta(seconds=15)
    await monitor.poll()
    assert [title for title, _ in notices] == ['파이프라인 실패', '파이프라인 성공']
    assert 'Dev › Deploy_ansible' in notices[0][1]
    assert [run['id'] for run in monitor.store.watches()[0]['history']] == [3, 2, 1]
    assert monitor.store.latest_alert()['state'] == 'sent'
    assert any(query.get('branchName') == 'refs/heads/develop' for _, query in request_paths)

    restarted = PipelineMonitor(db, client_factory=client_factory, notifier=notifier)
    clock[0] += timedelta(seconds=15)
    await restarted.poll()
    assert len(notices) == 2
    requests_before_pause = len(request_paths)
    restarted.store.set_paused(True)
    await restarted.poll()
    assert len(request_paths) == requests_before_pause


async def test_failure_log_requests_last_120_lines():
    def handle(request):
        if request.url.path.endswith('/logs'):
            return httpx.Response(200, json={'value': [{'id': 5, 'lineCount': 500}]})
        assert request.url.path.endswith('/build/builds/2/logs/5')
        assert request.url.params['startLine'] == '380'
        assert request.url.params['endLine'] == '499'
        assert request.headers['accept'] == 'text/plain'
        return httpx.Response(200, text='failure log')

    async with AdoClient(CONFIG, transport=httpx.MockTransport(handle)) as client:
        assert await client.build_log(2, 5) == 'failure log'


@pytest.mark.parametrize('bundle', [None, 'company-ca.pem'])
def test_windows_ado_prefers_system_ca_unless_bundle_is_configured(monkeypatch, bundle):
    monkeypatch.setattr(ado_client, 'sys', SimpleNamespace(platform='win32'))
    monkeypatch.delenv('SSL_CERT_FILE', raising=False)
    monkeypatch.delenv('SSL_CERT_DIR', raising=False)
    if bundle:
        monkeypatch.setenv('SSL_CERT_FILE', bundle)
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kwargs: kwargs)

    verification = AdoClient(CONFIG)._client['verify']
    if bundle:
        assert verification is True
    else:
        assert isinstance(verification, ssl.SSLContext)
        assert verification.verify_mode == ssl.CERT_REQUIRED
        assert verification.check_hostname


@pytest.mark.parametrize(('setting', 'expected'), [(None, False), ('0', False), ('1', True)])
def test_work_pipeline_tls_policy_does_not_change_shared_client(monkeypatch, tmp_path, setting, expected):
    monkeypatch.setattr(ado_client, 'sys', SimpleNamespace(platform='linux'))
    monkeypatch.setattr(ado_client.AdoConfig, 'from_env', classmethod(lambda cls: CONFIG))
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kwargs: kwargs)
    if setting is None:
        monkeypatch.delenv('ADO_PIPELINE_VERIFY_TLS', raising=False)
    else:
        monkeypatch.setenv('ADO_PIPELINE_VERIFY_TLS', setting)

    monitor = PipelineMonitor(Database(tmp_path / 'dashboard.db'))
    assert monitor.client_factory()._client['verify'] is expected
    assert AdoClient(CONFIG)._client['verify'] is True


@pytest.mark.parametrize(('failure', 'message'), [
    ('certificate', 'HTTPS 인증서'), (403, r'Build \(Read\)'), (404, 'ADO_PROJECT'),
])
async def test_build_connection_errors_identify_the_failing_layer(failure, message):
    def handle(request):
        if failure == 'certificate':
            try:
                try:
                    raise ssl.SSLCertVerificationError('private certificate details')
                except ssl.SSLCertVerificationError:
                    raise OSError('private TLS wrapper error') from None
            except OSError as error:
                raise httpx.ConnectError('private connection details', request=request) from error
        return httpx.Response(failure, text='private server response')

    async with AdoClient(CONFIG, transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(RuntimeError, match=message) as error:
            await client.list_pipeline_builds(982)
        assert 'private' not in str(error.value)


def test_hotkeys_popup_uses_direct_arguments(tmp_path, monkeypatch):
    calls = []
    folder = tmp_path / 'Hotkeys portable'
    folder.mkdir()
    path = folder / 'hotkeys.exe'
    path.touch()
    monkeypatch.setenv('DASHBOARD_HOTKEYS_EXE', str(path))
    monkeypatch.setattr(pipelines, 'os', type('WindowsOS', (), {'name': 'nt', 'getenv': os.getenv, 'path': os.path}))
    monkeypatch.setattr(pipelines.shutil, 'which', lambda _: None)
    monkeypatch.setattr(pipelines.subprocess, 'Popen', lambda args, **kwargs: calls.append((args, kwargs)))
    pipelines.send_popup('실패', '실행 #3\nDev')
    args, kwargs = calls[0]
    assert args == [str(path), 'notify', '--title', '실패', '--message', '실행 #3\nDev']
    assert not kwargs.get('shell')

    path.unlink()
    with pytest.raises(OSError) as error:
        pipelines.send_popup('실패', '실행 #3\nDev')
    assert str(path) in str(error.value)

    monkeypatch.delenv('DASHBOARD_HOTKEYS_EXE')
    with pytest.raises(OSError, match='로드되지 않았고 PATH'):
        pipelines.send_popup('실패', '실행 #3\nDev')


@pytest.mark.parametrize(('started', 'queued', 'number_label'), [
    ('2026-12-03T04:07:21+00:00', '2026-12-03T04:06:42+00:00', '#20261203.4 · {time}'),
    ('', '2026-12-03T04:06:42+00:00', '#20261203.4 · 대기 등록 {time}'),
    ('', '', '#20261203.4'),
])
def test_recent_run_grid_shows_timestamp_to_the_second(started, queued, number_label):
    watch = {
        'id': 1, 'name': 'CDD', 'definition_id': 84, 'branch': '', 'results': [], 'enabled': True,
        'history': [{'number': '20261203.4', 'started': started, 'queued': queued}],
    }
    stamp = started or queued
    display = datetime.fromisoformat(stamp).astimezone().strftime('%m-%d %H:%M:%S') if stamp else ''
    assert pipeline_monitor._grid_row(watch)['run'] == number_label.format(time=display)
    watch['history'] = []
    assert pipeline_monitor._grid_row(watch)['run'] == '—'


async def test_work_page_keeps_wiql_and_saves_watch(user, tmp_path):
    db = Database(str(tmp_path / 'app.db'))
    monitor = PipelineMonitor(db)
    monitor.store.set_paused(True)

    @ui.page('/pipeline-test')
    def page():
        work.render(db, monitor)

    await user.open('/pipeline-test')
    await user.should_see('ADO · WIQL 조회')
    await user.should_see('파이프라인 모니터')
    await user.should_not_see('작업 추가')
    user.find(marker='pipeline-add').click()
    await user.should_see('파이프라인 추가')
    for field, value in [('표시 이름', 'CDD 테스트'), ('Definition ID', '84'),
                         ('웹페이지 URL (선택)', 'https://app.example.test')]:
        next(iter(user.find(kind=ui.input, content=field).elements)).set_value(value)
    user.find(marker='pipeline-save').click()
    await user.should_see('웹페이지 열기 ↗')
    assert monitor.store.watches()[0]['name'] == 'CDD 테스트'
    assert monitor.store.watches()[0]['results'] == ['failed']
    user.find(marker='pipeline-delete').click()
    await user.should_see('‘CDD 테스트’ 감시를 삭제할까요?')
    user.find(marker='pipeline-confirm-delete').click()
    await user.should_not_see('웹페이지 열기 ↗')
    assert monitor.store.watches() == []
