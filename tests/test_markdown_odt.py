from io import BytesIO
from zipfile import ZipFile

import pytest
from odf import teletype
from odf.opendocument import load
from odf.table import Table
from odf.text import H, OutlineLevelStyle

from app.common.markdown_odt import markdown_to_odt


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
