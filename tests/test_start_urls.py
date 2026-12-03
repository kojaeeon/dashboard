import pytest
import yaml

from app.testing.scenario import parse_scenario, scenario_preview


SCENARIO = '''---
title: 환경별 시작 주소
qa_url: https://root.example.test/app/
local_url: http://127.0.0.1:9000/app/
browser:
  base_url: http://127.0.0.1:8080/app/
  qa_url: https://qa.example.test/app/
  dev_url: https://dev.example.test/app/
step:
  - {action: goto, url: next}
  - {action: screenshot}
---
'''


def test_named_start_urls_are_loaded_but_not_browser_engine_settings():
    result = parse_scenario(SCENARIO)
    assert result.browser.base_url == 'http://127.0.0.1:8080/app/'
    assert result.start_urls == {
        'qa_url': 'https://qa.example.test/app/',
        'local_url': 'http://127.0.0.1:9000/app/',
        'dev_url': 'https://dev.example.test/app/',
    }
    assert 'qa_url' not in result.browser.model_dump()
    assert result.steps[0].url == 'next'
    preview = yaml.safe_load(scenario_preview(SCENARIO))
    assert set(preview) == {'qa_url', 'local_url', 'browser', 'step'}
    assert preview['browser']['qa_url'] == result.start_urls['qa_url']


@pytest.mark.parametrize('invalid', ['file:///tmp/a', '/app/', '123', 'https://:8080', 'http://example.test:bad'])
def test_invalid_start_url_reports_the_key(invalid):
    with pytest.raises(ValueError, match=r'browser\.dev_url:'):
        parse_scenario(SCENARIO.replace('https://dev.example.test/app/', invalid))


async def test_ui_selects_start_url_and_passes_it_to_runner(user, tmp_path, monkeypatch):
    from nicegui import ui
    from app.common.database import Database
    from app.pages import ui_test

    db = Database(str(tmp_path / 'dashboard.db'))
    folder = tmp_path / 'md'
    folder.mkdir()
    local_scenario = folder / 'environments.md'
    local_scenario.write_text(SCENARIO, encoding='utf-8')
    db.add_folder(str(folder))
    starts = []

    def start(self, markdown, url, headed, config):
        starts.append((markdown, url))
        self.output = tmp_path / 'run'
        return 'selected-url'

    monkeypatch.setattr(ui_test.UITestRun, 'start', start)

    @ui.page('/start-url-test')
    def page():
        ui_test.render(db)

    await user.open('/start-url-test')
    await user.should_not_see(marker='ui-test-start-url-select')
    address = next(iter(user.find(marker='ui-test-start-url').elements))

    user.find(kind=ui.select, content='시나리오 선택').click()
    user.find('등록 폴더 · md / environments.md').click()
    select = next(iter(user.find(marker='ui-test-start-url-select').elements))
    assert select.visible
    assert address.value == 'http://127.0.0.1:8080/app/'

    with user.scope(marker='ui-test-run-settings'):
        user.find(marker='ui-test-start-url-select').click()
        user.find('qa_url').click()
    assert address.value == 'https://qa.example.test/app/'
    assert 'readonly' in address.props

    with user.scope(marker='ui-test-run-settings'):
        user.find(marker='ui-test-start-url-select').click()
        user.find('기본 (base_url) / 직접 입력').click()
    assert address.value == 'http://127.0.0.1:8080/app/'
    assert 'readonly' not in address.props

    with user.scope(marker='ui-test-run-settings'):
        user.find(marker='ui-test-start-url-select').click()
        user.find('dev_url').click()
    user.find(kind=ui.select, content='시나리오 선택').click()
    user.find('기본 예시 · ui-test-smoke.md').click()
    assert not select.visible
    assert 'readonly' not in address.props

    user.find(kind=ui.select, content='시나리오 선택').click()
    user.find('등록 폴더 · md / environments.md').click()
    assert select.value == 'base_url'
    with user.scope(marker='ui-test-run-settings'):
        user.find(marker='ui-test-start-url-select').click()
        user.find('dev_url').click()
    user.find(kind=ui.button, content='테스트 실행').click()
    await user.should_see('실행 준비 중 · selected-url', retries=30)
    assert starts == [(SCENARIO, 'https://dev.example.test/app/')]
    assert local_scenario.read_text(encoding='utf-8') == SCENARIO
