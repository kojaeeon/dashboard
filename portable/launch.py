"""Windows entry point; also imported by configuration tests without opening UI."""
import ctypes
from dataclasses import dataclass
import os
from pathlib import Path
import socket
import sys
import tomllib

from app.runtime import DEFAULT_PORTABLE_PORT

WEBVIEW_ID = r'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'


@dataclass(frozen=True)
class Config:
    workspace_dir: Path
    data_dir: Path
    chromium_exe: Path | None
    pico_link_exe: Path | None
    port: int = DEFAULT_PORTABLE_PORT

    @classmethod
    def read(cls, root: Path):
        path = root / 'config.toml'
        if path.exists():
            with path.open('rb') as stream:
                raw = tomllib.load(stream)
        else:
            raw = {}
        fields = {'workspace_dir', 'data_dir', 'chromium_exe', 'pico_link_exe', 'port'}
        if raw.keys() - fields:
            raise ValueError('config.toml에 알 수 없는 설정 이름이 있습니다.')

        def location(key, fallback=None):
            value = raw.get(key, '')
            if not isinstance(value, str):
                raise ValueError(f'config.toml의 {key} 값은 문자열이어야 합니다.')
            return (root / Path(value.strip()).expanduser()).resolve() if value.strip() else fallback

        workspace = location('workspace_dir', root)
        if not workspace.is_dir():
            raise ValueError('workspace_dir 폴더가 없습니다. 기존 대시보드 루트를 확인하세요.')
        port = raw.get('port', DEFAULT_PORTABLE_PORT)
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError('config.toml의 port는 1~65535 사이 정수여야 합니다.')
        return cls(workspace, location('data_dir', workspace / 'data'),
                   location('chromium_exe'), location('pico_link_exe'), port)

    def apply(self):
        # Match the original app's relative-path and dotenv semantics.
        from dotenv import load_dotenv
        os.chdir(self.workspace_dir)
        load_dotenv(self.workspace_dir / '.env')
        os.environ['KJA_PORTABLE_WORKSPACE'] = str(self.workspace_dir)
        os.environ['KJA_PORTABLE_DATA'] = str(self.data_dir)
        os.environ['DASHBOARD_HOST'] = '127.0.0.1'
        os.environ.setdefault('DASHBOARD_DB_PATH', str(self.data_dir / 'dashboard.db'))
        for key, value in [('KJA_PORTABLE_CHROMIUM', self.chromium_exe),
                           ('KJA_PORTABLE_PICO_LINK', self.pico_link_exe)]:
            if value:
                os.environ[key] = str(value)
            else:
                os.environ.pop(key, None)


def ensure_port_available(port):
    # Do not point the native window at an unrelated local service on this port.
    with socket.socket() as listener:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind(('127.0.0.1', port))
        except OSError:
            raise ValueError(f'127.0.0.1:{port} 포트를 열 수 없습니다. '
                             '이미 실행 중인 앱을 닫거나 config.toml의 port를 바꾸세요.') from None


def webview_installed():
    import winreg
    for hive, view in ((winreg.HKEY_CURRENT_USER, 0),
                       (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY)):
        try:
            with winreg.OpenKey(hive, WEBVIEW_ID, 0, winreg.KEY_READ | view) as key:
                version, kind = winreg.QueryValueEx(key, 'pv')
            if kind == winreg.REG_SZ and any(int(part) > 0 for part in version.split('.')):
                return True
        except (OSError, ValueError):
            continue
    return False


def main():
    if sys.platform != 'win32':
        raise SystemExit('Dashboard Portable은 Windows용입니다.')
    root = Path(__file__).resolve().parent.parent
    if not webview_installed():
        ctypes.windll.user32.MessageBoxW(None, 'Microsoft Edge WebView2 Runtime이 필요합니다.\n'
                                         '자동 설치하지 않습니다. 승인된 설치본을 사용하세요.',
                                         'Dashboard Portable', 0x10)
        return 1
    try:
        config = Config.read(root)
        config.apply()
        # pythonw has no console; keep startup errors and diagnostics in the chosen data directory.
        config.data_dir.mkdir(parents=True, exist_ok=True)
        if sys.stdout is None or sys.stderr is None:
            log = (config.data_dir / 'dashboard-portable.log').open('w', encoding='utf-8', buffering=1)
            sys.stdout = sys.stdout or log
            sys.stderr = sys.stderr or log
        if config.workspace_dir != root:
            sys.path.append(str(config.workspace_dir))  # explicitly configured local plugins
        ensure_port_available(config.port)
        from app.main import run
        run(native=True, native_port=config.port)
        return 0
    except Exception as error:
        if sys.stderr is not None:
            import traceback
            traceback.print_exc()
        # Avoid showing dotenv contents or secrets in the error dialog.
        detail = str(error) if type(error) is ValueError else type(error).__name__
        ctypes.windll.user32.MessageBoxW(None, 'Dashboard를 시작하지 못했습니다.\n'
                                         f'{detail}\n설정과 dashboard-portable.log를 확인하세요.',
                                         'Dashboard Portable', 0x10)
        return 1


if __name__ == '__main__':
    from multiprocessing import freeze_support
    freeze_support()
    raise SystemExit(main())
