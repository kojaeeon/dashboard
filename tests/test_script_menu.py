import json
import os
from pathlib import Path

import pytest
from nicegui import ui

from app import script_runner as runner
from app.common.database import Database
from app.pages import scripts as page
from app.pyscript_runner import ScriptResult
from app.script_receipts import ReceiptImporter
from app.script_signals import ScriptSignals


def workspace(tmp_path, monkeypatch):
    root = tmp_path / 'app' / 'script'
    root.mkdir(parents=True)
    monkeypatch.setenv('KJA_PORTABLE_WORKSPACE', str(tmp_path))
    return root


def test_list_fetches_local_types_and_rejects_path_inputs(tmp_path, monkeypatch):
    root = workspace(tmp_path, monkeypatch)
    for filename, body in [('hello.py', '# 작업 제목\ndef run(): return 3\n'), ('작업.cmd', '@echo off\n'),
                           ('build.bat', '@echo off\n'), ('report.ps1', "Write-Host 'OK'\n"),
                           ('weird&.bat', '@echo off\n'), ('CON.txt.bat', '@echo off\n'),
                           ('secret.exe', ''), ('__init__.py', '')]:
        if os.name != 'nt' or filename != 'CON.txt.bat':
            (root / filename).write_text(body, encoding='utf-8')
    if os.name != 'nt':
        (root / 'alias.py').symlink_to(root / 'hello.py')
    mine = {r['name']: r for r in runner.list_scripts() if r['folder'] == 'app/script'}
    assert set(mine) == {'hello.py', '작업.cmd', 'build.bat', 'report.ps1'}
    assert mine['hello.py']['title'] == '작업 제목'
    for key in ('local:../build.bat', 'other:hello.py', 'local:CON.txt.bat', 'local:weird&.bat', 'local:alias.py'):
        with pytest.raises(ValueError):
            runner.resolve(key)


def test_launch_command_shapes_leave_policy_unchanged(tmp_path, monkeypatch):
    root = workspace(tmp_path, monkeypatch)
    for name in ('정상 작업.bat', 'report.ps1'):
        (root / name).touch()
    path = runner.resolve('local:정상 작업.bat')
    argv, cwd = runner.build_command('local:정상 작업.bat', path, windows=True)
    assert '/v:off /s /c "".\\정상 작업.bat""' in argv
    assert str(root) not in argv
    assert cwd == str(root)
    path = runner.resolve('local:report.ps1')
    argv, cwd = runner.build_command('local:report.ps1', path, windows=True)
    assert argv[-2:] == ['-File', str(path)]
    assert not any('ExecutionPolicy' in part or 'bypass' in part.lower() for part in argv)
    with pytest.raises(ValueError, match='Windows'):
        runner.build_command('local:report.ps1', path, windows=False)


def test_python_really_runs_in_child_process(tmp_path, monkeypatch):
    root = workspace(tmp_path, monkeypatch)
    (root / 'demo.py').write_text("def run():\n print('한글 출력')\n return 7\n", encoding='utf-8')
    result = runner.run_script('local:demo.py')
    assert result.exit_code == 0
    assert result.output.splitlines() == ['한글 출력', '반환값: 7']


def test_receipt_import_only_admits_exact_signal_and_deduplicates(tmp_path):
    db = Database(tmp_path / 'ui.db')
    store = ScriptSignals(db)
    inbox = tmp_path / 'spool'
    inbox.mkdir()
    valid = inbox / 'sig-4-123.json'
    valid.write_text(json.dumps({'id': 'sig-4-123', 'kind': 'ods.prepare'}))
    (inbox / 'sig-4-124.json').write_text('{"id":"sig-4-124","kind":"ods.prepare","script":"evil.ps1"}')
    (inbox / 'sig-4-125.json').write_text('{"id":"sig-4-125","kind":"a","kind":"b"}')
    (inbox / 'sig-4-126.json').write_text('{"id":"sig-4-126","kind":"../payload"}')
    if os.name != 'nt':
        (inbox / 'sig-4-127.json').symlink_to(valid)
    first = ReceiptImporter(store, inbox)
    first.poll()
    first.poll()
    ReceiptImporter(store, inbox).poll()
    assert valid.exists() and len(store.items()) == 1
    assert store.items()[0]['kind'] == 'ods.prepare'
    assert store.items()[0]['state'] == 'pending'
    assert store.items()[0]['script'] is None


async def test_signal_ui_runs_only_after_local_choice_and_confirmation(user, tmp_path, monkeypatch):
    root = workspace(tmp_path, monkeypatch)
    (root / 'demo.py').write_text('def run(): return 9\n')
    db = Database(tmp_path / 'dash.db')
    store = ScriptSignals(db)
    signal_id = store.enqueue('picolink', 'ods.prepare', 'sig-1-1')
    calls = []
    monkeypatch.setattr(page, 'run_script', lambda key: calls.append(key) or ScriptResult(0, 'OK'))

    @ui.page('/script-probe')
    def probe():
        page.render(db, local=True)

    await user.open('/script-probe')
    await user.should_see('신호 대기함')
    assert not calls and store.items()[0]['state'] == 'pending'
    table = next(iter(user.find(marker='script-signals').elements))
    assert table.rows[0]['kind'] == 'ods.prepare'
    assert next(c for c in table.columns if c['field'] == 'auto_run_label')['label'] == '자동실행 여부'
    assert table.rows[0]['auto_run_label'] == '아니요'
    event = next(handler for handler in table._event_listeners.values()
                 if handler.type.replace('-', '').lower() == 'reviewscriptsignal')
    from nicegui.events import GenericEventArguments, handle_event
    handle_event(event.handler, GenericEventArguments(sender=table, client=table.client, args=signal_id))
    await user.should_see('실행 요청 · ods.prepare')
    next(iter(user.find(marker='script-signal-script').elements)).set_value('local:demo.py')
    assert not calls
    user.find(marker='script-signal-confirm').click()
    await user.should_see('demo.py · 완료')
    assert calls == ['local:demo.py'] and store.items()[0]['state'] == 'succeeded'
    assert table.rows[0]['auto_run_label'] == '아니요'
