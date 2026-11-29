"""독립 실행: python -m unittest discover -s examples/ods_template -v"""

import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from odf import teletype
from odf.draw import Frame, Image as OdfImage
from odf.opendocument import load
from odf.table import TableCell
from odf.text import P, Span

from create_demo import create_template
from ods_report import BASE_DIR, generate_report, marker_cells, prepare_image


class OdsReportTests(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.root = Path(self.workspace.name)
        self.template = self.root / "template.ods"
        create_template(self.template)
        self.original = self.template.read_bytes()
        self.config = self.root / "data.json"
        self.data = json.loads((BASE_DIR / "report_data.json").read_text(encoding="utf-8"))
        self.data["images"]["SCREENSHOT"]["path"] = str(BASE_DIR / "sample_screenshot.png")
        self.output = self.root / "result" / "report.ods"

    def save_config(self):
        self.config.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")

    def generate(self, **kwargs):
        self.save_config()
        return generate_report(self.template, self.config, self.output, **kwargs)

    def test_text_image_manifest_and_template_preserved(self):
        self.data["fields"]["SUMMARY"] = "한글 & <태그>\n두 번째 줄  공백\t탭"
        self.generate()
        result = load(str(self.output))
        cells = result.spreadsheet.getElementsByType(TableCell)
        text = "\n".join(teletype.extractText(cell) for cell in cells)
        for line in self.data["fields"]["SUMMARY"].splitlines():
            self.assertIn(line, text)
        self.assertNotIn("{{", text)
        self.assertEqual(self.original, self.template.read_bytes())
        before = load(str(self.template)).spreadsheet.getElementsByType(TableCell)
        self.assertEqual([c.getAttribute("stylename") for c in before], [c.getAttribute("stylename") for c in cells])
        self.assertEqual([c.getAttribute("numbercolumnsspanned") for c in before],
                         [c.getAttribute("numbercolumnsspanned") for c in cells])
        frame = result.getElementsByType(Frame)[0]
        self.assertAlmostEqual(float(frame.getAttribute("width")[:-2]) / float(frame.getAttribute("height")[:-2]), 1280 / 560, places=3)
        href = result.getElementsByType(OdfImage)[0].getAttribute("href")
        with ZipFile(self.output) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist()[0], "mimetype")
            self.assertTrue(archive.read(href).startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertIn(href.encode(), archive.read("META-INF/manifest.xml"))

    def test_relative_image_path_is_based_on_config_directory(self):
        path = self.root / "한글 스크린샷.png"
        path.write_bytes((BASE_DIR / "sample_screenshot.png").read_bytes())
        self.data["images"]["SCREENSHOT"]["path"] = path.name
        self.generate()
        path.unlink()
        self.assertEqual(len(load(str(self.output)).getElementsByType(OdfImage)), 1)

    def test_overwrite_and_source_protection(self):
        self.generate()
        with self.assertRaises(FileExistsError):
            self.generate()
        self.generate(overwrite=True)
        with self.assertRaises(ValueError):
            generate_report(self.template, self.config, self.template, overwrite=True)

    def test_failed_image_keeps_existing_output(self):
        self.generate()
        original = self.output.read_bytes()
        self.data["images"]["SCREENSHOT"]["path"] = "missing.png"
        with self.assertRaises(FileNotFoundError):
            self.generate(overwrite=True)
        self.assertEqual(original, self.output.read_bytes())

    def test_unknown_and_missing_keys_rejected(self):
        self.data["fields"].pop("TITLE")
        self.data["fields"]["TYPO"] = "오타"
        with self.assertRaisesRegex(ValueError, "TITLE.*TYPO"):
            self.generate()
        self.assertFalse(self.output.exists())

    def test_split_spans_and_unrelated_formula_preserved(self):
        doc = load(str(self.template))
        title = marker_cells(doc)["TITLE"]
        title.removeChild(title.childNodes[0])
        paragraph = P()
        paragraph.addElement(Span(text="{{TI"))
        paragraph.addElement(Span(text="TLE}}"))
        title.addElement(paragraph)
        blank = doc.spreadsheet.getElementsByType(TableCell)[0]
        blank.setAttribute("formula", "of:=1+2")
        blank.setAttribute("valuetype", "float")
        blank.setAttribute("value", 3)
        doc.save(str(self.template), addsuffix=False)
        self.generate()
        result = load(str(self.output))
        self.assertEqual(result.spreadsheet.getElementsByType(TableCell)[0].getAttribute("formula"), "of:=1+2")

    def test_duplicate_and_inline_markers_rejected(self):
        for text in ("{{TITLE}}", "제목: {{TITLE}}"):
            doc = load(str(self.template))
            blank = doc.spreadsheet.getElementsByType(TableCell)[0]
            blank.addElement(P(text=text))
            with self.assertRaises(ValueError):
                marker_cells(doc)

    def test_invalid_image_dimensions_rejected(self):
        for value in (0, -1, True, "17cm", float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                prepare_image({"path": "irrelevant.png", "max_width_cm": value}, self.root)


if __name__ == "__main__":
    unittest.main()
