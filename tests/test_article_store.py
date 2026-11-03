"""Vérifications du cache, des migrations et des scores versionnés (sans réseau)."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from article_store import ArticleStore
from veille_ui import Application

PROFILE = '# A\nQuantum cryptography\n## 1\nWhich observations certify quantum security?\n'

ARTICLE = dict(arxiv_id="2609.40351", date="2026-09-25", authors=["Alice"],
               title="Quantum cryptography", abstract="A security proof.", categories=["quant-ph"])


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "articles.sqlite3"
        self.prompts = self.root / "prompts"
        self.prompts.mkdir()
        self.profile = self.prompts / "test.md"
        self.profile.write_text(PROFILE, encoding="utf-8")
        self.store = ArticleStore(self.db)
        self.store.add_articles([ARTICLE])
        self.version = self.store.register_project(self.profile)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_scite_refresh_persists_without_refetching_metadata_or_changing_scores(self):
        self.store.save_scores(self.version, [dict(arxiv_id=ARTICLE['arxiv_id'], score=80)])
        self.store.save_scites([dict(arxiv_id=ARTICLE['arxiv_id'], scites=7,
                                    scites_fetched_at='2026-10-12T12:00:00+00:00')])
        self.store.save_scites([dict(arxiv_id=ARTICLE['arxiv_id'], scites=6,
                                    scites_fetched_at='2026-10-16T12:00:00+00:00')])
        # Counts may decrease; newer observations win, rather than the maximum count.
        self.store.save_scites([dict(arxiv_id=ARTICLE['arxiv_id'], scites=99,
                                    scites_fetched_at='2026-10-10T12:00:00+00:00')])
        fetch = unittest.mock.Mock(side_effect=AssertionError('Metadata was already cached'))
        cached = self.store.cached_fetch([ARTICLE['arxiv_id']], fetch)[ARTICLE['arxiv_id']]
        self.assertEqual(cached['scites'], 6)
        self.assertEqual(cached['scites_fetched_at'], '2026-10-16T12:00:00+00:00')
        snapshot = Application(self.db, self.prompts).snapshot()['articles'][0]
        self.assertEqual(snapshot['scites'], 6)
        self.assertEqual(snapshot['scores']['test'], 80)
        other = ArticleStore(self.db)
        try:
            self.assertEqual(other.get(ARTICLE['arxiv_id'])['scites'], 6)
        finally:
            other.close()

    def test_three_fields_persist_and_usage_is_counted_once(self):
        self.store.save_evaluations(ARTICLE["arxiv_id"], {
            "model": "offline", "input_tokens": 321,
            "evaluations": [dict(version=self.version, score=80, confidence=.8, context=.9, probabilities={3: .8, 4: .2})]})
        other = ArticleStore(self.db)
        article = other.all_articles(self.version)[0]
        self.assertEqual((article["score"], article["confidence"], article["context"]), (80, .8, .9))
        self.assertEqual(other.connection.execute("SELECT sum(input_tokens) FROM model_requests").fetchone()[0], 321)
        other.close()

    def test_old_scores_are_incomplete_not_fabricated(self):
        self.store.save_scores(self.version, [dict(arxiv_id=ARTICLE["arxiv_id"], score=80)])
        article = self.store.all_articles(self.version, pending=True)[0]
        self.assertEqual(article["score"], 80)
        self.assertIsNone(article["confidence"])
        self.assertIsNone(article["context"])

    def test_snapshot_exposes_scores_without_priority_or_threshold(self):
        self.store.save_evaluations(ARTICLE["arxiv_id"], {
            "model": "offline", "input_tokens": 321,
            "evaluations": [dict(version=self.version, score=80, confidence=.1, context=.1,
                                  probabilities={3: .8, 4: .2})]})
        snapshot = Application(self.db, self.prompts).snapshot()
        self.assertNotIn("priority", snapshot["articles"][0]["evaluations"]["test"])
        self.assertNotIn("threshold", snapshot["profiles"][0])

    def test_review_does_not_send_and_confirmation_uses_frozen_profile(self):
        app = Application(self.db, self.prompts)
        with patch("veille_ui.readiness", return_value=None), patch("veille_ui.threading.Thread") as thread:
            review = app.prepare({"persons": ["test"], "ids": [ARTICLE["arxiv_id"]]})
            thread.assert_not_called()
            self.profile.write_text("Changed after review", encoding="utf-8")
            app.start({"review_id": review["review_id"]})
            frozen = thread.call_args.kwargs["args"][1][0]
            self.assertEqual(frozen["version"], self.version)
            self.assertEqual(frozen["description"], PROFILE)
            thread.return_value.start.assert_called_once()
            with self.assertRaises(ValueError):
                app.start({"review_id": review["review_id"]})

    def test_invalid_evaluation_never_saves_request(self):
        with self.assertRaises(ValueError):
            self.store.save_evaluations(ARTICLE["arxiv_id"], {"model": "offline", "input_tokens": 100,
                "evaluations": [dict(version=self.version, score=80, confidence=.9, context=float("nan"), probabilities={})]})
        self.assertEqual(self.store.connection.execute("SELECT count(*) FROM model_requests").fetchone()[0], 0)

    def test_cache_does_not_fetch_known_ids(self):
        def forbidden(ids):
            self.fail("Un article connu ne doit pas rappeler arXiv.")
        self.assertEqual(self.store.cached_fetch(["2609.40351v2"], forbidden)["2609.40351"]["title"], ARTICLE["title"])

    def test_zero_is_evaluated_and_new_description_is_pending(self):
        self.store.save_evaluations(ARTICLE["arxiv_id"], {
            "model": "offline", "input_tokens": 123,
            "evaluations": [dict(version=self.version, score=0, confidence=.9, context=.95, probabilities={0: 1})]})
        self.assertEqual(self.store.all_articles(self.version, pending=True), [])
        self.profile.write_text("Bell inequalities", encoding="utf-8")
        new = self.store.register_project(self.profile)
        self.assertNotEqual(new, self.version)
        self.assertEqual(len(self.store.all_articles(new, pending=True)), 1)
        self.assertEqual(self.store.all_articles(self.version)[0]["score"], 0)

    def test_scores_validation_is_atomic(self):
        for invalid in (-1, 101, True, float("nan")):
            with self.assertRaises(ValueError):
                self.store.save_scores(self.version, [dict(arxiv_id=ARTICLE["arxiv_id"], score=90),
                    dict(arxiv_id=ARTICLE["arxiv_id"], score=invalid)])
            self.assertIsNone(self.store.all_articles(self.version)[0]["score"])

    def test_snapshot_has_current_scores_and_old_history(self):
        self.store.save_scores(self.version, [dict(arxiv_id=ARTICLE["arxiv_id"], score=80)])
        snapshot = Application(self.db, self.prompts).snapshot()
        self.assertEqual(snapshot["articles"][0]["scores"], {"test": 80})
        self.assertNotIn("threshold", snapshot["profiles"][0])
        self.profile.write_text("# A\nDifferent research\n## 1\nWhich Bell inequalities are useful?\n", encoding="utf-8")
        self.store.register_project(self.profile)
        snapshot = Application(self.db, self.prompts).snapshot()
        self.assertEqual(snapshot["articles"][0]["scores"], {"test": 80})
        self.assertTrue(snapshot["articles"][0]["evaluations"]["test"]["outdated"])
        self.assertEqual(snapshot["articles"][0]["history"][0]["score"], 80)

    def test_migration_from_legacy_scale_once(self):
        # Recrée le schéma historique avec une vraie évaluation à migrer.
        with self.store.connection:
            self.store.connection.execute("DROP TABLE evaluations")
            self.store.connection.execute("""CREATE TABLE evaluations (
                arxiv_id TEXT, project_version TEXT, score REAL CHECK(score >= 0 AND score <= 1),
                evaluated_at TEXT, PRIMARY KEY(arxiv_id, project_version))""")
            self.store.connection.execute("INSERT INTO evaluations VALUES (?, ?, ?, ?)",
                (ARTICLE["arxiv_id"], self.version, .8, "2026-10-01"))
        migrated = ArticleStore(self.db)
        self.assertEqual(migrated.all_articles(self.version)[0]["score"], 80)
        migrated.close()
        reopened = ArticleStore(self.db)
        self.assertEqual(reopened.all_articles(self.version)[0]["score"], 80)
        reopened.close()


if __name__ == "__main__":
    unittest.main()
