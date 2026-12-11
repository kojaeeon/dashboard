from pathlib import Path
import os
import socket

import pytest

from app.runtime import SOURCE_ROOT, data_root, workspace_root, worker_python
from portable.launch import Config, ensure_port_available


def test_config_defaults(tmp_path):
    conf = Config.read(tmp_path)
    assert conf.workspace_dir == tmp_path
    assert conf.data_dir == tmp_path / 'data'
    assert conf.port == 8000
    assert conf.chromium_exe is None and conf.pico_link_exe is None


def test_config_locations_and_existing_db(tmp_path, monkeypatch):
    base = tmp_path / '포터블'
    base.mkdir()
    workspace = tmp_path / 'existing'
    workspace.mkdir()
    (workspace / '.env').write_text('DASHBOARD_DB_PATH=original.db\nDASHBOARD_HOST=0.0.0.0\n')
    (base / 'config.toml').write_text(
        "workspace_dir = '../existing'\ndata_dir = '../old data'\n"
        "chromium_exe = 'tools/chrome.exe'\npico_link_exe = 'tools/pico-link.exe'\n")
    monkeypatch.chdir(tmp_path)
    for key in ('DASHBOARD_DB_PATH', 'DASHBOARD_HOST', 'KJA_PORTABLE_WORKSPACE', 'KJA_PORTABLE_DATA',
                'KJA_PORTABLE_CHROMIUM', 'KJA_PORTABLE_PICO_LINK'):
        monkeypatch.setenv(key, '')
        monkeypatch.delenv(key)
    config = Config.read(base)
    config.apply()
    assert Path.cwd() == workspace
    assert workspace_root() == workspace
    assert data_root() == tmp_path / 'old data'
    assert os.environ['DASHBOARD_DB_PATH'] == 'original.db'
    assert os.environ['DASHBOARD_HOST'] == '127.0.0.1'
    assert Path(os.environ['KJA_PORTABLE_CHROMIUM']) == base / 'tools' / 'chrome.exe'
    assert Path(os.environ['KJA_PORTABLE_PICO_LINK']) == base / 'tools' / 'pico-link.exe'


@pytest.mark.parametrize('config', ['extra = 1', 'data_dir = 12', "workspace_dir = 'missing'"])
def test_invalid_config_reports_error(tmp_path, config):
    (tmp_path / 'config.toml').write_text(config)
    with pytest.raises(ValueError):
        Config.read(tmp_path)


def test_configured_port(tmp_path):
    (tmp_path / 'config.toml').write_text('port = 8765\n')
    assert Config.read(tmp_path).port == 8765


@pytest.mark.parametrize('value', ['0', '65536', '-1', 'true', '1.5', '"8000"'])
def test_invalid_port_rejected(tmp_path, value):
    (tmp_path / 'config.toml').write_text(f'port = {value}\n')
    with pytest.raises(ValueError, match='port'):
        Config.read(tmp_path)


def test_no_attach_to_an_existing_local_listener():
    with socket.socket() as existing:
        existing.bind(('127.0.0.1', 0))
        existing.listen()
        port = existing.getsockname()[1]
        with pytest.raises(ValueError, match=str(port)):
            ensure_port_available(port)


def test_source_defaults(monkeypatch):
    from app import runtime
    monkeypatch.delenv('KJA_PORTABLE_WORKSPACE', raising=False)
    monkeypatch.delenv('KJA_PORTABLE_DATA', raising=False)
    assert workspace_root() == SOURCE_ROOT
    assert data_root() == SOURCE_ROOT / 'data'
    monkeypatch.setattr(runtime.sys, 'executable', '/usr/bin/python3')
    assert worker_python() == '/usr/bin/python3'
