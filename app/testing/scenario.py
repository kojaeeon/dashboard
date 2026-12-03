"""Validate executable frontmatter before starting a browser."""
import re
from typing import Literal
from dataclasses import dataclass, field
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator


class Step(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: str
    label: str = ''
    selector: str = ''
    id: str = ''
    role: str = ''
    name: str = ''
    text: str = ''
    attr: dict[str, str] = Field(default_factory=dict)
    syscode: str = ''
    exact: bool = True
    nth: int | None = Field(default=None, ge=0)
    value: str | int | float | bool | None = None
    url: str = ''
    timeout: int | None = Field(default=None, ge=100, le=120000)
    script: str = ''
    arg: JsonValue = None

    @model_validator(mode='after')
    def validate_action(self):
        supported = {'goto', 'menu', 'click', 'dblclick', 'text', 'fill', 'jsfill', 'select',
                     'check', 'uncheck', 'press', 'wait', 'assert_text',
                     'assert_visible', 'screenshot', 'popup', 'frame', 'main_frame', 'js'}
        if self.action not in supported:
            raise ValueError(f'지원하지 않는 action: {self.action}')
        if self.action != 'js' and self.model_fields_set.intersection({'script', 'arg'}):
            raise ValueError('script와 arg는 js 액션에서만 사용할 수 있습니다.')
        if self.action == 'goto':
            if not (self.url or self.value):
                raise ValueError('goto: url 또는 value가 필요합니다.')
        elif self.action == 'frame':
            if not (self.selector or self.value):
                raise ValueError('frame: iframe selector 또는 value가 필요합니다.')
        elif self.action == 'js':
            if not self.script.strip():
                raise ValueError('js: script가 필요합니다.')
        elif self.action not in {'screenshot', 'main_frame'}:
            if not any((self.selector, self.id, self.role, self.label, self.text, self.attr, self.syscode)):
                raise ValueError(f'{self.action}: 대상을 지정하세요.')
        if self.action in {'text', 'fill', 'jsfill', 'select', 'press', 'assert_text'} and self.value is None:
            raise ValueError(f'{self.action}: value가 필요합니다.')
        if any(not re.fullmatch(r'[A-Za-z_][\w:.-]*', key) for key in self.attr):
            raise ValueError('attr 키는 HTML 속성 이름이어야 합니다.')
        return self


class Viewport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    width: int = Field(default=1440, ge=1, le=16384)
    height: int = Field(default=1000, ge=1, le=16384)


class BrowserConfig(BaseModel):
    model_config = ConfigDict(extra='forbid')
    browser: Literal['chromium', 'firefox', 'webkit'] = 'chromium'
    executable_path: str | None = None
    viewport: Viewport = Field(default_factory=Viewport)
    base_url: str = 'http://127.0.0.1:8080'
    timeout: int = Field(default=10000, ge=100, le=120000)
    headless: bool = False

    @model_validator(mode='after')
    def validate_url(self):
        validate_base_url(self.base_url)
        if self.executable_path is not None:
            self.executable_path = self.executable_path.strip() or None
        return self


def parse_browser_config(markdown: str) -> BrowserConfig:
    """Accept a standalone browser MD or a scenario-style browser mapping."""
    if len(markdown.encode('utf-8')) > 2 * 1024 * 1024:
        raise ValueError('브라우저 MD는 2MB 이하로 작성하세요.')
    match = re.match(r'\A\ufeff?---[ \t]*\r?\n(.*?)\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|$)', markdown, re.S)
    if not match:
        raise ValueError('브라우저 MD 맨 위에 YAML 프론트매터(---)가 필요합니다.')
    try:
        metadata = yaml.safe_load(match[1])
        if not isinstance(metadata, dict) or 'browser' not in metadata:
            raise ValueError('browser 항목이 필요합니다.')
        return BrowserConfig.model_validate(metadata['browser'] if isinstance(metadata['browser'], dict) else metadata)
    except (yaml.YAMLError, ValidationError, RecursionError) as exc:
        raise ValueError(f'브라우저 설정 검증 실패: {exc}') from exc


def effective_browser(scenario: BrowserConfig, override: BrowserConfig | None = None) -> BrowserConfig:
    values = scenario.model_dump()
    if override is not None:
        specified = override.model_dump(exclude_unset=True)
        if 'viewport' in specified:
            specified['viewport'] = {**values['viewport'], **specified['viewport']}
        values.update(specified)
    return BrowserConfig.model_validate(values)


@dataclass
class Scenario:
    title: str
    work_item: dict
    browser: BrowserConfig
    steps: list[Step]
    start_urls: dict[str, str] = field(default_factory=dict)


def _scenario_metadata(markdown: str) -> dict:
    if len(markdown.encode('utf-8')) > 2 * 1024 * 1024:
        raise ValueError('시나리오는 2MB 이하로 작성하세요.')
    match = re.match(r'\A\ufeff?---[ \t]*\r?\n(.*?)\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|$)', markdown, re.S)
    if not match:
        raise ValueError('문서 맨 위에 YAML 프론트메터(---)가 필요합니다.')
    try:
        metadata = yaml.safe_load(match[1])
    except (yaml.YAMLError, RecursionError) as exc:
        raise ValueError(f'프론트메터 검증 실패: {exc}') from exc
    if not isinstance(metadata, dict):
        raise ValueError('프론트메터는 key: value 형식이어야 합니다.')
    return metadata


def _is_start_url(key) -> bool:
    return isinstance(key, str) and key.endswith('_url') and key != 'base_url'


def _browser_and_start_urls(metadata: dict) -> tuple[BrowserConfig, dict[str, str]]:
    settings = metadata.get('browser', {})
    browser_values = settings
    start_urls = {key: (key, value) for key, value in metadata.items() if _is_start_url(key)}
    if isinstance(settings, dict):
        browser_values = {key: value for key, value in settings.items() if not _is_start_url(key)}
        start_urls.update({key: (f'browser.{key}', value) for key, value in settings.items() if _is_start_url(key)})

    validated = {}
    for key, (location, value) in start_urls.items():
        if not isinstance(value, str):
            raise ValueError(f'{location}: 시작 URL을 문자열로 입력하세요.')
        try:
            validated[key] = validate_base_url(value.strip())
        except ValueError as exc:
            raise ValueError(f'{location}: {exc}') from exc
    return BrowserConfig.model_validate(browser_values), validated


def scenario_preview(markdown: str) -> str:
    metadata = _scenario_metadata(markdown)
    preview = {key: value for key, value in metadata.items() if _is_start_url(key)}
    preview.update({key: metadata[key] for key in ('browser', 'step') if key in metadata})
    if not preview:
        return ''
    return yaml.safe_dump(preview, allow_unicode=True, sort_keys=False)


def parse_scenario(markdown: str) -> Scenario:
    metadata = _scenario_metadata(markdown)
    try:
        raw_steps = metadata.get('step')
        if not isinstance(raw_steps, list) or not 1 <= len(raw_steps) <= 500:
            raise ValueError('step에 1~500개 단계가 필요합니다.')
        steps = [Step.model_validate(step) for step in raw_steps]
        browser, start_urls = _browser_and_start_urls(metadata)
        work_item = metadata.get('workItem', {})
        if not isinstance(work_item, dict):
            raise ValueError('workItem은 key: value 형식이어야 합니다.')
        title = metadata.get('title') or work_item.get('serviceNm') or work_item.get('menu') or 'UI 시나리오'
        return Scenario(str(title), work_item, browser, steps, start_urls)
    except (ValidationError, RecursionError) as exc:
        raise ValueError(f'프론트메터 검증 실패: {exc}') from exc


def validate_base_url(value):
    try:
        if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 or c == chr(127) for c in value):
            raise ValueError
        parsed = urlparse(value)
        if parsed.scheme not in {'http', 'https'} or not parsed.hostname:
            raise ValueError
        _ = parsed.port  # urllib validates the port when accessed.
    except ValueError as exc:
        raise ValueError('시작 URL은 올바른 http:// 또는 https:// 주소여야 합니다.') from exc
    return value

