"""ODS 템플릿의 단독 셀 마커를 텍스트와 이미지로 채우는 독립 실행 예제.

실행: python examples/ods_template/ods_report.py
자세한 사용법과 템플릿 작성 규칙은 같은 폴더의 README.md를 참고하세요.
"""

from __future__ import annotations

import argparse
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import tempfile

from odf import teletype
from odf.draw import Frame, Image as OdfImage
from odf.namespaces import OFFICENS, TABLENS, TEXTNS
from odf.opendocument import load
from odf.table import TableCell
from odf.text import P
from PIL import Image, ImageOps

BASE_DIR = Path(__file__).resolve().parent
MARKER = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")


def set_cell_text(cell, value: str) -> None:
    """셀/병합 서식은 두고 텍스트 문단만 바꾼다. 줄바꿈은 별도 문단으로 저장."""
    paragraphs = [n for n in cell.childNodes if getattr(n, "qname", None) == (TEXTNS, "p")]
    paragraph_style = paragraphs[0].getAttribute("stylename") if paragraphs else None
    for paragraph in paragraphs:
        cell.removeChild(paragraph)
    # 마커 셀을 문자열로 설정한다. '=...'도 수식으로 실행되지 않는다.
    for attr in ("value", "datevalue", "booleanvalue", "timevalue", "stringvalue"):
        if (OFFICENS, attr.replace("value", "-value") if attr != "value" else attr) in cell.attributes:
            cell.removeAttribute(attr)
    if (TABLENS, "formula") in cell.attributes:
        cell.removeAttribute("formula")
    cell.setAttribute("valuetype", "string")
    for line in value.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        paragraph = P(stylename=paragraph_style) if paragraph_style else P()
        # addText 대신 teletype을 쓰면 연속 공백/탭도 ODF 표현으로 보존된다.
        teletype.addTextToElement(paragraph, line)
        cell.addElement(paragraph)


def prepare_image(spec: dict, config_dir: Path) -> tuple[bytes, float, float]:
    """이미지를 PNG로 정규화하고 지정한 cm 상자 안에 원본 비율로 맞춘다."""
    if not isinstance(spec, dict) or not isinstance(spec.get("path"), str):
        raise ValueError("images의 각 항목에는 문자열 path가 필요합니다.")
    bounds = []
    for key, default in (("max_width_cm", 17.6), ("max_height_cm", 8.2)):
        value = spec.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{key}는 유한한 양수여야 합니다.")
        bounds.append(float(value))
    path = (config_dir / spec["path"]).resolve()
    with Image.open(path) as source:
        # 스마트폰 사진 등의 EXIF 회전을 반영하고 외부 연결 없이 임베딩한다.
        picture = ImageOps.exif_transpose(source).convert("RGBA")
        width_px, height_px = picture.size
        scale = min(bounds[0] / width_px, bounds[1] / height_px)
        stream = BytesIO()
        picture.save(stream, format="PNG")
    return stream.getvalue(), width_px * scale, height_px * scale


def marker_cells(document) -> dict:
    """마커는 셀 전체에 단독으로 둔다. Calc의 분할된 text:span도 인식한다."""
    found = {}
    for cell in document.spreadsheet.getElementsByType(TableCell):
        text = teletype.extractText(cell).strip()
        match = MARKER.fullmatch(text)
        if not match:
            if "{{" in text or "}}" in text:
                raise ValueError(f"마커는 셀 전체에 단독으로 작성하세요: {text!r}")
            continue
        key = match.group(1)
        if key in found:
            raise ValueError(f"중복 마커: {key}. 각 위치에 고유한 이름을 사용하세요.")
        # 반복 셀/행에 있는 마커는 여러 위치를 의미하므로 조용히 복제하지 않는다.
        node = cell
        while node is not document.spreadsheet:
            for local in ("number-columns-repeated", "number-rows-repeated"):
                if int(node.attributes.get((TABLENS, local), 1)) != 1:
                    raise ValueError(f"반복 셀/행의 마커는 지원하지 않습니다: {key}")
            node = node.parentNode
        found[key] = cell
    if not found:
        raise ValueError("템플릿에서 {{NAME}} 형식의 마커를 찾지 못했습니다.")
    return found


def generate_report(template: Path, config: Path, output: Path, *, overwrite=False) -> Path:
    """1. 읽기 → 2. 검증 → 3. 텍스트 치환 → 4. 이미지 내장 → 5. 새 ODS 저장."""
    template, config, output = (Path(p).resolve() for p in (template, config, output))
    if template.suffix.lower() != ".ods" or output.suffix.lower() != ".ods":
        raise ValueError("템플릿과 출력 파일의 확장자는 .ods여야 합니다.")
    if output in (template, config):
        raise ValueError("출력은 템플릿/설정 파일과 다른 경로여야 합니다.")
    if output.exists() and not overwrite:
        raise FileExistsError(f"출력 파일이 이미 있습니다: {output} (--overwrite로 교체)")
    data = json.loads(config.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or set(data) - {"fields", "images"}:
        raise ValueError("JSON 최상위에는 fields, images만 지정하세요.")
    fields, images = data.get("fields", {}), data.get("images", {})
    if not isinstance(fields, dict) or not isinstance(images, dict):
        raise ValueError("fields와 images는 JSON 객체여야 합니다.")
    if any(not isinstance(value, str) for value in fields.values()):
        raise ValueError("fields 값은 문자열이어야 합니다. 줄바꿈은 \\n으로 지정하세요.")
    if fields.keys() & images.keys():
        raise ValueError("fields와 images에 같은 이름을 사용할 수 없습니다.")

    document = load(str(template))
    if document.mimetype != "application/vnd.oasis.opendocument.spreadsheet":
        raise ValueError("ODS 스프레드시트 템플릿이 아닙니다.")
    cells = marker_cells(document)
    supplied = fields.keys() | images.keys()
    missing, extra = cells.keys() - supplied, supplied - cells.keys()
    if missing or extra:
        raise ValueError(f"마커 불일치: 설정에 없음={sorted(missing)}, 템플릿에 없음={sorted(extra)}")
    # 모든 이미지를 먼저 읽어 입력 오류가 발생해도 기존 출력은 건드리지 않는다.
    prepared = {key: prepare_image(spec, config.parent) for key, spec in images.items()}
    for key, value in fields.items():
        set_cell_text(cells[key], value)
    for key, (png, width, height) in prepared.items():
        cell = cells[key]
        set_cell_text(cell, "")
        href = document.addPictureFromString(png, "image/png")
        frame = Frame(name=f"Screenshot_{key}", anchortype="paragraph",
                      width=f"{width:.4f}cm", height=f"{height:.4f}cm", x="0.15cm", y="0.15cm")
        frame.addElement(OdfImage(href=href, type="simple", show="embed", actuate="onLoad"))
        # Calc에서는 프레임을 table:table-cell의 자식으로 둔다.
        cell.addElement(frame)

    output.parent.mkdir(parents=True, exist_ok=True)
    # 먼저 같은 디렉터리의 임시 파일을 완성한다. 실패 시 불완전한 ODS를 남기지 않는다.
    fd, temporary = tempfile.mkstemp(suffix=".ods", dir=output.parent)
    os.close(fd)
    try:
        document.save(temporary, addsuffix=False)
        if overwrite:
            os.replace(temporary, output)
        else:
            # Windows rename은 기존 목적지가 있으면 실패한다. POSIX에서는 hard link로 보호.
            if os.name == "nt":
                os.rename(temporary, output)
            else:
                os.link(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, default=BASE_DIR / "template.ods")
    parser.add_argument("--data", type=Path, default=BASE_DIR / "report_data.json")
    parser.add_argument("--output", type=Path, default=BASE_DIR / "output" / "report.ods")
    parser.add_argument("--overwrite", action="store_true", help="이미 있는 결과 파일 교체")
    args = parser.parse_args()
    try:
        result = generate_report(args.template, args.data, args.output, overwrite=args.overwrite)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"생성 실패: {exc}\n")
    print(f"생성 완료: {result}")


if __name__ == "__main__":
    main()
