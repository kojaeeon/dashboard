"""Read the checked-in Markdown templates as editable text, never as code."""
from pathlib import Path

from app.common.markdown_file import normalize_newlines


TEMPLATE_DIR = Path(__file__).resolve().parents[1] / 'docs' / 'templates'
TEMPLATES = {
    'default': ('기본 문서', 'default.md'),
    'ui-test': ('UI Test', 'ui-test.md'),
    'sql': ('SQL 모음', 'sql.md'),
    'blank': ('빈 문서', None),
}


def load_template(key: str) -> str:
    if key not in TEMPLATES:
        raise ValueError('지원하지 않는 문서 템플릿입니다.')
    _, filename = TEMPLATES[key]
    if filename is None:
        return ''
    path = TEMPLATE_DIR / filename
    # Load on selection so on-disk edits apply to future drafts.
    with path.open('rb') as source:
        payload = source.read(2 * 1024 * 1024 + 1)
    if len(payload) > 2 * 1024 * 1024:
        raise ValueError('2MB 이하의 템플릿만 지원합니다.')
    return normalize_newlines(payload.decode('utf-8-sig'))


def draft_title(title: str, group: str) -> str:
    title = title.strip()
    if not title or '\n' in title or '\r' in title:
        raise ValueError('문서 제목을 한 줄로 입력하세요.')
    if not group.strip():
        return title
    parts = [part.strip() for part in group.split('/')]
    if len(parts) > 12 or any(not part or any(c in part for c in '[]\r\n') for part in parts):
        raise ValueError('저장 그룹은 그룹/하위그룹 형식으로 입력하세요.')
    return f"[{'/'.join(parts)}] {title}"
