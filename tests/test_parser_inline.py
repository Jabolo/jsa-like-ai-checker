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
