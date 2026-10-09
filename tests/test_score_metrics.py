import unittest

from score_metrics import summarize, qualifies_for_review


class MetricTests(unittest.TestCase):
    def test_certain_level_has_zero_spread(self):
        result = summarize(75, {3: 1})
        self.assertEqual((result['mean'], result['uncertainty'], result['lower']), (75, 0, 75))

    def test_bimodal_distribution_has_same_mean_but_large_spread(self):
        precise = summarize(50, {2: 1})
        uncertain = summarize(50, {0: .5, 4: .5})
        self.assertEqual(precise['mean'], uncertain['mean'])
        self.assertEqual((uncertain['uncertainty'], uncertain['lower'], uncertain['upper']), (50, 0, 100))

    def test_expected_spread_and_lower_bound(self):
        result = summarize(80, {3: .8, 4: .2})
        self.assertAlmostEqual(result['mean'], 80)
        self.assertAlmostEqual(result['uncertainty'], 10)
        self.assertAlmostEqual(result['lower'], 70)
        self.assertAlmostEqual(result['raw_score'], 3.2)
        self.assertFalse(result['lower'] > 75)

    def test_missing_distribution_keeps_uncertainty_unknown(self):
        result = summarize(80, None)
        self.assertIsNone(result['lower'])
        self.assertIsNone(result['uncertainty'])

    def test_invalid_probabilities_are_rejected(self):
        for probabilities in ({0: .3}, {0: 0}, {0: .5, 1: .4},
                              {5: 1}, {0: float('nan')}, {0: True}):
            with self.assertRaises(ValueError):
                summarize(80, probabilities)

    def test_rounded_distribution_is_normalized_without_changing_raw_values(self):
        for probabilities in ({0: .13, 1: .13, 2: .13, 3: .30, 4: .30},
                              {0: .13, 1: .13, 2: .13, 3: .31, 4: .31}):
            with self.subTest(probabilities=probabilities):
                original = probabilities.copy()
                total = sum(probabilities.values())
                mean = sum(i * 25 * p / total for i, p in probabilities.items())
                variance = sum(p / total * (i * 25 - mean) ** 2
                               for i, p in probabilities.items())
                result = summarize(60, probabilities)
                self.assertAlmostEqual(result['mean'], mean)
                self.assertAlmostEqual(result['uncertainty'] ** 2, variance)
                self.assertEqual(probabilities, original)
                self.assertEqual(result['raw_score'], 2.4)

    def test_review_uses_upper_bound_and_includes_equality(self):
        result = summarize(80, {3: .8, 4: .2})
        self.assertTrue(qualifies_for_review(result, 90))
        self.assertFalse(qualifies_for_review(result, 90.01))

    def test_unknown_uncertainty_is_not_guessed(self):
        self.assertFalse(qualifies_for_review(summarize(80, None), 75))


if __name__ == '__main__':
    unittest.main()
