import copy
import unittest

from jsa.engine import make_export
from jsa.review import with_review


def row(i, value, section="s", text="Paragraph", **kwargs):
    return {"id": str(i), "section_id": section, "text": text, "word_count": 20,
            "excluded": False, "exclude_reason": None, "short_paragraph": False,
            "is_measurement": False, "neural": {"ppl": value} if value is not None else None,
            "tokens": [], **kwargs}


def document(rows):
    return {"paragraphs": rows, "sections": [{"id": "s", "level": 1, "title": "Secret"}],
            "meta": {}, "source_name": "secret.md"}


class ReviewTests(unittest.TestCase):
    def test_measurement_units(self):
        from jsa.engine import is_measurement_paragraph
        self.assertTrue(is_measurement_paragraph("20 °C, 4,25 mg/L"))
        self.assertTrue(is_measurement_paragraph("8 mL, 15 mmol/l"))
        self.assertFalse(is_measurement_paragraph("20 lat, 2 grupy"))
        self.assertFalse(is_measurement_paragraph("5 mg/L"))
        self.assertFalse(is_measurement_paragraph("18S 28S 7220G"))
        self.assertTrue(is_measurement_paragraph("18 s 25 g"))

    def test_midpoint_ties_and_caption_participates_in_ranking(self):
        data = document([row(i, x, text="Rys. 1 caption" if i == 3 else "Text")
                         for i, x in enumerate([1, 1, 1, 1, 2, 3, 4, 5, 6, 7, 8, 9])])
        original = copy.deepcopy(data)
        result = with_review(data)
        self.assertEqual(data, original)
        self.assertEqual([p['review_series'] for p in result['paragraphs'][:4]], [1, 1, 1, None])
        self.assertTrue(result['paragraphs'][3]['is_caption'])
        self.assertTrue(result['paragraphs'][0]['review_reason'])
        self.assertIn('review_rule', result['meta'])
        # Four tied first scores among six have midpoint 1.5/6; five have 2/6 and are excluded.
        tied = with_review(document([row(i, x) for i, x in enumerate([1]*5 + [2])]))
        self.assertTrue(all(p['review_series'] is None for p in tied['paragraphs']))

    def test_boundaries_gaps_and_series_numbering(self):
        rows = [row(i, 1) for i in range(3)] + [row(3, None)] + [row(i, 1) for i in range(4, 7)]
        rows += [row(i, 1, section='other') for i in range(7, 10)]
        rows += [row(i, i) for i in range(10, 40)]
        out = with_review(document(rows))['paragraphs']
        self.assertEqual([p['review_series'] for p in out[:10]], [1, 1, 1, None, 2, 2, 2, 3, 3, 3])

    def test_caption_breaks_and_old_aggregate_unknown_is_conservative(self):
        rows = [row(i, 1, text='Tabela 1' if i == 3 else 'Text') for i in range(7)]
        rows += [row(i, i) for i in range(7, 30)]
        out = with_review(document(rows))['paragraphs']
        self.assertEqual([p['review_series'] for p in out[:7]], [1, 1, 1, None, 2, 2, 2])
        del rows[3]['text']
        old = with_review(document(rows))
        self.assertFalse(old['paragraphs'][3]['caption_known'])
        self.assertEqual(with_review(old)['paragraphs'][3]['review_series'], None)

    def test_insufficient_uniform_and_unscored(self):
        for values in ([1, 2], [1]*12, [None, None, None]):
            result = with_review(document([row(i, value) for i, value in enumerate(values)]))
            self.assertTrue(all(p['review_series'] is None for p in result['paragraphs']))

    def test_export_parity_and_privacy(self):
        rows = [row(i, i if i > 2 else 1, text='Secret paragraph') for i in range(12)]
        data = document(rows)
        full = make_export(data, 'full', None)
        aggregate = make_export(data, 'aggregate', None)
        for a, b in zip(full['paragraphs'], aggregate['paragraphs']):
            for k in ('review_series', 'review_reason', 'is_caption', 'caption_known', 'paragraph_kind', 'local_ppl_delta'):
                self.assertEqual(a[k], b[k])
            self.assertNotIn('text', b)
            self.assertNotIn('tokens', b)
        self.assertNotIn('secret.md', str(aggregate))
        self.assertNotIn('Secret', str(aggregate))

    def test_kinds_and_immediate_local_neighbors(self):
        rows = [row(0, 10), row(1, 20, is_caption=True), row(2, 40),
                row(3, None), row(4, 8, section='other'), row(5, 12, section='other')]
        rows[2]['is_measurement'] = True
        rows[5]['excluded'] = True
        out = with_review(document(rows))['paragraphs']
        self.assertEqual([p['paragraph_kind'] for p in out],
                         ['prose', 'caption', 'measurement', 'unscored', 'prose', 'excluded'])
        self.assertEqual([p['local_ppl_delta'] for p in out], [-10, -5, 20, None, None, None])


if __name__ == '__main__':
    unittest.main()
