"""샘플 ODS 템플릿, JSON, 가상 화면 이미지를 재생성한다. 실제 화면 캡처는 하지 않는다."""

import argparse
import json
from pathlib import Path

from odf.opendocument import OpenDocumentSpreadsheet
from odf.style import (MasterPage, PageLayout, PageLayoutProperties, ParagraphProperties,
                       Style, TableCellProperties, TableColumnProperties, TableProperties,
                       TableRowProperties, TextProperties)
from odf.table import CoveredTableCell, Table, TableCell, TableColumn, TableRow
from odf.text import P
from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(__file__).resolve().parent


def create_template(path: Path) -> None:
    doc = OpenDocumentSpreadsheet()
    page = PageLayout(name="ReportPage")
    page.addElement(PageLayoutProperties(pagewidth="21cm", pageheight="29.7cm",
                                        printorientation="portrait", margin="1.2cm"))
    doc.automaticstyles.addElement(page)
    doc.masterstyles.addElement(MasterPage(name="Standard", pagelayoutname=page))
    table_style = Style(name="ReportTable", family="table", masterpagename="Standard")
    table_style.addElement(TableProperties(display=True, align="left"))
    doc.automaticstyles.addElement(table_style)
    column = Style(name="Column", family="table-column")
    column.addElement(TableColumnProperties(columnwidth="2.3cm"))
    doc.automaticstyles.addElement(column)

    def cell_style(name, *, fill=None, bold=False, size="11pt", color="#243247"):
        style = Style(name=name, family="table-cell")
        props = {"verticalalign": "middle", "wrapoption": "wrap", "padding": "0.12cm"}
        if fill:
            props["backgroundcolor"] = fill
        style.addElement(TableCellProperties(**props))
        style.addElement(TextProperties(fontfamily="Malgun Gothic", fontsize=size,
                                       fontweight="bold" if bold else "normal", color=color))
        style.addElement(ParagraphProperties(textalign="left"))
        doc.automaticstyles.addElement(style)
        return style

    styles = {
        "body": cell_style("Body"),
        "title": cell_style("Title", bold=True, size="19pt"),
        "label": cell_style("Label", fill="#EDF2F7", bold=True),
        "input": cell_style("Input", fill="#FFF8E6"),
        "section": cell_style("Section", fill="#E7EEF8", bold=True),
    }
    sheet = Table(name="보고서", stylename=table_style, printranges="보고서.A1:보고서.H24")
    doc.spreadsheet.addElement(sheet)
    for _ in range(8):
        sheet.addElement(TableColumn(stylename=column))

    def row(height, segments):
        number = len(sheet.getElementsByType(TableRow)) + 1
        row_style = Style(name=f"Row{number}", family="table-row")
        row_style.addElement(TableRowProperties(rowheight=f"{height}cm", useoptimalrowheight=False))
        doc.automaticstyles.addElement(row_style)
        line = TableRow(stylename=row_style)
        total = 0
        for width, text, kind in segments:
            cell = TableCell(valuetype="string", stylename=styles[kind])
            if width > 1:
                cell.setAttribute("numbercolumnsspanned", width)
            cell.addElement(P(text=text))
            line.addElement(cell)
            for _ in range(width - 1):
                line.addElement(CoveredTableCell())
            total += width
        assert total == 8
        sheet.addElement(line)

    row(0.3, [(8, "", "body")])
    row(1.2, [(8, "{{TITLE}}", "title")])
    row(0.4, [(8, "", "body")])
    for label, marker in (("프로젝트", "PROJECT"), ("작성자", "AUTHOR"),
                          ("기준일", "REPORT_DATE"), ("실행 결과", "RESULT")):
        row(0.75, [(2, label, "label"), (6, "{{" + marker + "}}", "input")])
    row(0.4, [(8, "", "body")])
    row(0.7, [(8, "작업 내용", "section")])
    row(2.4, [(8, "{{SUMMARY}}", "input")])
    row(0.4, [(8, "", "body")])
    row(0.7, [(8, "화면 증빙", "section")])
    # 한 행을 충분히 높여 이미지가 다른 셀/인쇄 페이지로 넘어가지 않게 한다.
    row(8.7, [(8, "{{SCREENSHOT}}", "input")])
    row(0.4, [(8, "", "body")])
    row(0.7, [(8, "확인 사항", "section")])
    row(1.7, [(8, "{{NOTES}}", "input")])
    # 실제 사용한 영역만 인쇄한다.
    sheet.setAttribute("printranges", "보고서.A1:보고서.H16")
    doc.save(str(path), addsuffix=False)


def create_sample_image(path: Path) -> None:
    """외부 서비스나 개인정보 없이 재현할 수 있는 가상 테스트 결과 화면."""
    canvas = Image.new("RGB", (1280, 560), "#F4F6FA")
    draw = ImageDraw.Draw(canvas)
    font_path = Path("C:/Windows/Fonts/malgun.ttf")

    def font(size):
        return ImageFont.truetype(str(font_path), size) if font_path.exists() else ImageFont.load_default(size=size)

    draw.rectangle((0, 0, 1280, 68), fill="#22324B")
    draw.text((32, 17), "DASHBOARD / SAMPLE TEST RUN", font=font(25), fill="white")
    draw.text((40, 96), "샘플 실행 결과 (가상 화면)", font=font(32), fill="#22324B")
    for x, title, value in ((40, "실행 항목", "3"), (450, "성공", "3"), (860, "실패", "0")):
        draw.rounded_rectangle((x, 158, x + 380, 260), radius=12, fill="white", outline="#D8E0EC")
        draw.text((x + 20, 172), title, font=font(20), fill="#52617A")
        draw.text((x + 20, 202), value, font=font(32), fill="#225B42")
    for index, label in enumerate(("로그인 화면 열기", "조회 조건 입력 및 검색", "결과 목록 표시 확인")):
        y = 295 + index * 64
        draw.rectangle((40, y, 1240, y + 52), fill="white")
        draw.text((60, y + 9), label, font=font(23), fill="#22324B")
        draw.text((1100, y + 9), "PASS", font=font(23), fill="#225B42")
    draw.text((40, 510), "예제 데이터로 만든 이미지입니다. 실제 운영 화면 캡처가 아닙니다.", font=font(19), fill="#52617A")
    canvas.save(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="기존 샘플 입력 파일 교체")
    args = parser.parse_args()
    paths = [BASE_DIR / name for name in ("template.ods", "sample_screenshot.png", "report_data.json")]
    if not args.force and any(path.exists() for path in paths):
        parser.error("샘플 입력이 이미 있습니다. 재생성하려면 --force를 사용하세요.")
    create_template(paths[0])
    create_sample_image(paths[1])
    data = {
        "fields": {
            "TITLE": "대시보드 테스트 결과 보고서",
            "PROJECT": "dashboard 예제 프로젝트",
            "AUTHOR": "홍길동",
            "REPORT_DATE": "2026-11-29",
            "RESULT": "3건 실행 / 3건 성공 / 0건 실패 (예제 데이터)",
            "SUMMARY": "1. 로그인 화면을 열었습니다.\n2. 조회 조건을 입력하고 검색을 실행했습니다.\n3. 결과 목록이 표시되는 것을 확인했습니다.",
            "NOTES": "첨부 화면은 예제 코드가 생성한 가상 화면입니다.\n실제 사용 시 작업 내용과 스크린샷 경로를 변경하세요.",
        },
        "images": {"SCREENSHOT": {"path": "sample_screenshot.png", "max_width_cm": 17.6, "max_height_cm": 8.2}},
    }
    paths[2].write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("샘플 입력 생성 완료:")
    for path in paths:
        print(path)


if __name__ == "__main__":
    main()
