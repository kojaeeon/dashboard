from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
from threading import Barrier

import pytest

from app.common.database import Database
from app.script_signals import ScriptSignals


@pytest.fixture
def signals(tmp_path):
    return ScriptSignals(Database(str(tmp_path / 'dashboard.db')))


def test_enqueue_is_idempotent_and_metadata_only(signals):
    first = signals.enqueue('pico-link', 'notify', 'tg-123')
    assert signals.enqueue('pico-link', 'other-kind', 'tg-123') == first
    second = signals.enqueue('local', 'report.ready', 'tg-123')
    assert second > first
    new, original = signals.items()
    assert new['id'] == second and original['id'] == first
    assert set(original) == {'id', 'source', 'kind', 'received', 'state', 'script', 'exit_code', 'started_at', 'finished_at'}
    assert original['received'].endswith('Z')
    assert original['kind'] == 'notify'
    assert original['state'] == 'pending' and original['script'] is original['exit_code'] is None
    assert signals.items(limit=1) == [new]


@pytest.mark.parametrize('invalid', ['', ' ', '/tmp/test.py', r'C:\test.py', '--anything', 'a b', 'a\n',
                                     '<script>', '문장', 'x' * 65, None])
def test_opaque_identifiers_are_bounded_and_have_no_payload(signals, invalid):
    for values in ((invalid, 'notify', 'ref'), ('local', invalid, 'ref'), ('local', 'notify', invalid)):
        with pytest.raises(ValueError):
            signals.enqueue(*values)
    assert signals.items() == []


def test_local_selected_script_and_lifecycle(signals):
    succeeded = signals.enqueue('local', 'notice', 'one')
    with pytest.raises(ValueError, match='running'):
        signals.finish(succeeded, True, 0)
    with pytest.raises(ValueError, match='standalone'):
        signals.claim(succeeded, '../경로.py')
    signals.claim(succeeded, '보고서 생성.py')
    with pytest.raises(ValueError, match='pending'):
        signals.dismiss(succeeded)
    signals.finish(succeeded, True, 0)
    assert signals.items()[0]['script'] == '보고서 생성.py'
    assert signals.items()[0]['exit_code'] == 0 and signals.items()[0]['state'] == 'succeeded'
    with pytest.raises(ValueError, match='running'):
        signals.finish(succeeded, False, -1)
    failure = signals.enqueue('local', 'notice', 'two')
    signals.claim(failure, 'test.ps1')
    signals.finish(failure, False, None)
    assert signals.items()[0]['state'] == 'failed'
    dismissed = signals.enqueue('local', 'notice', 'three')
    signals.dismiss(dismissed)
    assert signals.items()[0]['state'] == 'dismissed'
    with pytest.raises(ValueError, match='pending'):
        signals.claim(dismissed, 'test.cmd')


def test_two_sqlite_connections_can_only_claim_once(signals):
    barrier = Barrier(2)
    signal = signals.enqueue('local', 'notice', 'race')

    def claim(label):
        separate = ScriptSignals(Database(str(signals.db.path)))
        barrier.wait(timeout=5)
        try:
            separate.claim(signal, label)
        except ValueError:
            return False
        return True

    with ThreadPoolExecutor(2) as workers:
        futures = [workers.submit(claim, f'job-{i}.py') for i in range(2)]
        assert sorted(future.result(timeout=5) for future in futures) == [False, True]
    assert signals.items()[0]['state'] == 'running'


def test_cli_queue_only_from_dashboard_db_env_and_explicit_path(tmp_path):
    cwd = Path(__file__).resolve().parents[1]
    env_db = tmp_path / 'from-env.db'
    explicit = tmp_path / 'explicit.db'
    env = dict(os.environ, DASHBOARD_DB_PATH=str(env_db))
    # If arguments were accidentally interpreted by a runner, this script
    # could create a file. The CLI accepts no --script or --args options.
    opts = [sys.executable, '-m', 'app.script_signals']
    params = ['--source', 'test', '--kind', 'notify', '--reference', '1']
    env_call = subprocess.run(opts + ['add'] + params, cwd=cwd, env=env, capture_output=True, text=True, check=True)
    explicit_call = subprocess.run(
        opts + ['add', '--db', str(explicit)] + params, cwd=cwd, env=env,
        capture_output=True, text=True, check=True,
    )
    assert env_call.stdout.strip() == explicit_call.stdout.strip() == '1'
    for db in (env_db, explicit):
        row, = ScriptSignals(Database(str(db))).items()
        assert row['state'] == 'pending' and row['script'] is None
    invalid = subprocess.run(opts + ['add'] + params + ['--script', 'test.py'], cwd=cwd, env=env,
                             capture_output=True, text=True)
    assert invalid.returncode == 2
    assert len(ScriptSignals(Database(str(env_db))).items()) == 1


def test_existing_database_preserves_history_and_bindings(tmp_path):
    db = Database(tmp_path / 'old.db')
    with db.connect() as con:
        con.execute('CREATE TABLE dashboard_script_signals (id INTEGER PRIMARY KEY, '
                    'source TEXT, kind TEXT, reference TEXT, received TEXT, state TEXT, '
                    'script TEXT, exit_code INTEGER, UNIQUE(source, reference))')
        con.execute("INSERT INTO dashboard_script_signals VALUES "
                    "(1, 'picolink', 'queue-042731', 'old', '2026-12-01T00:00:00Z', 'succeeded', 'a.py', 0)")
    db.set_setting('script.binding.queue-042731', 'local:a.py')
    db.set_setting('another.setting', 'keep')
    signals = ScriptSignals(db)
    assert signals.items()[0]['script'] == 'a.py'
    assert signals.items()[0]['started_at'] is signals.items()[0]['finished_at'] is None
    assert signals.bindings() == {'queue-042731': 'local:a.py'}
    signals.remove_binding('042731')
    assert signals.binding('queue-042731') == ''
    assert db.setting('another.setting') == 'keep'
    assert ScriptSignals(db).items()[0]['state'] == 'succeeded'
