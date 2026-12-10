import asyncio
import json
import re
import pytest
from nicegui import ui
from app.common.database import Database


async def test_markdown_restores_saved_and_local_documents(user, tmp_path):
    from app.pages import markdown

    db = Database(str(tmp_path / 'ui.db'))
    doc_id = db.save_document('저장된 문서', '# 저장 본문')
    folder = tmp_path / 'md'
    folder.mkdir()
    local_file = folder / 'local.md'
    local_file.write_text('# 로컬 본문', encoding='utf-8')
    db.add_folder(str(folder))

    @ui.page('/restore-md')
    def page():
        markdown.render(db)

    await user.open('/restore-md')
    user.find(marker=f'saved-md-{doc_id}').click()
    db.save_document('저장된 문서', '# 갱신된 저장 본문', doc_id)
    await user.open('/restore-md')
    await user.should_see('갱신된 저장 본문')

    user.find(kind=ui.expansion, content='md').click()
    user.find('local.md').click()
    local_file.write_text('# 갱신된 로컬 본문', encoding='utf-8')
    await user.open('/restore-md')
    await user.should_see('갱신된 로컬 본문')


async def test_backup_restores_file_and_saved_document_without_a_plan(user, tmp_path):
    from app.pages import backup

    db = Database(str(tmp_path / 'ui.db'))
    folder = tmp_path / 'md'
    folder.mkdir()
    local_file = folder / 'backup-custom.md'
    example = backup.SAMPLE_PATH.read_text(encoding='utf-8')
    document = example.replace('KJA_샘플프로젝트', 'SQLite 백업')
    local = example.replace('KJA_샘플프로젝트', '로컬 백업')
    local_file.write_text(local, encoding='utf-8')
    doc_id = db.save_document('[업무/백업] 백업 문서', document)
    db.add_folder(str(folder))

    @ui.page('/restore-backup')
    def page():
        backup.render(db)

    await user.open('/restore-backup')
    user.find(kind=ui.select, content='백업 MD').click()
    user.find('md / backup-custom.md').click()
    await user.open('/restore-backup')
    editor = next(iter(user.find(kind=ui.codemirror).elements))
    base = next(iter(user.find(kind=ui.input, content='설정 기준 폴더').elements))
    assert editor.value == local
    assert base.value == str(folder)

    user.find(kind=ui.button, content='SQLite 저장 문서').click()
    user.find(kind=ui.expansion, content='업무 · 1').click()
    user.find(kind=ui.expansion, content='백업 · 1').click()
    item = user.find(marker=f'saved-md-{doc_id}')
    assert all('md-tree-doc' in element.classes for element in item.elements)
    item.click()
    db.save_document('[운영/보관] 백업 문서', document, doc_id)
    await user.open('/restore-backup')
    await user.should_see('운영 › 보관 › 백업 문서')
    editor = next(iter(user.find(kind=ui.codemirror).elements))
    execute = next(iter(user.find(kind=ui.button, content='ZIP 백업 실행').elements))
    assert db.setting('backup.last_document') == f'document:{doc_id}'
    assert editor.value == document
    assert not editor.enabled
    assert not execute.enabled


async def test_markdown_group_preview_save_move_and_reload(user, tmp_path):
    from app.pages import markdown

    db = Database(str(tmp_path / 'groups.db'))
    doc_id = db.save_document('기존 문서', '# 본문 유지')

    @ui.page('/md-groups')
    def page():
        markdown.render(db)

    await user.open('/md-groups')
    user.javascript_rules[re.compile(r'.*markdown-save-snapshot.*')] = lambda _: '# 본문 유지'
    user.find(marker=f'saved-md-{doc_id}').click()
    title = next(iter(user.find(kind=ui.input, content='문서 제목').elements))
    title.set_value('[업무/정기점검] 001-정기점검_설계')
    await user.should_see('저장될 위치: 업무 › 정기점검 › 001-정기점검_설계')
    user.find(kind=ui.button, content='저장').click()
    await user.should_see('문서를 저장했습니다.')
    for heading in ('업무 · 1', '정기점검 · 1'):
        group = next(iter(user.find(kind=ui.expansion, content=heading).elements))
        assert group.value is True
    title.set_value('[개발 참고] 001-정기점검_설계')
    user.find(kind=ui.button, content='저장').click()
    await user.should_see(kind=ui.label, content='개발 참고')
    await user.should_not_see(kind=ui.expansion, content='정기점검 · 1')
    selected = next(iter(user.find(marker=f'saved-md-{doc_id}').elements))
    assert 'md-tree-doc' in selected.classes
    assert selected.props['aria-current'] == 'true'
    assert db.document(doc_id)['title'] == '[개발 참고] 001-정기점검_설계'
    assert db.document(doc_id)['content'] == '# 본문 유지'
    assert len(db.document_summaries()) == 1
    await user.open('/md-groups')
    await user.should_see('저장될 위치: 개발 참고 › 001-정기점검_설계')


@pytest.mark.asyncio
async def test_document_and_work_flow(user, tmp_path, monkeypatch):
    import app.main as main
    monkeypatch.setattr(main, 'db', Database(str(tmp_path / 'ui.db')))
    # NiceGUI's fixture resets routes; register the page for this test.
    ui.page('/')(main.index)
    await user.open('/')
    await user.should_see('Markdown Workspace')
    user.javascript_rules[re.compile(r'.*markdown-save-snapshot.*')] = lambda _: main.markdown.SAMPLE
    user.find(kind=ui.select, content='Mermaid 테마').click()
    user.find('forest').click()
    assert main.db.setting('mermaid_theme') == 'forest'
    user.find(kind=ui.select, content='화면 테마').click()
    user.find('다크').click()
    assert main.db.setting('app_theme') == 'dark'
    user.find(kind=ui.button, content='저장').click()
    await user.should_see('문서를 저장했습니다.')
    assert main.db.list('documents')[0]['title'] == '시작하기'
    user.find('Work').click()
    await user.should_see('ADO · WIQL 조회')
    await user.should_see('파이프라인 모니터')
    user.find('UI_TEST').click()
    await user.should_see('프론트메터로 정의하는 UI 테스트')
    await user.should_see('9단계 · 프론트메터 검증 완료')
    user.find(kind=ui.tab, content='백업').click()
    await user.should_see('프론트메터 설정')
    await user.should_not_see('배포 타깃 루트')
    await user.should_not_see('배포 실행')
    user.find(kind=ui.button, content='계획 만들기').click()
    await user.should_see('계획 확인 완료 · 위 실행 버튼으로 이 파일들을 처리합니다.', retries=30)


@pytest.mark.asyncio
async def test_mixed_markdown(user):
    from app.common.markdown_viewer import MarkdownViewer

    @ui.page('/mixed')
    def mixed():
        MarkdownViewer.render('---\ntitle: Example\ntags: [docs, code]\n---\n# Mixed document\n```python\nprint("hello")\n```\n```mermaid\nflowchart TD\n A --> B\n```\nAfter diagram')

    await user.open('/mixed')
    await user.should_see('Frontmatter')
    await user.should_see('Mixed document')
    await user.should_see('After diagram')
    assert len(user.find(kind=ui.mermaid).elements) == 1
    assert len(user.find(kind=ui.code).elements) == 2


@pytest.mark.asyncio
async def test_markdown_pdf_renders_latest_body_without_saving(user, tmp_path):
    from app.pages.markdown import render

    db = Database(str(tmp_path / 'pdf.db'))
    snapshot = ('---\nprivate: excluded\n---\n# 최신 PDF 본문\n'
                '```python\nprint("hello")\n```\n'
                '```mermaid\nflowchart LR\n A --> B\n```\n')
    print_sources = []
    client = None

    @ui.page('/markdown-pdf')
    def markdown_pdf():
        nonlocal client
        client = ui.context.client
        render(db)

    def inspect_print_source(match):
        article = client.elements[int(match[1])]
        print_sources.append(list(article.descendants()))
        return 'ready'

    user.javascript_rules[re.compile(r'.*markdown-save-snapshot.*')] = lambda _: snapshot
    user.javascript_rules[re.compile(r'(?s).*printWindow\.print.*\}\s*\)\((\d+),')] = inspect_print_source
    await user.open('/markdown-pdf')
    user.find('PDF 출력').click()

    import asyncio
    for _ in range(50):
        if print_sources:
            break
        await asyncio.sleep(.01)
    assert len(print_sources) == 1
    elements = print_sources[0]
    assert [element.content.strip() for element in elements if isinstance(element, ui.code)] == ['print("hello")']
    assert any(isinstance(element, ui.markdown) and '최신 PDF 본문' in element.content for element in elements)
    assert sum(isinstance(element, ui.mermaid) for element in elements) == 1
    assert not any(isinstance(element, ui.expansion) for element in elements)
    assert db.list('documents') == []


@pytest.mark.asyncio
async def test_markdown_odt_downloads_current_editor_without_saving(user, tmp_path, monkeypatch):
    import asyncio
    from io import BytesIO

    from odf import teletype
    from odf.draw import Image
    from odf.opendocument import load
    from odf.text import H

    from app.pages.markdown import render

    db = Database(str(tmp_path / 'odt.db'))
    downloads = []

    @ui.page('/markdown-odt')
    def markdown_odt():
        render(db)

    def capture_download(content, *, filename, media_type):
        downloads.append((content, filename, media_type))

    monkeypatch.setattr(ui.download, 'content', capture_download)
    png = 'iVBORw0KGgoAAAANSUhEUgAAAAMAAAACCAIAAAASFvFNAAAAFUlEQVR4nGNkYPjPwMDAwMDAxAADABErAQPdiBRnAAAAAElFTkSuQmCC'
    user.javascript_rules[re.compile(r'.*markdown-save-snapshot.*')] = lambda _: (
        f'# 저장 전 제목\n## 하위 제목\n\n![캡처](data:image/png;base64,{png})\n\n'
        '![웹 이미지](https://example.org/image.png)')
    user.javascript_rules[re.compile(r'(?s).*odt-web-images.*')] = lambda _: png
    await user.open('/markdown-odt')
    user.find('ODT 내보내기').click()
    for _ in range(100):
        if downloads:
            break
        await asyncio.sleep(.01)

    [(content, filename, media_type)] = downloads
    assert filename == '시작하기.odt'
    assert media_type == 'application/vnd.oasis.opendocument.text'
    doc = load(BytesIO(content))
    assert [teletype.extractText(h) for h in doc.text.getElementsByType(H)] == ['저장 전 제목', '하위 제목']
    images = doc.text.getElementsByType(Image)
    assert len(images) == 2
    assert all(image.getAttribute('href').startswith('Pictures/') for image in images)
    assert db.list('documents') == []


@pytest.mark.asyncio
async def test_local_edit_saves_original_file_from_live_editor(user, tmp_path):
    from app.pages.markdown import render
    folder = tmp_path / 'docs'
    folder.mkdir()
    path = folder / 'local.md'
    path.write_bytes(b'\xef\xbb\xbf# Original\r\n')
    db = Database(str(tmp_path / 'local.db'))
    db.add_folder(str(folder))

    @ui.page('/local-save')
    def local_page():
        render(db)

    latest = '# 최신 수정\n```java\nString value = "한글 😀";\n```\n'
    user.javascript_rules[re.compile(r'.*markdown-save-snapshot.*')] = lambda _: latest
    await user.open('/local-save')
    user.find('docs').click()
    user.find('local.md').click()
    # Simulate a browser snapshot newer than the Python editor value.
    user.find(kind=ui.button, content='저장').click()
    await user.should_see('원본 MD 파일을 저장했습니다.')
    assert path.read_bytes() == b'\xef\xbb\xbf' + latest.replace('\n', '\r\n').encode('utf-8')
    assert db.list('documents') == []
    user.find('local.md').click()
    user.find(marker='text-mode').click()
    assert next(iter(user.find(kind=ui.codemirror).elements)).value == latest


@pytest.mark.asyncio
async def test_sqlite_save_uses_latest_browser_content(user, tmp_path):
    from app.pages.markdown import render
    db = Database(str(tmp_path / 'sqlite.db'))

    @ui.page('/sqlite-save')
    def sqlite_page():
        render(db)

    latest = {'content': '# First edit\n```python\nprint("😀")\n```'}
    user.javascript_rules[re.compile(r'.*markdown-save-snapshot.*')] = lambda _: latest['content']
    await user.open('/sqlite-save')
    user.find(kind=ui.button, content='저장').click()
    await user.should_see('문서를 저장했습니다.')
    assert db.list('documents')[0]['content'] == latest['content']
    latest['content'] = '# Second edit\n```java\nString s = "한글";\n```'
    user.find(kind=ui.button, content='저장').click()
    # Wait for the asynchronous click handler, not an earlier notification.
    import asyncio
    for _ in range(50):
        if db.list('documents')[0]['content'] == latest['content']:
            break
        await asyncio.sleep(.01)
    assert len(db.list('documents')) == 1
    assert db.list('documents')[0]['content'] == latest['content']


@pytest.mark.asyncio
async def test_backup_page_creates_zip_and_requires_new_plan(user, tmp_path, monkeypatch):
    import yaml
    from zipfile import ZipFile
    from app.pages import backup
    from app.backup import executor

    project = tmp_path / 'project'
    project.mkdir()
    (project / 'hello.txt').write_text('백업 내용', encoding='utf-8')
    sample = tmp_path / 'backup.md'
    sample.write_text('---\n' + yaml.safe_dump({
        'title': 'UI 백업', 'project': {'root': str(project)},
        'backup': {'directory': str(tmp_path / 'archives'), 'scope': 'all'},
        'deploy': {'method': 'ftp'},
    }) + '---\n', encoding='utf-8')
    monkeypatch.setattr(backup, 'SAMPLE_PATH', sample)
    monkeypatch.setattr(executor, 'data_root', lambda: tmp_path / 'data')
    db = Database(str(tmp_path / 'backup.db'))

    @ui.page('/backup-only')
    def backup_page():
        backup.render(db)

    await user.open('/backup-only')
    user.find(kind=ui.button, content='계획 만들기').click()
    await user.should_see('계획 확인 완료 · 위 실행 버튼으로 이 파일들을 처리합니다.', retries=30)
    user.find(kind=ui.button, content='ZIP 백업 실행').click()
    await user.should_see('성공 · 1/1개 완료', retries=30)
    await user.should_see('백업 ZIP')
    button = next(iter(user.find(kind=ui.button, content='ZIP 백업 실행').elements))
    assert not button.enabled
    with ZipFile(next((tmp_path / 'archives').glob('*.zip'))) as archive:
        assert archive.read('hello.txt').decode('utf-8') == '백업 내용'
    assert list((tmp_path / 'data/backup_runs').glob('*/result.json'))


@pytest.mark.asyncio
async def test_query_menu_displays_grid_and_sends_clipboard_text(user, monkeypatch, tmp_path):
    from app import main
    from app.common.database import Database

    from app.common.db2_query import QueryResult

    def execute_query(sql, factory_path):
        assert sql == "SELECT '한글' AS dup, 20 AS dup;"
        assert factory_path == 'local_db2:connect'
        return QueryResult(('dup', 'dup'), [('한글', 20)], False)

    monkeypatch.setenv('DASHBOARD_DB2_CONNECT', 'local_db2:connect')
    monkeypatch.setattr(main.query, 'execute_query', execute_query)
    monkeypatch.setattr(main, 'db', Database(str(tmp_path / 'ui.db')))
    ui.page('/')(main.index)
    copied = []

    def clipboard(match):
        copied.append(json.loads(match[1]))
        return True

    user.javascript_rules[re.compile(r'.*navigator\.clipboard\.writeText\((.*?)\);', re.DOTALL)] = clipboard
    await user.open('/')
    user.find(kind=ui.tab, content='쿼리조회').click()
    user.find(kind=ui.textarea, content='DB2 SQL').type("SELECT '한글' AS dup, 20 AS dup;")
    user.find('조회 실행').click()
    await user.should_see('1건', retries=30)

    grid = next(iter(user.find(marker='db2-query-result').elements))
    assert grid.options['pagination'] is False
    assert [column['headerName'] for column in grid.options['columnDefs']] == ['dup', 'dup']
    assert grid.options['rowData'] == [{'col_0': '한글', 'col_1': '20'}]

    user.find('MD 표 복사').click()
    await user.should_see('MD 표 복사 완료', retries=30)
    user.find('CSV 복사').click()
    await user.should_see('CSV 복사 완료', retries=30)
    assert copied == ['| dup | dup |\n| --- | --- |\n| 한글 | 20 |', 'dup,dup\r\n한글,20\r\n']


async def test_query_menu_previews_and_registers_markdown_then_exports_a_selected_query(user, monkeypatch, tmp_path):
    from app.common.db2_query import QueryResult
    from app.pages import query

    db = Database(str(tmp_path / 'query.db'))
    existing = '### 기존 조회\n```sql\nVALUES (1)\n```'
    doc_id = db.save_document('기존 문서', existing)
    new_content = '### 신규 조회\n```sql\nSELECT 2\n```'
    executed = []
    downloads = []
    download_ready = asyncio.Event()

    def execute_query(sql, factory_path):
        executed.append((sql, factory_path))
        return QueryResult(('값',), [(2,)], False)

    def download(content, **options):
        downloads.append((content, options))
        download_ready.set()

    monkeypatch.setenv('DASHBOARD_DB2_CONNECT', 'local_db2:connect')
    monkeypatch.setattr(query, 'execute_query', execute_query)
    monkeypatch.setattr(ui.download, 'content', download)

    @ui.page('/query')
    def page():
        query.render(db)

    await user.open('/query')
    user.find(kind=ui.button, content='저장된 MD 보기').click()
    item = next(iter(user.find(marker=f'saved-md-{doc_id}').elements))
    assert 'md-tree-doc' in item.classes
    assert item.props['aria-current'] == 'true'
    preview = next(iter(user.find(kind=ui.textarea, content='MD 본문 미리보기').elements))
    assert preview.value == existing
    user.find('이 문서 선택').click()
    user.find(kind=ui.select, content='쿼리 선택').click()
    user.find('기존 조회').click()
    sql = next(iter(user.find(kind=ui.textarea, content='DB2 SQL').elements))
    assert sql.value == 'VALUES (1)'
    assert not executed

    user.find(kind=ui.button, content='MD 등록').click()
    user.find(kind=ui.input, content='문서 제목').type('새 MD 문서')
    user.find(kind=ui.textarea, content='Markdown 본문').type(new_content)
    user.find(kind=ui.button, content='MD 저장').click()
    assert db.list('documents')[0]['content'] == new_content
    user.find(kind=ui.select, content='쿼리 선택').click()
    user.find('신규 조회').click()
    assert sql.value == 'SELECT 2'
    assert not executed
    user.find('조회 실행').click()
    await user.should_see('1건', retries=30)
    assert executed == [('SELECT 2', 'local_db2:connect')]

    user.find('HTML 다운로드').click()
    await asyncio.wait_for(download_ready.wait(), timeout=3)
    assert len(downloads) == 1
    html, options = downloads[0]
    assert '<h1>신규 조회</h1>' in html
    assert '<td>2</td>' in html
    assert 'SELECT 2' not in html
    assert options == {'filename': '신규_조회.html', 'media_type': 'text/html; charset=utf-8'}
