"""Offline checks for the complete eight-column US/GB export."""
import argparse
import csv
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from export_csv import COLUMNS, date_windows, discover_window, normalize, run
from tmdb_client import valid_id


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.movie = {
            'id': 123, 'title': 'Example', 'release_date': '2026-09-30',
            'runtime': 120, 'vote_average': 7.8, 'vote_count': 90,
            'genres': [{'id': 878, 'name': 'Science Fiction'}],
            'origin_country': ['FR'],
            'production_countries': [{'iso_3166_1': 'US'}, {'iso_3166_1': 'FR'}],
            'overview': 'A story, with "quotes".\nA second line: 希望.',
        }
        self.first, self.last = date(2010, 1, 1), date(2026, 9, 30)

    def convert(self, **updates):
        return normalize(dict(self.movie, **updates), self.first, self.last, {'US', 'GB'})

    def test_id_filter(self):
        for value in [None, '', ' ', r'\N', 'null', 0, -1, True, 'tt123']:
            self.assertFalse(valid_id(value))
            self.assertIsNone(self.convert(id=value)[0])
        self.assertTrue(valid_id('123'))

    def test_date_boundaries(self):
        for released, accepted in [('2009-12-31', False), ('2010-01-01', True),
                                   ('2026-09-30', True), ('2026-10-01', False), ('', False)]:
            self.assertEqual(self.convert(release_date=released)[0] is not None, accepted)

    def test_production_country_not_origin(self):
        # Include US co-productions even when the origin country is France.
        self.assertIsNotNone(self.convert()[0])
        self.assertIsNotNone(self.convert(production_countries=[{'iso_3166_1': 'GB'}])[0])
        self.assertIsNone(self.convert(origin_country=['US'], production_countries=[{'iso_3166_1': 'FR'}])[0])

    def test_missing_overview_is_kept(self):
        record, reason = self.convert(overview=None, vote_count=0, vote_average=0)
        self.assertIsNone(reason)
        self.assertEqual(record['overview'], '')
        self.assertIsNone(record['tmdb_rating'])
        self.assertEqual(list(record), COLUMNS)
        self.assertEqual(len(record), 8)

    def test_month_windows(self):
        windows = list(date_windows(self.first, self.last))
        self.assertEqual(len(windows), 201)
        self.assertEqual(windows[0], (date(2026, 9, 1), self.last))
        self.assertEqual(windows[-1], (self.first, date(2010, 1, 31)))

    def test_discovery_splits_instead_of_truncating(self):
        client = Mock()
        client.get.side_effect = [
            {'total_pages': 501, 'total_results': 10001, 'results': []},
            {'total_pages': 1, 'total_results': 1, 'results': [{'id': 1}]},
            {'total_pages': 1, 'total_results': 1, 'results': [{'id': 2}]},
        ]
        self.assertEqual(discover_window(client, date(2026, 1, 1), date(2026, 1, 2)),
                         [{'id': 1}, {'id': 2}])
        self.assertNotIn('with_origin_country', client.get.call_args.kwargs)

    def test_full_export_and_csv_text_round_trip(self):
        movie = self.movie

        class FakeClient:
            def get(self, endpoint, **params):
                if endpoint == 'discover/movie':
                    return {'total_pages': 1, 'total_results': 4,
                            'results': [{'id': 123}, {'id': 123}, {'id': 124}, {'id': None}]}
                if endpoint == 'movie/123':
                    return movie
                if endpoint == 'movie/124':
                    return dict(movie, id=124, production_countries=[{'iso_3166_1': 'GB'}], overview='')
                raise AssertionError(endpoint)

        with tempfile.TemporaryDirectory() as tmp:
            args = argparse.Namespace(cache=Path(tmp)/'cache', output=Path(tmp)/'output',
                start_date=date(2026, 9, 1), end_date=self.last,
                countries=['US', 'GB'], workers=2, refresh=False)
            with patch('export_csv.Client', return_value=FakeClient()), patch('export_csv.load_token', return_value='test'):
                target = run(args)
            with target.open(encoding='utf-8-sig', newline='') as stream:
                reader = csv.DictReader(stream)
                self.assertEqual(reader.fieldnames, COLUMNS)
                rows = list(reader)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]['overview'], movie['overview'])
            self.assertEqual(rows[1]['overview'], '')
            report = json.loads(target.with_suffix('.quality.json').read_text())
            self.assertTrue(report['complete'])
            self.assertIsNone(report['row_limit'])
            self.assertEqual(report['movies_without_overview'], 1)
            self.assertEqual(report['rejected']['invalid_discovery_id'], 1)
            self.assertTrue(target.with_suffix('.countries.json').exists())


if __name__ == '__main__':
    unittest.main()
