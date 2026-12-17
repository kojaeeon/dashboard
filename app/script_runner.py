"""Run a script selected from trusted local folders; never from signal input."""
import asyncio
from inspect import isawaitable
from pathlib import Path
import os
import re
import runpy
import stat
import subprocess
import sys
import tempfile
from threading import Lock

from app import pyscript_runner
from app.runtime import worker_python, workspace_root

TYPES = {'.py': 'Python', '.bat': 'Batch', '.cmd': 'CMD', '.ps1': 'PowerShell'}
SAFE_NAME = re.compile(r'[\w. -]+\Z', flags=re.UNICODE)
RESERVED = re.compile(r'(?i)(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])\Z')
_running = set()
_lock = Lock()
TIMEOUT = 300


def _roots():
    return {'local': workspace_root() / 'app' / 'script', 'legacy': pyscript_runner.SCRIPT_DIR}


def _is_reparse(path):
    info = path.lstat()
    return bool(stat.S_ISLNK(info.st_mode) or (
        getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
    ))


def resolve(key):
    if not isinstance(key, str) or len(key) > 200:
        raise ValueError('Script 목록의 파일을 선택하세요.')
    folder, sep, name = key.partition(':')
    base = _roots().get(folder)
    suffix = Path(name).suffix.lower()
    if (not sep or base is None or not name or not SAFE_NAME.fullmatch(name)
            or name in ('.', '..', '__init__.py') or suffix not in TYPES
            or name.startswith('.') or name.startswith(' ') or name.endswith((' ', '.'))
            or RESERVED.fullmatch(name.split('.', 1)[0].rstrip())
            or (folder == 'legacy' and suffix != '.py')):
        raise ValueError('Script 목록의 파일을 선택하세요.')
    path = base / name
    try:
        if _is_reparse(base) or _is_reparse(path) or not path.is_file():
            raise ValueError('스크립트 파일이 없습니다. 목록을 새로고침하세요.')
        if path.resolve().parent != base.resolve():
            raise ValueError('등록된 로컬 폴더 안의 파일만 실행할 수 있습니다.')
    except OSError as error:
        raise ValueError('스크립트 파일이 없습니다. 목록을 새로고침하세요.') from error
    return path.resolve()


def list_scripts():
    rows = []
    for folder, root in _roots().items():
        if not root.is_dir():
            continue
        for item in sorted(root.iterdir(), key=lambda p: (p.name.casefold(), p.name)):
            key = f'{folder}:{item.name}'
            try:
                path = resolve(key)
            except ValueError:
                continue
            suffix = path.suffix.lower()
            title = pyscript_runner._title(path) if suffix == '.py' else path.stem
            rows.append({'id': key, 'title': title, 'name': path.name, 'type': TYPES[suffix],
                         'folder': 'app/script' if folder == 'local' else 'app/pyscript',
                         'enabled': suffix == '.py' or os.name == 'nt'})
    return rows


def build_command(key, path, *, windows=None, windows_root=None):
    if windows is None:
        windows = os.name == 'nt'
    suffix = path.suffix.lower()
    if suffix == '.py':
        return [worker_python(), '-X', 'utf8', '-u', '-m', 'app.script_runner', key], None
    if not windows:
        raise ValueError('BAT·CMD·PowerShell 실행은 Windows 로컬에서만 지원합니다.')
    root = Path(windows_root or os.environ.get('SystemRoot', r'C:\Windows')) / 'System32'
    if suffix == '.ps1':
        return [str(root / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'),
                '-NoLogo', '-NoProfile', '-NonInteractive', '-File', str(path)], str(path.parent)
    if suffix not in ('.bat', '.cmd') or not SAFE_NAME.fullmatch(path.name):
        raise ValueError('로컬 BAT 또는 CMD 파일 이름을 확인하세요.')
    # Only the validated leaf goes in the CMD expression. The actual path
    # never goes through CMD expansion: it is passed as a native cwd.
    cmd = f'"{root / "cmd.exe"}" /d /v:off /s /c "".\\{path.name}""'
    return cmd, str(path.parent)


def run_script(key):
    path = resolve(key)
    command, cwd = build_command(key, path)
    with _lock:
        if path in _running:
            raise ValueError('이 스크립트가 이미 실행 중입니다.')
        _running.add(path)
    try:
        with tempfile.TemporaryFile() as output:
            try:
                process = subprocess.run(
                    command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=output,
                    stderr=subprocess.STDOUT, shell=False,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                    timeout=TIMEOUT, check=False,
                )
            except subprocess.TimeoutExpired:
                return pyscript_runner.ScriptResult(-1, '스크립트 실행 제한 시간(5분)을 초과했습니다.')
            size = output.seek(0, 2)
            output.seek(max(0, size - pyscript_runner.OUTPUT_LIMIT))
            data = output.read(pyscript_runner.OUTPUT_LIMIT)
            try:
                captured = data.decode('utf-8-sig')
            except UnicodeError:
                captured = data.decode('oem' if os.name == 'nt' and path.suffix.lower() != '.py'
                                       else 'utf-8', errors='replace')
            if size > pyscript_runner.OUTPUT_LIMIT:
                captured = '앞부분을 생략했습니다. 마지막 64KiB 출력입니다.\n\n' + captured
            return pyscript_runner.ScriptResult(process.returncode, captured)
    finally:
        with _lock:
            _running.remove(path)


def invoke_python(key):
    path = resolve(key)
    if path.suffix.lower() != '.py':
        raise ValueError('이 실행기는 Python 파일만 지원합니다.')
    sys.path.insert(0, str(path.parent))
    namespace = runpy.run_path(str(path), run_name='__script__')
    invoke = namespace.get('run')
    if not callable(invoke):
        raise ValueError(f'{path.name}: 인자 없는 run() 함수를 정의하세요.')
    result = invoke()
    if isawaitable(result):
        result = asyncio.run(pyscript_runner._await_result(result))
    if result is not None:
        print(f'반환값: {result}')


if __name__ == '__main__':
    invoke_python(sys.argv[1])
