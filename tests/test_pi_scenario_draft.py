import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.ai_chat.scenario_draft import (
    Target, _rpc, build_draft, inspect_page, make_prompt, target_url,
)
from app.testing.scenario import BrowserConfig, parse_scenario

START = 'http://127.0.0.1:8080/documents'
OBSERVED = (Target('e1', 'button', '문서 목차 열기'), Target('e2', 'textbox', '검색'))
ANSWER = {'title': '목차 확인', 'steps': [
    {'action': 'click', 'target': 'e1'}, {'action': 'assert_visible', 'text': '문서 목차 · Index'},
], 'notes': ['열린 뒤의 화면은 실행 때 확인']}


def test_preview_is_existing_markdown_format_with_grounded_locator():
    draft = build_draft(json.dumps(ANSWER), START, OBSERVED)
    parsed = parse_scenario(draft)
    assert parsed.title == '목차 확인' and parsed.browser.base_url == START
    assert (parsed.steps[0].action, parsed.steps[0].role, parsed.steps[0].name) == (
        'click', 'button', '문서 목차 열기')
    assert parsed.steps[1].text == '문서 목차 · Index'
    assert '열린 뒤의 화면' in draft
    prompt = make_prompt('목차 열기', OBSERVED)
    assert START not in prompt and '문서 목차 열기' in prompt


@pytest.mark.parametrize('bad', [
    {'action': 'js', 'script': 'document.body.remove()'},
    {'action': 'goto', 'url': 'https://other.example'},
    {'action': 'click', 'target': 'fake'},
    {'action': 'click', 'target': 'e1', 'selector': 'body'},
    {'action': 'fill', 'target': 'e1', 'value': 'wrong role'},
    {'action': 'press', 'target': 'e2', 'value': 'Enter'},
])
def test_rejects_unobserved_controls_and_unsupported_actions(bad):
    with pytest.raises(ValueError):
        build_draft(json.dumps({**ANSWER, 'steps': [bad, ANSWER['steps'][1]]}), START, OBSERVED)


def test_rejects_no_assertion_unbounded_goals_and_urls_with_credentials():
    with pytest.raises(ValueError, match='통과 기준'):
        build_draft(json.dumps({**ANSWER, 'steps': ANSWER['steps'][:1]}), START, OBSERVED)
    with pytest.raises(ValueError):
        make_prompt('목적' * 2001, OBSERVED)
    with pytest.raises(ValueError):
        target_url('https://user:pass@test.example/')


def test_rpc_only_sends_prompt_and_reads_final_answer(tmp_path):
    stub = tmp_path / 'pi_stub.py'
    stub.write_text("""
import json, os, sys
assert '--no-tools' in sys.argv and '--no-session' in sys.argv
assert '--no-extensions' in sys.argv and '--no-mcp' in sys.argv
assert not os.listdir('.')
request = json.loads(sys.stdin.readline())
assert request == {'id':'draft-1', 'type':'prompt','message':'purpose'}
print(json.dumps({'type':'agent_end'}), flush=True)
print(json.dumps({'id':'draft-1','type':'response','command':'prompt','success':True,'data':{'disposition':'started'}}), flush=True)
print(json.dumps({'type':'agent_settled','aborted':False}), flush=True)
request = json.loads(sys.stdin.readline())
assert request['type'] == 'get_last_assistant_text'
print(json.dumps({'type':'response','id':request['id'],'command':request['type'],'success':True,'data':{'text':'final'}}), flush=True)
""")
    assert _rpc([sys.executable, str(stub)], 'purpose', timeout=5) == 'final'


def test_rpc_timeout_is_bounded(tmp_path):
    tmp = tmp_path / 'pi_wait.py'
    tmp.write_text('import time\ntime.sleep(20)\n')
    with pytest.raises(ValueError, match='시간'):
        _rpc([sys.executable, str(tmp)], 'purpose', timeout=.1)


def test_live_playwright_collects_visible_controls_but_not_password_values():
    import os
    from pathlib import Path
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        executable = os.environ.get('DASHBOARD_TEST_CHROMIUM') or pw.chromium.executable_path
    if not Path(executable).is_file():
        pytest.skip('Playwright Chromium is not installed')
    requests = []
    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(('<button>문서 목차 열기</button><label>검색<input value="private-value"></label>'
                              '<span id="chosen-label">고객 코드</span><input aria-labelledby="chosen-label">'
                              '<input type="password" value="secret"><button hidden>숨김</button>'
                              '<button onclick="fetch(\'/changed\')">쓰기</button>').encode())
        def log_message(self, *_args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Page)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        items = inspect_page(f'http://127.0.0.1:{server.server_port}/',
                             BrowserConfig(executable_path=executable))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)
    assert ('button', '문서 목차 열기') in {(x.role, x.name) for x in items}
    assert ('textbox', '검색') in {(x.role, x.name) for x in items}
    assert ('textbox', '고객 코드') in {(x.role, x.name) for x in items}
    assert not any(x.name in {'private-value', 'secret', '숨김'} for x in items)
    assert '/changed' not in requests


async def test_local_tool_sends_only_after_preview_and_stages_without_run(user, tmp_path, monkeypatch):
    from nicegui import ui
    from app.ai_chat import scenario_ui
    from app.common.database import Database
    from app.pages import ai_chat, ui_test
    from app.testing.runner import UITestRun

    calls = []
    db = Database(tmp_path / 'dashboard.db')
    def inspect(url, config):
        calls.append('observe')
        assert url == START
        return OBSERVED
    def generate(_exe, goal, url, targets, browser):
        calls.append('generate')
        assert goal == '목차 확인' and url == START and targets == OBSERVED
        return build_draft(json.dumps(ANSWER), url, targets, browser=browser)
    def must_not_run(*_args, **_kwargs):
        raise AssertionError('staging must not execute the test')
    monkeypatch.setattr(UITestRun, 'start', must_not_run)
    monkeypatch.setattr(scenario_ui, 'inspect_page', inspect)
    monkeypatch.setattr(scenario_ui, 'generate_draft', generate)
    monkeypatch.setenv('KJA_PORTABLE_DATA', str(tmp_path))
    @ui.page('/pi-tool-draft')
    def fixture():
        stage = ui_test.render(db)
        ai_chat.render(db, local=True, stage_scenario=stage)
    await user.open('/pi-tool-draft')
    user.find(kind=ui.button, content='로컬 도구').click()
    await user.should_see(kind=ui.tab, content='UI 시나리오 만들기', retries=80)
    user.find(kind=ui.tab, content='UI 시나리오 만들기').click()
    goal = next(iter(user.find(marker='pi-scenario-goal').elements))
    url = next(iter(user.find(marker='pi-scenario-url').elements))
    goal.set_value('목차 확인')
    url.set_value(START)
    user.find(marker='pi-scenario-observe').click()
    await user.should_see('2개 요소 확인', retries=80)
    assert calls == ['observe']
    user.find(marker='pi-scenario-generate').click()
    await user.should_see('형식 검증 완료', retries=80)
    user.find(marker='pi-scenario-stage').click()
    await user.should_see('Pi 초안을 불러왔어요.', retries=80)
    assert calls == ['observe', 'generate']
    runner_url = next(iter(user.find(marker='ui-test-start-url').elements))
    assert runner_url.value == START
    from app.ai_chat.history import History
    assert not History(db).threads()


def test_ambiguous_purpose_can_return_followup_without_staging():
    with pytest.raises(ValueError, match='성공하면 무엇이 보여야'):
        build_draft(json.dumps({'questions': ['성공하면 무엇이 보여야 하나요?']}), START, OBSERVED)


def test_real_pi_rpc_with_loopback_model(monkeypatch, tmp_path):
    """Optional live Pi binary smoke; model is only a synthetic loopback SSE server."""
    import os
    from pathlib import Path
    from app.ai_chat.scenario_draft import generate_draft

    pi = os.environ.get('DASHBOARD_TEST_PI')
    if not pi or not Path(pi).is_file():
        pytest.skip('Set DASHBOARD_TEST_PI to the Pi standalone binary')
    model_requests = []
    class Model(BaseHTTPRequestHandler):
        def do_GET(self):
            html = ('<button onclick="document.querySelector(\'h1\').hidden=false">문서 목차 열기</button>'
                    '<h1 hidden>문서 목차 · Index</h1>')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(html.encode('utf-8'))
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers.get('Content-Length', '0'))))
            model_requests.append((self.path, data))
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.end_headers()
            base = {'id': 'chatcmpl-draft', 'object': 'chat.completion.chunk', 'created': 1,
                    'model': 'synthetic-draft'}
            for delta, reason in (({'role': 'assistant', 'content': json.dumps(ANSWER, ensure_ascii=False)}, None), ({}, 'stop')):
                frame = {**base, 'choices': [{'index': 0, 'delta': delta, 'finish_reason': reason}]}
                self.wfile.write(('data: ' + json.dumps(frame, ensure_ascii=False) + '\n\n').encode('utf-8'))
            self.wfile.write(b'data: [DONE]\n\n')
        def log_message(self, *_args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Model)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    home = tmp_path / 'home'
    profile = home / '.pi' / 'agent'
    profile.mkdir(parents=True)
    (profile / 'settings.json').write_text(json.dumps({
        'defaultProvider': 'scenario-smoke', 'defaultModel': 'synthetic-draft',
    }))
    (profile / 'models.json').write_text(json.dumps({'providers': {'scenario-smoke': {
        'apiKey': 'synthetic-local-key', 'baseUrl': f'http://127.0.0.1:{server.server_port}/v1',
        'api': 'openai-completions',
        'models': [{'id': 'synthetic-draft', 'name': 'Synthetic local model', 'reasoning': False,
                    'input': ['text'], 'contextWindow': 16384, 'maxTokens': 2048}],
    }}}))
    try:
        start = f'http://127.0.0.1:{server.server_port}/docs'
        chromium = os.environ.get('DASHBOARD_TEST_CHROMIUM')
        cfg = BrowserConfig(executable_path=chromium)
        targets = inspect_page(start, cfg) if chromium else OBSERVED
        assert targets[0].name == '문서 목차 열기'
        assert not any(x.name == '문서 목차 · Index' for x in targets)
        # On Windows Chrome depends on the runner's normal user profile.
        # Redirect just the Pi child to temporary credentials and settings.
        with monkeypatch.context() as settings_env:
            settings_env.setenv('HOME', str(home))
            settings_env.setenv('USERPROFILE', str(home))
            settings_env.setenv('PI_CODING_AGENT_DIR', str(profile))
            draft = generate_draft(pi, '문서 목차를 열고 Index 제목 확인', start, targets)
        if chromium:
            from app.testing.runner import UITestRun
            test = UITestRun(tmp_path / 'evidence')
            ids = []
            for _ in range(2):
                ids.append(test.start(draft, start, False, cfg))
                assert test.process.wait(timeout=30) == 0, test.snapshot()
                assert [row['status'] for row in test.snapshot()['steps']] == ['passed', 'passed']
            assert ids[0] != ids[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)
    assert parse_scenario(draft).steps[0].name == '문서 목차 열기'
    [request] = model_requests
    assert request[0] == '/v1/chat/completions'
    payload = json.dumps(request[1], ensure_ascii=False)
    assert '문서 목차를 열고' in payload and start not in payload
    assert not request[1].get('tools')
    assert not any(profile.glob('sessions/**/*.jsonl'))


def test_navigation_redirect_is_not_followed_by_observation():
    import os
    chrome = os.environ.get('DASHBOARD_TEST_CHROMIUM')
    if not chrome:
        pytest.skip('Set DASHBOARD_TEST_CHROMIUM for cross-origin isolation checks')
    attempted = []
    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            attempted.append(self.path)
            self.send_response(302 if self.path == '/' else 200)
            if self.path == '/':
                self.send_header('Location', '/redirect-target')
            self.end_headers()
        def log_message(self, *_args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Redirect)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(ValueError, match='화면을 읽지 못했어요'):
            inspect_page(f'http://127.0.0.1:{server.server_port}/', BrowserConfig(executable_path=chrome))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)
    assert attempted == ['/']
