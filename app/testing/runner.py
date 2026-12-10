"""Launch, observe and cancel a local UI scenario without blocking the UI."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4

from app.testing.scenario import BrowserConfig, effective_browser, parse_scenario, validate_base_url

from app.runtime import data_root, workspace_root, worker_python


class UITestRun:
    def __init__(self, output_root=None):
        self.output_root = Path(output_root or data_root() / 'ui_tests')
        self.output = None
        self.process = None

    @property
    def running(self):
        return self.process is not None and self.process.poll() is None

    def start(self, markdown, base_url, headed=None, browser_config: BrowserConfig | None = None):
        if self.running:
            raise ValueError('이미 실행 중입니다.')
        scenario = parse_scenario(markdown)
        browser_config = effective_browser(scenario.browser, browser_config)
        validate_base_url(base_url)
        applied = browser_config.model_dump()
        applied['base_url'] = base_url
        if browser_config.browser == 'chromium' and not browser_config.executable_path:
            path = os.environ.get('KJA_PORTABLE_CHROMIUM')
            if path:
                applied['executable_path'] = path
        if headed is not None:
            applied['headless'] = not headed
        browser_config = BrowserConfig.model_validate(applied)
        run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid4().hex[:8]
        self.output = (self.output_root / run_id).resolve()
        self.output.mkdir(parents=True)
        source = self.output / 'scenario.md'
        source.write_text(markdown, encoding='utf-8')
        config_path = self.output / 'browser.json'
        config_path.write_text(browser_config.model_dump_json(indent=2), encoding='utf-8')
        command = [worker_python(), '-m', 'app.testing.worker', '--scenario', str(source),
                   '--output', str(self.output), '--base-url', base_url,
                   '--browser-config', str(config_path)]
        if headed is not None:
            command.append('--headed' if headed else '--headless')
        with (self.output / 'worker.log').open('w', encoding='utf-8') as log:
            self.process = subprocess.Popen(command, cwd=workspace_root(), stdout=log, stderr=log,
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return run_id

    def stop(self):
        if self.running:
            (self.output / 'stop').touch()

    def snapshot(self):
        if self.output is None:
            return None
        path = self.output / 'result.json'
        if path.exists():
            report = json.loads(path.read_text(encoding='utf-8'))
        else:
            report = {'status': 'starting', 'steps': [], 'error': ''}
        if not self.running and report['status'] in {'running', 'starting'}:
            report['status'] = 'failed'
            report['error'] = '실행 프로세스가 종료되었습니다. worker.log를 확인하세요.'
        return report

