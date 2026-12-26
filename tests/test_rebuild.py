import csv
import unittest
from xml.etree import ElementTree

from evidence import rebuild


class ExhibitTests(unittest.TestCase):
    def setUp(self):
        with (rebuild.HERE / "factorial/trials.csv").open(encoding="utf-8-sig", newline="") as stream:
            self.rows = list(csv.DictReader(stream))

    def test_published_figure(self):
        figure = rebuild.render(rebuild.summarize(reversed(self.rows)))
        ElementTree.fromstring(figure)
        self.assertEqual(figure, (rebuild.HERE / "factorial/deadlines.svg").read_text(encoding="utf8"))

    def test_invalid_blocks(self):
        for rows in (self.rows[:-1], self.rows + self.rows[:1],
                     [dict(self.rows[0], ordinary_acked=66)] + self.rows[1:]):
            with self.assertRaises(ValueError):
                rebuild.summarize(rows)
