"""Optional portable locations; the source/browser launch keeps its defaults."""
import os
from pathlib import Path
import sys

DEFAULT_PORTABLE_PORT = 8000
SOURCE_ROOT = Path(__file__).resolve().parents[1]


def workspace_root():
    return Path(os.environ.get('KJA_PORTABLE_WORKSPACE') or SOURCE_ROOT)


def data_root():
    configured = os.environ.get('KJA_PORTABLE_DATA')
    return Path(configured) if configured else SOURCE_ROOT / 'data'


def worker_python():
    # pythonw runs the GUI but Python workers need normal redirected stdio.
    executable = Path(sys.executable)
    if os.name == 'nt' and executable.name.lower() == 'pythonw.exe':
        console = executable.with_name('python.exe')
        if console.is_file():
            return str(console)
    return sys.executable
