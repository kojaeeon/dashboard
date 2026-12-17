import os
import sqlite3
from contextlib import closing

from nicegui import ui

from app.ai_chat.client import Link
from app.common.database import Database
from app.pages import ai_chat


async def test_local_doc_tool_previews_without_ai(user, tmp_path, monkeypatch):
    db = Database(tmp_path / 'dashboard.db')
    db.save_document('[업무/점검] 한국어 정기점검 계획', '# 준비\n\n검토 문구와 업무 비밀은 밖으로 가지 않아요.\n\n![외부](https://example.invalid/out)')
    monkeypatch.setenv('KJA_PORTABLE_DATA', str(tmp_path))
    def unexpected(*_args, **_kwargs):
        raise AssertionError('local tool used AI transport')
    monkeypatch.setattr(Link, 'events', unexpected)

    @ui.page('/local-docs')
    def fixture():
        ai_chat.render(db, local=True)

    await user.open('/local-docs')
    user.find(kind=ui.button, content='로컬 도구').click()
    await user.should_see(kind=ui.tab, content='문서찾기', retries=80)
    user.find(kind=ui.tab, content='문서찾기').click()
    await user.should_see('1건 ·', retries=80)
    q = next(iter(user.find(kind=ui.input, content='문서 검색어').elements))
    q.set_value('기점검')
    user.find(kind=ui.button, content='찾기').click()
    await user.should_see('한국어 정기점검 계획', retries=80)
    user.find(kind=ui.button, content='미리보기').click()
    await user.should_see('읽기 전용', retries=80)
    await user.should_see('검토 문구와 업무 비밀', retries=80)
    html = [element.content for element in user.find(kind=ui.html).elements]
    assert not any('<img' in h or 'href=' in h for h in html)
    with db.connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM ai_chat_turns').fetchone()[0] == 0


async def test_sqlite_catalog_ui_and_offline_cache(user, tmp_path, monkeypatch):
    db = Database(tmp_path / 'dashboard.db')
    source = tmp_path / 'source.db'
    with closing(sqlite3.connect(source)) as conn, conn:
        conn.executescript('CREATE TABLE ORDERS (STORE INTEGER NOT NULL, ID INTEGER NOT NULL, '
                           'STATUS TEXT DEFAULT "new", PRIMARY KEY (STORE, ID));')
    monkeypatch.setenv('KJA_PORTABLE_DATA', str(tmp_path))
    monkeypatch.setenv('DASHBOARD_LOCAL_TOOLS_SQLITE', str(source))
    monkeypatch.delenv('DASHBOARD_CODEGEN_DB2_CONNECT', raising=False)
    monkeypatch.delenv('DASHBOARD_DB2_CONNECT', raising=False)

    @ui.page('/local-crud')
    def fixture():
        ai_chat.render(db, local=True)

    await user.open('/local-crud')
    user.find(kind=ui.button, content='로컬 도구').click()
    await user.should_see(kind=ui.tab, content='문서찾기', retries=80)
    user.find(kind=ui.button, content='테이블 검색').click()
    await user.should_see('1개 · 최대', retries=80)
    table = next(iter(user.find(kind=ui.select, content='테이블 선택').elements))
    table.set_value(0)
    user.find(kind=ui.button, content='메타 조회').click()
    await user.should_see('PK: STORE, ID', retries=80)
    user.find(kind=ui.button, content='메타 보기').click()
    await user.should_see(kind=ui.button, content='컬럼명 복사', retries=80)
    await user.should_see(kind=ui.button, content='표 복사', retries=80)
    await user.should_see(kind=ui.button, content='CSV 내보내기', retries=80)
    await user.should_see(kind=ui.button, content='Markdown 내보내기', retries=80)
    grid = next(iter(user.find(kind=ui.table).elements))
    assert len(grid.rows) == 3 and grid.rows[0]['required'] == 'Y'
    filter_box = next(iter(user.find(kind=ui.input, content='컬럼명·설명 필터').elements))
    filter_box.set_value('stat')
    assert [row['name'] for row in grid.rows] == ['STATUS']
    assert any('WHERE "STORE" = ? AND "ID" = ?' in e.content for e in user.find(kind=ui.code).elements)
    from app.ai_chat.local_catalog import Catalog
    catalog = Catalog(tmp_path / 'local-tools' / 'catalog.sqlite3')
    assert catalog.find_saved() == []
    user.find(kind=ui.button, content='메타 저장').click()
    await user.should_see('로컬 SQLite에 저장했어요.', retries=80)
    assert catalog.find_saved()[0].snapshot.table.name == 'ORDERS'
    user.find(marker='table-metadata-close').click()
    os.rename(source, source.with_suffix('.gone'))
    user.find(kind=ui.switch, content='저장본만').click()
    user.find(kind=ui.button, content='테이블 검색').click()
    await user.should_see('1개 · 최대', retries=80)
    table.set_value(0)
    user.find(kind=ui.button, content='메타 조회').click()
    await user.should_see('저장본 ·', retries=80)
    assert not source.exists()


async def test_nonlocal_chat_does_not_mount_tools(user, tmp_path):
    db = Database(tmp_path / 'dashboard.db')

    @ui.page('/nonlocal')
    def fixture():
        ai_chat.render(db, local=False)

    await user.open('/nonlocal')
    await user.should_not_see('로컬 도구')


def test_local_cache_excluded_from_project_zip_and_explicit_sftp(tmp_path, monkeypatch):
    import pytest
    from app.backup.manifest import Manifest
    from app.backup.planner import build_plan
    from app.backup.sftp import build_copy_plan

    project = tmp_path / 'repo'
    cache = project / 'data' / 'local-tools'
    cache.mkdir(parents=True)
    (cache / 'docs.sqlite3').write_bytes(b'index can contain document text')
    (cache / 'docs.sqlite3-journal').write_bytes(b'cache journal')
    (project / 'example.md').write_text('okay', encoding='utf-8')
    monkeypatch.setenv('KJA_PORTABLE_DATA', str(cache.parent))
    manifest = Manifest.model_validate({
        'title': 'Test',
        'project': {'root': str(project)},
        'backup': {'directory': str(tmp_path / 'backup')},
        'files': [{'source': 'data/local-tools/docs.sqlite3', 'target': '/tmp/should-not-copy'}],
        'sftp': {'host': 'localhost', 'username': 'example'},
    })
    assert [f.relative for f in build_plan(manifest, tmp_path, scope='all').files] == ['example.md']
    with pytest.raises(ValueError, match='제외된'):
        build_plan(manifest, tmp_path, scope='files')
    with pytest.raises(ValueError, match='전송할 파일'):
        build_copy_plan(manifest, tmp_path)
