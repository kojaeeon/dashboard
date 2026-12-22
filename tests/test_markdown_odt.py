from base64 import b64decode
from io import BytesIO
from zipfile import ZipFile

import pytest
from odf import teletype
from odf.draw import Image
from odf.opendocument import load
from odf.table import Table
from odf.text import A, H, OutlineLevelStyle, P, Span

from app.common.markdown_odt import markdown_to_odt, odt_mermaid_sources


def test_odt_uses_native_outline_numbering_and_keeps_body():
    source = ('\ufeff---\r\nprivate: excluded\r\n---\r\n'
              '# **관계인 개발**\r\n## 등록\r\n### 프로그램 정보\r\n#### 참고\r\n'
              '\r\n| 이름 | 값 |\r\n| --- | --- |\r\n| ID | 01 |\r\n'
              '\r\n```md\r\n# 코드 예시\r\n```\r\n\r\n'
              '- [그림 ![대체 텍스트](a.png)](https://example.org)\r\n')
    payload = markdown_to_odt(source)
    with ZipFile(BytesIO(payload)) as archive:
        assert archive.testzip() is None
        assert archive.read('mimetype') == b'application/vnd.oasis.opendocument.text'
    doc = load(BytesIO(payload))
    headings = doc.text.getElementsByType(H)
    assert [(int(h.getAttribute('outlinelevel')), teletype.extractText(h)) for h in headings] == [
        (1, '관계인 개발'), (2, '등록'), (3, '프로그램 정보'), (4, '참고'),
    ]
    outline = doc.styles.getElementsByType(OutlineLevelStyle)
    assert [(n.getAttribute('numformat'), int(n.getAttribute('displaylevels'))) for n in outline[:3]] == [
        ('1', 1), ('1', 2), ('1', 3),
    ]
    assert teletype.extractText(doc.text.getElementsByType(Table)[0]) == '이름값ID01'
    body = teletype.extractText(doc.text)
    assert '# 코드 예시' in body
    assert '대체 텍스트' in body
    assert 'private: excluded' not in body


@pytest.mark.parametrize('source', ['', '\ufeff---\nkey: value\n---\n'])
def test_odt_rejects_empty_body(source):
    with pytest.raises(ValueError, match='본문이 없습니다'):
        markdown_to_odt(source)


def test_odt_embeds_each_mermaid_and_keeps_styled_code_as_text():
    png = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMB/6X1N7sAAAAASUVORK5CYII='
    source = ('# 흐름도\n\n```mermaid\nflowchart LR\nA --> B\n```\n\n'
              '```sql\nSELECT id\n  FROM customers;\n```\n\n'
              '```Mermaid\nflowchart TD\nC --> D\n```\n')
    assert odt_mermaid_sources(source) == ['flowchart LR\nA --> B\n', 'flowchart TD\nC --> D\n']
    payload = markdown_to_odt(source, (png, None))
    doc = load(BytesIO(payload))
    [picture] = doc.text.getElementsByType(Image)
    with ZipFile(BytesIO(payload)) as archive:
        assert archive.read(picture.getAttribute('href')) == b64decode(png)

    [code] = [p for p in doc.text.getElementsByType(P) if p.getAttribute('stylename') == 'MarkdownCodeBlock']
    [label] = code.getElementsByType(Span)
    assert teletype.extractText(label) == 'SQL'
    assert 'SELECT id' in teletype.extractText(code)
    assert '  FROM customers;' in teletype.extractText(code)
    assert '흐름도를 렌더링할 수 없습니다' in teletype.extractText(doc.text)
    assert 'flowchart' not in teletype.extractText(doc.text)


def _png(color='red'):
    from PIL import Image as PillowImage

    output = BytesIO()
    PillowImage.new('RGB', (800, 400), color).save(output, format='PNG')
    return output.getvalue()


def test_odt_embeds_data_html_local_and_web_images_in_document_order(tmp_path):
    from base64 import b64encode
    from odf.draw import Frame
    from odf.svg import Desc
    from app.common.markdown_odt import export_markdown_odt, odt_web_image_sources

    local = tmp_path / '화면 1.png'
    local.write_bytes(_png('blue'))
    data = b64encode(_png()).decode()
    web = 'https://example.org/screenshot.png'
    source = (
        f'# 점검\n\n시작 ![캡처](data:image/png;base64,{data}) 끝\n\n'
        '<img src="화면%201.png" alt="로컬 이미지" width="200">\n\n'
        '| 결과 |\n| --- |\n'
        f'| [![웹 이미지]({web})](https://example.org/) |\n\n'
        '~~~md\n![본문이 아닌 코드](https://example.org/ignore.png)\n~~~\n'
    )
    assert odt_web_image_sources(source) == [web]
    payload, missing = export_markdown_odt(source, base_directory=tmp_path, web_images={web: data})
    assert missing == 0
    doc = load(BytesIO(payload))
    frames = doc.text.getElementsByType(Frame)
    assert [teletype.extractText(f.getElementsByType(Desc)[0]) for f in frames] == ['캡처', '로컬 이미지', '웹 이미지']
    assert [f.getAttribute('width') for f in frames] == ['16.000cm'] * 3
    assert [f.getAttribute('height') for f in frames] == ['8.000cm'] * 3
    with ZipFile(BytesIO(payload)) as archive:
        assert [archive.read(f.getElementsByType(Image)[0].getAttribute('href')) for f in frames] == [
            _png(), local.read_bytes(), _png(),
        ]
        assert archive.read('META-INF/manifest.xml').count(b'image/png') == 3


def test_odt_marks_unavailable_images_without_linking_to_them(tmp_path):
    from app.common.markdown_odt import export_markdown_odt

    docs = tmp_path / 'docs'
    docs.mkdir()
    (tmp_path / 'outside.png').write_bytes(_png())
    (docs / 'invalid.png').write_bytes(b'not an image')
    source = ('![밖](../outside.png)\n\n![깨짐](invalid.png)\n\n'
              '![원격](https://example.org/no-cors.png)')
    payload, missing = export_markdown_odt(source, base_directory=docs)
    assert missing == 3
    doc = load(BytesIO(payload))
    assert not doc.text.getElementsByType(Image)
    assert not doc.text.getElementsByType(A)
    body = teletype.extractText(doc.text)
    for alt in ('밖', '깨짐', '원격'):
        assert f'[이미지 불러오기 실패: {alt}]' in body


def test_saved_document_embeds_dashboard_static_images_without_original_folder(tmp_path):
    from app.common.markdown_odt import export_markdown_odt

    images = tmp_path / 'images'
    images.mkdir()
    asset = images / '화면 1.png'
    asset.write_bytes(_png('blue'))
    (tmp_path / 'outside.png').write_bytes(_png('red'))
    payload, missing = export_markdown_odt(
        '# 저장된 문서\n\n![캡처](/images/화면%201.png?rev=2)\n\n'
        '![외부](/images/%2e%2e/outside.png)\n\n'
        '![다른 서버](//other.invalid/images/화면%201.png)',
        image_directory=images)
    assert missing == 2
    with ZipFile(BytesIO(payload)) as archive:
        pictures = [archive.read(path) for path in archive.namelist() if path.startswith('Pictures/')]
        assert pictures == [asset.read_bytes()]


def test_saved_local_document_embeds_scoped_absolute_and_backslash_paths(tmp_path):
    from app.common.markdown_odt import export_markdown_odt

    docs = tmp_path / 'docs'
    directory = docs / 'captures'
    directory.mkdir(parents=True)
    image = directory / '캡처.png'
    image.write_bytes(_png('blue'))
    outside = tmp_path / 'outside.png'
    outside.write_bytes(_png('red'))
    payload, missing = export_markdown_odt(
        f'<img src="{image.as_uri()}" alt="파일 URI">\n\n'
        f'<img src="{image.as_posix()}" alt="절대경로">\n\n'
        r'<img src="captures\캡처.png" alt="역슬래시">' '\n\n'
        f'<img src="{outside.as_uri()}" alt="문서 폴더 밖">',
        base_directory=docs)
    assert missing == 1
    assert len(load(BytesIO(payload)).text.getElementsByType(Image)) == 3


def test_odt_matches_preview_for_dot_relative_images(tmp_path):
    from app.common.markdown_odt import export_markdown_odt

    images = tmp_path / 'static'
    (images / '001').mkdir(parents=True)
    (images / 'test.png').write_bytes(_png('blue'))
    (images / '001' / 'grid.png').write_bytes(_png('green'))
    docs = tmp_path / 'docs'
    (docs / 'images').mkdir(parents=True)
    (docs / 'images' / 'test.png').write_bytes(_png('red'))
    (docs / 'images' / 'only-local.png').write_bytes(_png('yellow'))

    source = '![popup](./images/test.png)\n![grid](./images/001/grid.png)'
    for base in (None, docs):
        payload, missing = export_markdown_odt(source, image_directory=images, base_directory=base)
        assert missing == 0
        with ZipFile(BytesIO(payload)) as archive:
            assert {archive.read(n) for n in archive.namelist() if n.startswith('Pictures/')} == {
                _png('blue'), _png('green'),
            }

    payload, missing = export_markdown_odt('![local](./images/only-local.png)',
                                          image_directory=images, base_directory=docs)
    assert missing == 0
    with ZipFile(BytesIO(payload)) as archive:
        assert [archive.read(n) for n in archive.namelist() if n.startswith('Pictures/')] == [_png('yellow')]
