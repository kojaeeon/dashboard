# 영향도분석 ODS 생성

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from odf import teletype
from odf.opendocument import load
from odf.table import DatabaseRange, Table, TableCell, TableRow
from odf.text import P

from app.backup.manifest import parse_manifest, relative_path
from app.backup.planner import resolve_from


APP_DIR = Path(__file__).resolve().parents[1]
# 사용할 백업 MD의 절대 경로로 바꾸세요. 예: Path(r'C:\work\reports\impact-source.md')
SOURCE_MD = APP_DIR.parent / 'examples' / 'backup.md'
TEMPLATE = APP_DIR / 'scenario' / 'template' / 'impact_analysis.ods'
OUTPUT_DIR = APP_DIR.parent / 'data' / 'pyscript'
KST = timezone(timedelta(hours=9))


def _fill_rows(sheet, values):
    # 템플릿의 두 번째 행은 반복되는 빈 본문 행이며, 셀 서식을 제공한다.
    prototype = sheet.getElementsByType(TableRow)[1]
    styles = [cell.getAttribute('stylename') for cell in prototype.getElementsByType(TableCell)]
    min_rows = int(prototype.getAttribute('numberrowsrepeated') or 1)
    sheet.removeChild(prototype)

    for row_values in values:
        row = TableRow(stylename=prototype.getAttribute('stylename'))
        for style, value in zip(styles, row_values, strict=True):
            cell = TableCell(stylename=style, valuetype='string')
            for line in value.split('\n'):
                paragraph = P()
                teletype.addTextToElement(paragraph, line)
                cell.addElement(paragraph)
            row.addElement(cell)
        sheet.addElement(row)

    if len(values) < min_rows:
        prototype.setAttribute('numberrowsrepeated', min_rows - len(values))
        sheet.addElement(prototype)


def run():
    if not SOURCE_MD.is_absolute():
        raise ValueError('SOURCE_MD에 백업 MD의 절대경로를 지정하세요.')
    manifest = parse_manifest(SOURCE_MD.read_text(encoding='utf-8-sig'))
    if not manifest.files:
        raise ValueError('백업 MD의 files에 source 경로를 작성하세요.')

    project_root = resolve_from(SOURCE_MD.parent, manifest.project.root)
    summary = []
    details = []
    for entry in manifest.files:
        source = project_root / relative_path(entry.source)
        summary.append((source.name,))
        details.append((source.name, '수정', str(source), entry.description or ''))

    document = load(str(TEMPLATE))
    sheets = {sheet.getAttribute('name'): sheet for sheet in document.spreadsheet.getElementsByType(Table)}
    _fill_rows(sheets['영향도분석'], summary)
    _fill_rows(sheets['상세'], details)
    for filter_range in document.spreadsheet.getElementsByType(DatabaseRange):
        address = filter_range.getAttribute('targetrangeaddress') or ''
        if address.startswith(("$'상세'.", '$상세.', "'상세'.", '상세.')):
            filter_range.setAttribute('targetrangeaddress', f"$'상세'.$A$1:$D${len(details) + 1}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(KST).strftime('%Y%m%d_%H%M%S_%f')
    output = OUTPUT_DIR / f'impact_analysis_{timestamp}.ods'
    with TemporaryDirectory(dir=OUTPUT_DIR) as tmp_dir:
        staged = Path(tmp_dir) / output.name
        document.save(str(staged), addsuffix=False)
        staged.replace(output)
    print(f'{len(details)}개 파일 · {output}')


if __name__ == '__main__':
    run()
