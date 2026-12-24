import unittest
from jsa.parser import parse_markdown_thesis

class MarkdownInlineTests(unittest.TestCase):
    def test_inline_values_and_nonprose(self):
        doc = '''# Test `Cloud Run`

Wartość `706,41 s` kosztuje `0,321784 USD` w `europe-central2` i `agent: false`.
Kod `$100` pozostaje. Wzór $x+1$ pomijamy. ![opis](wykres.png)

```python
sekret_bloku
```
'''
        sections, rows = parse_markdown_thesis(doc, 1)
        self.assertEqual(sections[0]['title'], 'Test Cloud Run')
        text = rows[0]['text']
        for value in ('706,41 s', '0,321784 USD', 'europe-central2', 'agent: false', '$100'):
            self.assertIn(value, text)
        self.assertNotIn('x+1', text)
        self.assertNotIn('opis', text)
        self.assertEqual(rows[1]['exclude_reason'], 'kod')
        self.assertNotIn('sekret_bloku', rows[1]['text'])

    def test_inline_text_can_reach_minimum(self):
        _, rows = parse_markdown_thesis('Dwa `słowa`.', 2)
        self.assertEqual(rows[0]['word_count'], 2)
        self.assertFalse(rows[0]['short_paragraph'])

class GoogleExportHeadingTests(unittest.TestCase):
    def test_numbered_anchored_heading_and_regular_list_heading(self):
        doc = '''# Rozdział {#rozdzial}

1. ## **Podrozdział** {#podrozdzial}

Tekst po nagłówku ma pięć słów.

1. ## Nagłówek wewnątrz zwykłej listy

   Tekst listy pozostaje wykluczony.
'''
        sections, rows = parse_markdown_thesis(doc, 1)
        self.assertEqual([s['title'] for s in sections], ['Rozdział', 'Podrozdział'])
        self.assertEqual(sections[1]['level'], 2)
        self.assertFalse(rows[0]['excluded'])
        self.assertEqual(rows[0]['section_id'], sections[1]['id'])
        self.assertEqual(rows[1]['exclude_reason'], 'lista')
        self.assertEqual(rows[2]['exclude_reason'], 'lista')

    def test_empty_export_headings_do_not_split_sections(self):
        sections, rows = parse_markdown_thesis("# Pierwszy\n\nTekst.\n\n# {#heading}\n\nDalszy tekst.\n\n# \n\nKoniec.", 1)
        self.assertEqual([s["title"] for s in sections], ["Pierwszy"])
        self.assertEqual(len({p["section_id"] for p in rows}), 1)

    def test_odwolania_only_excluded_for_numbered_references(self):
        md = "# Odwołania {#odwolania}\n\n1\\. Autor, pozycja.\n\n2\\. Autor, pozycja.\n\n3\\. Autor, pozycja.\n\n# Kolejny\n\nTekst."
        sections, rows = parse_markdown_thesis(md, 1)
        self.assertEqual(sections[0]["type"], "bibliografia")
        self.assertTrue(all(p["exclude_reason"] == "bibliografia" for p in rows[:3]))
        self.assertFalse(rows[-1]["excluded"])
        sections, rows = parse_markdown_thesis("# Odwołania\n\nZwykły tekst.", 1)
        self.assertFalse(rows[0]["excluded"])
