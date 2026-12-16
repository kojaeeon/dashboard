from contextlib import closing
from io import BytesIO
from zipfile import ZipFile

import pytest

from app.codegen.frontmatter import read_work_item, work_item_yaml
from app.codegen.local import FILES, LOCAL_TARGETS, LocalGenerator, configured_generator
from app.codegen.service import GenerationRequest, build_zip

COLUMNS = [
    ('DEMO', 'ITEMS', 0, 'ITEM_ID', None, 'INTEGER', 4, 0, 'N', None, 'Y'),
    ('DEMO', 'ITEMS', 1, 'SITE_ID', None, 'INTEGER', 4, 0, 'N', None, 'Y'),
    ('DEMO', 'ITEMS', 2, 'LABEL', '이름', 'VARCHAR', 25, 0, 'Y', None, 'N'),
]


class DB:
    def __init__(self, rows=COLUMNS):
        self.rows = rows
        self.closed = 0

    def cursor(self):
        return self

    def execute(self, sql, args):
        self.sql, self.args = sql, args

    def fetchall(self):
        return self.rows

    def close(self):
        self.closed += 1


@pytest.fixture
def templates(tmp_path):
    for name, template in zip(FILES.values(), [
        '{{ info.package_path }} {{ columns[2].REMARKS }} {{columns[2].JAVA_TYPE}}',
        '<mapper>{{ maps.select_sql }}\n{{ maps.update_sql }}\n{{ maps.delete_sql }}</mapper>',
        'public class {{ info.pgmNm }}Ctl {}',
    ], strict=True):
        (tmp_path / name).write_text(template, encoding='utf-8')
    return tmp_path


def request(targets=LOCAL_TARGETS, program='Screen_01'):
    return GenerationRequest('items', 'Item', '항목', 'example.item', targets, program)


def test_local_metadata_templates_zip_and_pk(templates):
    db = DB()
    files = LocalGenerator(templates, lambda: db).generate(request())
    assert db.args == (None, 'ITEMS')
    assert "T.TYPE = 'P'" in db.sql
    assert db.closed == 2
    assert [file.path for file in files] == [
        'docs/output/ItemVo.java', 'docs/output/ItemDao.xml', 'docs/output/Screen_01Ctl.java',
    ]
    assert files[1].language == 'xml'
    sql = files[1].content
    assert sql.count('WHERE ITEM_ID = #{itemId} AND SITE_ID = #{siteId}') == 3
    assert 'SET LABEL = #{label}' in sql
    assert 'SET ITEM_ID' not in sql
    with closing(ZipFile(BytesIO(build_zip(files)))) as archive:
        assert '이름 String' in archive.read(files[0].path).decode()


def test_mapper_without_pk_is_blocked(templates):
    db = DB([r[:-1] + ('N',) for r in COLUMNS])
    with pytest.raises(ValueError, match='기본키'):
        LocalGenerator(templates, lambda: db).generate(request(('Mapper',)))


def test_missing_program_does_not_query(templates):
    with pytest.raises(ValueError, match='pgmNm'):
        LocalGenerator(templates, lambda: pytest.fail('DB opened')).generate(request(program=''))


def test_missing_template_does_not_query(templates):
    (templates / 'ctl.java.j2').unlink()
    with pytest.raises(ValueError, match='ctl.java.j2'):
        LocalGenerator(templates, lambda: pytest.fail('DB opened')).generate(request())


def test_program_name_round_trip():
    doc = read_work_item('---\nworkItem: {table: ITEMS, service: Item, serviceNm: 항목, package: ex, pgmNm: Screen_01}\n---')
    assert doc['program_name'] == 'Screen_01'
    assert 'pgmNm: Screen_01' in work_item_yaml(doc)


def test_auto_detect_local_templates(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('DASHBOARD_CODEGEN_TEMPLATE_DIR', raising=False)
    assert configured_generator() is None
    (tmp_path / 'app/docs/template/code').mkdir(parents=True)
    assert isinstance(configured_generator(), LocalGenerator)


@pytest.mark.asyncio
async def test_ui_uses_local_generator_and_frontmatter(user, tmp_path, templates, monkeypatch):
    from nicegui import ui
    from app.common.database import Database
    from app.pages.code_gen import render

    from app.ai_chat.local_catalog import Catalog, Column, Db2Source, Snapshot, TableRef

    def offline():
        pytest.fail('saved Code Gen selection must never open a DB connection')

    generator = LocalGenerator(templates, offline)
    monkeypatch.setenv('KJA_PORTABLE_DATA', str(tmp_path))
    source = Db2Source(offline)
    columns = (Column('ID', 'BIGINT', False, None, pk_order=1),
               Column('NAME', 'VARCHAR(100)', True, None),
               Column('REMARK', 'VARCHAR(250)', True, None, remarks='항목 이름'))
    Catalog(tmp_path / 'local-tools' / 'catalog.sqlite3').save_explicit(
        source, Snapshot(TableRef('DEMO', 'ITEMS'), columns, '2026-12-16T02:00:00+00:00',
                         'db2', catalog_name='DEMO_DB'), '시험 DB')
    monkeypatch.setattr('app.pages.code_gen.configured_generator', lambda: generator)
    db = Database(str(tmp_path / 'dashboard.db'))
    db.save_document('로컬 템플릿 시험', '''---
workItem:
  table: DEMO.ITEMS
  service: Item
  serviceNm: 항목
  package: example.item
  pgmNm: Screen_01.xfdl
---
''')

    @ui.page('/local-codegen-test')
    def page():
        render(db)

    await user.open('/local-codegen-test')
    user.find(kind=ui.button, content='SQLite 저장 문서').click()
    user.find(kind=ui.button, content='로컬 템플릿 시험').click()
    await user.should_see('생성 정보 5개를 자동 입력했습니다.')
    user.find(kind=ui.button, content='조회').click()
    await user.should_see('1개 · 최대 50개 표시')
    selection = next(iter(user.find(kind=ui.select, content='② 테이블 선택').elements))
    selection.set_value(0)
    await user.should_see('업무 DB에 연결하지 않음')
    user.find(kind=ui.button, content='메타 보기').click()
    await user.should_see('테이블 메타')
    user.find(marker='table-metadata-close').click()
    user.find(marker='code-gen-preview').click()
    await user.should_see('3개 파일')
    await user.should_see('Screen_01Ctl.java')
    user.find(kind=ui.button, content='공통 VO 추가').click()
    inputs = {e.label: e for e in user.find(kind=ui.input).elements}
    inputs['클래스명'].set_value('PageVo')
    manual = next(iter(user.find(kind=ui.textarea, content='직접 추가할 필드').elements))
    manual.set_value('pageNumber: Integer')
    user.find(kind=ui.button, content='목록에 추가').click()
    await user.should_see('example.item.common.vo.PageVo')
    user.find(marker='code-gen-preview').click()
    await user.should_see('4개 파일')
    await user.should_see('PageVo.java')


def test_malformed_mapper_xml_is_not_exported(templates):
    (templates / 'templateDao.xml.j2').write_text('<mapper><bad></mapper>')
    with pytest.raises(ValueError, match='XML 문법'):
        LocalGenerator(templates, DB).generate(request(('Mapper',)))
