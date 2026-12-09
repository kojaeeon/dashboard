import re

import pytest
import yaml
from nicegui import ui

from app.common import markdown_templates as templates
from app.common.database import Database, LAST_MARKDOWN_DOCUMENT
from app.common.markdown_file import split_frontmatter
from app.pages import markdown


def test_bundled_templates_are_plain_md():
    assert '# 개요' in templates.load_template('default')
    frontmatter, body = split_frontmatter(templates.load_template('ui-test'))
    data = yaml.safe_load(frontmatter)
    assert set(data) == {'workItem', 'browser', 'step'}
    assert data['step'] == []
    assert '# 테스트 목적' in body
    assert '### 조회 제목' in templates.load_template('sql')
    assert templates.load_template('blank') == ''
    with pytest.raises(ValueError):
        templates.load_template('../private')


def test_templates_are_read_fresh_with_bom_and_size_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(templates, 'TEMPLATE_DIR', tmp_path)
    file = tmp_path / 'default.md'
    file.write_bytes(b'\xef\xbb\xbf---\r\ntitle: draft\r\n---\r\n')
    assert templates.load_template('default') == '---\ntitle: draft\n---\n'
    file.write_text('# changed', encoding='utf-8')
    assert templates.load_template('default') == '# changed'
    file.write_bytes(b'a' * (2 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match='2MB'):
        templates.load_template('default')


@pytest.mark.parametrize('title,group', [('', '업무'), ('제목', '업무//SQL'), ('제목', '업무]'), ('반\n줄', '')])
def test_invalid_draft_title_and_group(title, group):
    with pytest.raises(ValueError):
        templates.draft_title(title, group)


async def test_new_md_copies_template_and_saves_new_id_in_group(user, tmp_path, monkeypatch):
    monkeypatch.setattr(templates, 'TEMPLATE_DIR', tmp_path)
    default = tmp_path / 'default.md'
    default.write_text('# 기본 항목', encoding='utf-8')
    scenario = tmp_path / 'ui-test.md'
    yaml_md = '---\nstep: []\n---\n\n# 시나리오 본문\n'
    scenario.write_text(yaml_md, encoding='utf-8')
    db = Database(tmp_path / 'workspace.db')
    prior = db.save_document('[업무] 기존 문서', '# 그대로')
    db.set_setting(LAST_MARKDOWN_DOCUMENT, f'document:{prior}')

    @ui.page('/new-md')
    def page():
        markdown.render(db)

    await user.open('/new-md')
    live = {'body': '# 그대로'}
    user.javascript_rules[re.compile(r'.*markdown-save-snapshot.*')] = lambda _: live['body']
    user.find(marker='md-new-document').click()
    await user.should_see('새 문서 · 저장 전')
    editor = next(iter(user.find(kind=ui.codemirror).elements))
    assert editor.value == '# 기본 항목'
    live['body'] = editor.value
    user.find(marker='md-template-ui-test').click()
    await user.should_see('시나리오 본문')
    assert editor.value == yaml_md
    assert len(db.document_summaries()) == 1
    assert db.setting(LAST_MARKDOWN_DOCUMENT) == f'document:{prior}'

    title = next(iter(user.find(kind=ui.input, content='문서 제목').elements))
    group = next(iter(user.find(marker='md-new-group').elements))
    title.set_value('고객 조회')
    group.set_value('업무 / 검증')
    await user.should_see('저장될 위치: 업무 › 검증 › 고객 조회')
    live['body'] = yaml_md.replace('시나리오 본문', '내 테스트')
    user.find(kind=ui.button, content='저장').click()
    await user.should_see('문서를 저장했습니다.')
    created = db.document_summaries()[0]
    assert created['id'] != prior
    assert created['title'] == '[업무/검증] 고객 조회'
    assert db.document(created['id'])['content'] == live['body']
    assert db.document(prior)['content'] == '# 그대로'
    assert scenario.read_text(encoding='utf-8') == yaml_md
    selected = next(iter(user.find(marker=f"saved-md-{created['id']}").elements))
    assert selected.props['aria-current'] == 'true'
    assert not group.visible

    await user.open('/new-md')
    await user.should_see('내 테스트')
    default.write_text('# 새 기본 항목', encoding='utf-8')
    user.find(marker='md-new-document').click()
    await user.should_see('새 기본 항목')
    assert db.document(created['id'])['content'] == live['body']


async def test_template_switch_protects_edit_and_blank_never_reads_file(user, tmp_path):
    db = Database(tmp_path / 'workspace.db')

    @ui.page('/draft-md')
    def page():
        markdown.render(db)

    await user.open('/draft-md')
    live = {'body': markdown.SAMPLE}
    user.javascript_rules[re.compile(r'.*markdown-save-snapshot.*')] = lambda _: live['body']
    user.find(marker='md-new-document').click()
    await user.should_see('새 문서 · 저장 전')
    editor = next(iter(user.find(kind=ui.codemirror).elements))
    editor.set_value('# 내 초안')
    live['body'] = '# 내 초안'
    user.find(marker='md-template-blank').click()
    await user.should_see('저장하지 않은 변경사항을 버릴까요?')
    user.find(kind=ui.button, content='계속 편집').click()
    assert editor.value == '# 내 초안'
    user.find(marker='md-template-blank').click()
    await user.should_see('저장하지 않은 변경사항을 버릴까요?')
    user.find(kind=ui.button, content='변경사항 버리기').click()
    await user.should_not_see('내 초안')
    assert editor.value == ''
    assert not db.document_summaries()
