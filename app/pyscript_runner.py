"""Discover and invoke Python scripts installed with the dashboard."""
import asyncio
from dataclasses import dataclass
from inspect import isawaitable
from pathlib import Path
import re
import runpy
import os
import subprocess
import sys
import tempfile
from threading import Lock
import tokenize


from app.runtime import workspace_root, worker_python

BUILTIN_SCRIPTS = Path(__file__).resolve().parent / 'pyscript'
portable_scripts = workspace_root() / 'app' / 'pyscript'
SCRIPT_DIR = portable_scripts if os.environ.get('KJA_PORTABLE_WORKSPACE') and portable_scripts.is_dir() else BUILTIN_SCRIPTS
OUTPUT_LIMIT = 64 * 1024
_ENCODING_COOKIE = re.compile(r'^#.*?coding[:=]\s*[-\w.]+')
_active: set[str] = set()
_lock = Lock()


@dataclass(frozen=True)
class ScriptResult:
    exit_code: int
    output: str


def _script_path(name: str) -> Path:
    if Path(name).name != name or not name.endswith('.py') or name == '__init__.py':
        raise ValueError('목록에 있는 Python 파일을 선택하세요.')
    path = SCRIPT_DIR / name
    if path.is_symlink() or not path.is_file():
        raise ValueError('스크립트 파일이 없습니다. 목록을 새로고침하세요.')
    return path


def _title(path: Path) -> str:
    try:
        with tokenize.open(path) as source:
            for line in source:
                line = line.strip()
                if not line or line.startswith('#!') or _ENCODING_COOKIE.match(line):
                    continue
                if not line.startswith('#'):
                    break
                title = line[1:].strip()
                if title:
                    return title
    except (OSError, SyntaxError, UnicodeError):
        pass
    return path.stem


def list_scripts() -> list[dict[str, str]]:
    paths = sorted(SCRIPT_DIR.glob('*.py'), key=lambda path: (path.name.casefold(), path.name))
    rows = []
    for path in paths:
        try:
            path = _script_path(path.name)
        except ValueError:
            continue
        rows.append({'name': path.name, 'title': _title(path)})
    return rows


def run_script(name: str) -> ScriptResult:
    _script_path(name)
    with _lock:
        if name in _active:
            raise ValueError('이 스크립트가 이미 실행 중입니다.')
        _active.add(name)
    try:
        with tempfile.TemporaryFile() as output:
            process = subprocess.run(
                [worker_python(), '-X', 'utf8', '-u', '-m', 'app.pyscript_runner', name],
                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                check=False,
            )
            size = output.seek(0, 2)
            start = max(0, size - OUTPUT_LIMIT)
            output.seek(start)
            # The first byte of the tail may belong to a partial UTF-8 character.
            captured = output.read(OUTPUT_LIMIT).decode('utf-8', errors='replace')
            if start:
                captured = '앞부분을 생략했습니다. 마지막 64KiB 출력입니다.\n\n' + captured
            return ScriptResult(process.returncode, captured)
    finally:
        with _lock:
            _active.remove(name)


async def _await_result(result):
    return await result


def _invoke(name: str) -> None:
    path = _script_path(name)
    sys.path.insert(0, str(path.parent))
    namespace = runpy.run_path(str(path), run_name='__pyscript__')
    entry = namespace.get('run')
    if not callable(entry):
        raise ValueError(f'{name}: 인자 없이 호출할 수 있는 run() 함수를 정의하세요.')
    result = entry()
    if isawaitable(result):
        result = asyncio.run(_await_result(result))
    if result is not None:
        print(f'반환값: {result}')


if __name__ == '__main__':
    _invoke(sys.argv[1])
