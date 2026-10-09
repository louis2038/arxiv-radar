from datetime import datetime, timezone
import unittest

from scite_metrics import scite_indicator


class SciteMetricTests(unittest.TestCase):
    def test_maturity_is_frozen_at_observation_and_a_hides_fetch_age(self):
        now = datetime(2026, 10, 16, 12, tzinfo=timezone.utc)
        for published, expected in (("2026-10-10", "5 - C-4d"),
                                    ("2026-10-09", "5 - B-4d"),
                                    ("2026-10-05", "5 - B-4d"),
                                    ("2026-10-03", "5 - B-4d"),
                                    ("2026-10-02", "5 - A")):
            with self.subTest(published=published):
                article = dict(date=published, scites=5,
                               scites_fetched_at="2026-10-12T12:00:00+00:00")
                self.assertEqual(scite_indicator(article, now)["label"], expected)

    def test_zero_is_known_and_missing_observations_are_not_fabricated(self):
        self.assertIsNone(scite_indicator(dict(scites=None)))
        self.assertIsNone(scite_indicator(dict(scites=5)))
        now = datetime(2026, 10, 16, 12, tzinfo=timezone.utc)
        article = dict(date="2026-10-16", scites=0,
                       scites_fetched_at="2026-10-16T12:00:00+00:00")
        self.assertEqual(scite_indicator(article, now)["label"], "0 - C-0d")
