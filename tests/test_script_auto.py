import pytest

from app.common.database import Database
from app.pyscript_runner import ScriptResult
from app.script_auto import run_pending_auto
from app.script_signals import ScriptSignals


@pytest.fixture
def store(tmp_path, monkeypatch):
    root = tmp_path / 'app' / 'script'
    root.mkdir(parents=True)
    for name in ('a.py', 'b.py'):
        (root / name).write_text('def run(): pass\n')
    monkeypatch.setenv('KJA_PORTABLE_WORKSPACE', str(tmp_path))
    return ScriptSignals(Database(tmp_path / 'dash.db'))


def test_auto_run_setting_defaults_off_and_round_trips(store):
    assert store.auto_run('queue-042731') is False
    store.set_binding('042731', 'local:a.py')
    store.set_auto_run('042731', True)
    assert store.auto_run('queue-042731') is True
    assert store.auto_runs() == {'queue-042731': True}
    store.set_auto_run('queue-042731', False)
    assert store.auto_run('042731') is False
    with pytest.raises(ValueError):
        store.set_auto_run('042731', 'yes')
    store.set_auto_run('042731', True)
    store.remove_binding('042731')
    assert store.binding('042731') == '' and store.auto_run('042731') is False


def test_only_auto_bound_pending_signals_run(store):
    store.set_binding('auto.job', 'local:a.py')
    store.set_auto_run('auto.job', True)
    store.set_binding('manual.job', 'local:b.py')
    store.enqueue('picolink', 'manual.job', 'sig-1-1')
    store.enqueue('picolink', 'auto.job', 'sig-1-2')
    store.enqueue('picolink', 'unbound.job', 'sig-1-3')
    calls = []

    def runner(key):
        calls.append(key)
        return ScriptResult(0, 'OK')

    assert run_pending_auto(store, runner) == 1
    assert calls == ['local:a.py']
    states = {item['kind']: item['state'] for item in store.items()}
    assert states == {'manual.job': 'pending', 'auto.job': 'succeeded', 'unbound.job': 'pending'}
    done = next(item for item in store.items() if item['kind'] == 'auto.job')
    assert done['script'] == 'a.py' and done['exit_code'] == 0
    assert done['started_at'] and done['finished_at']
    # A second pass does not re-run the finished signal.
    assert run_pending_auto(store, runner) == 0
    assert calls == ['local:a.py']


def test_auto_run_records_failure_and_missing_file_stays_pending(store):
    store.set_binding('fail.job', 'local:a.py')
    store.set_auto_run('fail.job', True)
    store.set_binding('gone.job', 'local:missing.py')
    store.set_auto_run('gone.job', True)
    store.enqueue('picolink', 'fail.job', 'sig-2-1')
    store.enqueue('picolink', 'gone.job', 'sig-2-2')

    assert run_pending_auto(store, lambda key: ScriptResult(3, 'bad')) == 1
    states = {item['kind']: (item['state'], item['exit_code']) for item in store.items()}
    assert states['fail.job'] == ('failed', 3)
    assert states['gone.job'] == ('pending', None)


def test_auto_run_runner_exception_marks_failed(store):
    store.set_binding('boom.job', 'local:a.py')
    store.set_auto_run('boom.job', True)
    store.enqueue('picolink', 'boom.job', 'sig-3-1')

    def runner(key):
        raise ValueError('already running')

    assert run_pending_auto(store, runner) == 1
    item = store.items()[0]
    assert item['state'] == 'failed' and item['exit_code'] is None
