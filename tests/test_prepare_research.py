"""The local corpus preparation layer accepts synthetic files only in these tests."""

from io import BytesIO
import json
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from jsa import extract_v2
from jsa.parser import WORD_RE
from jsa.research.prepare import prepare, pseudonymize


def pdf_bytes(*pages, encrypted=False):
    """Make a literal ASCII text or blank PDF with no downloaded fixtures."""
    writer = PdfWriter()
    for lines in pages:
        page = writer.add_blank_page(width=612, height=800)
        if not lines:
            continue
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F0"): font})}
        )
        stream = DecodedStreamObject()
        text = (
            "BT /F0 12 Tf 16 TL 60 730 Td " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
        )
        stream.set_data(text.encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    if encrypted:
        writer.encrypt("sample")
    result = BytesIO()
    writer.write(result)
    return result.getvalue()


class PrepareResearchTests(unittest.TestCase):
    def assert_contract(self, result):
        json.dumps(result, allow_nan=False)
        self.assertNotIn("privacy", result)
        self.assertNotIn("approved", result)
        self.assertEqual(len(result["normalized_sha256"]), 64)
        self.assertEqual(
            result["word_count"],
            sum(len(WORD_RE.findall(p["text"])) for p in result["paragraphs"] if not p["excluded"]),
        )
        chapters = {s["id"]: s["chapter_type"] for s in result["sections"]}
        for p in result["paragraphs"]:
            self.assertTrue(
                {
                    "id",
                    "chapter_id",
                    "section_id",
                    "text",
                    "original",
                    "kind",
                    "excluded",
                    "neural",
                    "short_paragraph",
                    "reason",
                    "is_caption",
                    "is_measurement",
                }
                <= p.keys()
            )
            self.assertIsNone(p["neural"])
            self.assertEqual(chapters[p["section_id"]], p["chapter_type"])

    def test_docx_preserves_v2_narrative_and_hierarchy(self):
        doc = Document()
        doc.add_heading("Rozdział III. Wyniki badań", level=1)
        doc.add_heading("3.1. Pierwsza próba", level=2)
        doc.add_paragraph("W tych badaniach zestawiono próby i wyniki oraz wartości 10 g i 20 g.")
        doc.add_paragraph("Tabela 1. Próby", style="Caption")
        doc.add_table(rows=1, cols=1).cell(0, 0).text = "a@example.org"
        doc.add_heading("3.2. Dyskusja", level=2)
        doc.add_paragraph("Przykładowy opis.")
        doc.add_heading("3.3. Druga próba", level=2)
        doc.add_paragraph("Porównanie wyników.")
        doc.add_heading("Rozdział IV. Zakończenie", level=1)
        doc.add_paragraph("Podsumowanie.")
        out = BytesIO()
        doc.save(out)
        data = prepare(out.getvalue(), ".DOCX")
        self.assert_contract(data)
        self.assertEqual(data["pii_counts"], {"email": 1})
        self.assertEqual(data["language_guess"], "pl")
        self.assertEqual(data["info"]["tables"], 1)
        self.assertEqual(
            [p["chapter_type"] for p in data["paragraphs"] if not p["excluded"]],
            ["results", "discussion", "results", "conclusions"],
        )
        original = extract_v2.extract(out.getvalue(), ".docx")[1]
        self.assertEqual(
            [dict(p, chapter_type=None) for p in data["paragraphs"]],
            [dict(p, chapter_type=None) for p in original],
        )

    def test_markdown_classification(self):
        titles = [
            "Streszczenie",
            "Wprowadzenie",
            "Przegląd literatury",
            "Cel i zakres pracy",
            "Materiały i metody",
            "Wyniki",
            "Podsumowanie i dyskusja",
            "Wnioski",
            "Bibliografia",
        ]
        text = "\n\n".join(
            f"# {title}\n\nProgramowanie komputerów oraz algorytmy." for title in titles
        )
        res = prepare(text.encode(), ".md")
        self.assert_contract(res)
        self.assertEqual(
            [s["chapter_type"] for s in res["sections"]],
            [
                "abstract",
                "introduction",
                "literature",
                "aim",
                "methods",
                "results",
                "discussion",
                "conclusions",
                "other",
            ],
        )
        self.assertEqual(res["discipline_guess"], "computing")
        self.assertTrue(res["paragraphs"][-1]["excluded"])

    def test_txt_preserves_literal_symbols_and_ignores_apparatus(self):
        sample = (
            "Praca magisterska\nAutor: Osoba Testowa\n\n1. Wyniki badań\n"
            "Wyniki są poprawne.\n\n1.1 Druga seria\nWartości: x < 5, y > 2.\n\n"
            "Bibliografia\nŹródło danych."
        )
        res = prepare(sample.encode("utf-8-sig"), "txt")
        self.assert_contract(res)
        main = [p for p in res["paragraphs"] if not p["excluded"]]
        self.assertEqual(
            [p["text"] for p in main], ["Wyniki są poprawne.", "Wartości: x < 5, y > 2."]
        )
        self.assertEqual([p["chapter_type"] for p in main], ["results", "results"])
        self.assertIn("pii_detected", res["quality_flags"])
        self.assertEqual(
            prepare("WYNIKI są poprawne.\nWartości x 5 y 2".encode(), ".txt")["normalized_sha256"],
            res["normalized_sha256"],
        )

    def test_personal_data_masking_is_only_a_hint(self):
        sample = (
            "PESEL: 99999999999, Nr albumu: 12345, e@example.org, +48 000 000 000, "
            "NIP 111-111-11-11, REGON 000000000, PL00 1111 2222 3333 4444 5555 6666, "
            "0000-0000-0000-0000"
        )
        report = prepare(sample.encode(), "txt")
        self.assertEqual(
            set(report["pii_counts"]),
            {"pesel", "album", "email", "phone", "nip", "regon", "iban", "orcid"},
        )
        self.assertNotIn("1111", pseudonymize(sample))
        self.assertNotIn("@", pseudonymize(sample))
        self.assertNotIn("cleared", str(report))

    def test_pdf_repeated_headers_and_wrapping(self):
        data = pdf_bytes(
            *[
                [
                    "Repeated header",
                    "Results" if n == 1 else "Example",
                    "Some engineering text and many words for this research.",
                    "A sentence on environ-",
                    "mental changes with associated data and observations from the study.",
                    str(n),
                ]
                for n in range(1, 4)
            ]
        )
        res = prepare(data, ".pdf")
        self.assert_contract(res)
        self.assertEqual(res["info"]["pages"], 3)
        self.assertGreaterEqual(res["info"]["removed_margins"], 6)
        self.assertIn("pdf_layout", res["quality_flags"])
        self.assertEqual(res["language_guess"], "en")
        self.assertNotIn("Repeated header", str(res))
        self.assertIn("environmental changes", res["paragraphs"][0]["text"])
        self.assertEqual(res["paragraphs"][0]["chapter_type"], "results")

    def test_pdf_scan_and_encryption(self):
        scan = prepare(pdf_bytes(None), ".pdf")
        self.assertEqual(scan["word_count"], 0)
        self.assertTrue({"no_narrative", "likely_scan"} <= set(scan["quality_flags"]))
        with self.assertRaisesRegex(ValueError, "Zaszyfrowany"):
            prepare(pdf_bytes(None, encrypted=True), ".pdf")

    def test_invalid_or_oversized_input(self):
        for suffix, data in [
            (".docx", b"Not a ZIP"),
            (".rtf", b"fake"),
            (".txt", b"\x00"),
            (".md", b"\xff"),
            (".pdf", b"%PDF-not valid"),
            (".docx", b""),
        ]:
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                prepare(data, suffix)
        with patch("jsa.research.prepare.MAX_BYTES", 1), self.assertRaises(ValueError):
            prepare(b"abc", ".txt")
        with patch("jsa.research.prepare.MAX_CHARS", 1), self.assertRaises(ValueError):
            prepare(b"abc", ".txt")
        raw = BytesIO()
        with ZipFile(raw, "w") as archive:
            archive.writestr("word/document.xml", b"<!DOCTYPE doc><doc/>")
            archive.writestr("[Content_Types].xml", b"")
        with self.assertRaisesRegex(ValueError, "DTD"):
            prepare(raw.getvalue(), ".docx")

    def test_decoded_markdown_identifiers_and_complete_sentences(self):
        data = prepare(b"# Wstep\n\nE-mail: a&#64;example.org", ".md")
        self.assertEqual(data["pii_counts"], {"email": 1})
        text = (
            "1 Wstęp\nAutor prezentuje opis wyników.\n\nBibliografia\n"
            "1. Autor X (2020)\n\nOpis książki oraz wydawcy."
        )
        data = prepare(text.encode(), ".txt")
        self.assertEqual(data["word_count"], 4)
        self.assertEqual(data["paragraphs"][-1]["kind"], "bibliography")

    def test_pdf_bounds_and_safe_errors(self):
        with patch(
            "jsa.research.prepare.subprocess.run", side_effect=ValueError("private content")
        ):
            with self.assertRaises(ValueError) as problem:
                prepare(b"%PDF-1.6", ".pdf")
            self.assertNotIn("private content", str(problem.exception))
        with patch("jsa.research.prepare.MAX_SECTIONS", 2), self.assertRaises(ValueError):
            prepare(b"# A\n# B\n# C", ".md")
        with patch("jsa.research.prepare.MAX_ARCHIVE_BYTES", 10), self.assertRaises(ValueError):
            doc = Document()
            doc.add_paragraph("test")
            output = BytesIO()
            doc.save(output)
            prepare(output.getvalue(), ".docx")
        broken = prepare(("Źródło\n" + "\ufffd" * 30).encode(), ".txt")
        self.assertIn("extraction_garbled", broken["quality_flags"])
        self.assertNotIn("cleared", str(broken))
