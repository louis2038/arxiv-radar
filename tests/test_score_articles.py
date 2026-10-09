"""Contrat du SDK officiel, sans appel réseau et sans consommation de crédits."""
import json
import unittest
from unittest.mock import patch

import httpx2
from typesafe_sdk import TypeSafeClient
from score_articles import evaluate, score_article
from tests import test_article_store as fixtures
ARTICLE = fixtures.ARTICLE


class SDKTests(unittest.TestCase):
    def test_rounded_api_probabilities_are_accepted_and_saved_unchanged(self):
        probabilities = {"0": .13, "1": .13, "2": .13, "3": .30, "4": .30}
        def handle(request):
            return httpx2.Response(200, json={
                "model": "test-model", "usage": {"input_tokens": 123},
                "answers": {
                    "person_0": {"type": "score", "score": 2.52, "confidence": .5,
                                 "legend": {str(i): str(i) for i in range(5)},
                                 "probabilities": probabilities},
                    "context_0": {"type": "noul", "noul": .9},
                }})
        profiles = [dict(name="Alice", version="alice-v1", description="Cryptography")]
        with TypeSafeClient(api_key="offline-test", transport=httpx2.MockTransport(handle)) as client:
            result = score_article(client, ARTICLE, profiles)
        self.assertEqual(result['input_tokens'], 123)
        self.assertEqual(result['evaluations'][0]['score'], 63)
        self.assertEqual(result['evaluations'][0]['probabilities'],
                         {int(k): v for k, v in probabilities.items()})

    def test_one_article_multiple_profiles_and_normalized_scores(self):
        requests = []
        def handle(request):
            body = json.loads(request.content)
            requests.append(body)
            answers = {name: {"type": "score", "score": 3.2, "confidence": .5,
                "legend": {str(i): level for i, level in enumerate(question["criteria"])},
                "probabilities": {"0": 0., "1": 0., "2": 0., "3": .8, "4": .2}}
                for name, question in body["questions"].items() if question["type"] == "score"}
            answers.update({name: {"type": "noul", "noul": .9} for name, question in body["questions"].items() if question["type"] == "noul"})
            return httpx2.Response(200, json={"model": "test-model", "usage": {"input_tokens": 456}, "answers": answers})
        profiles = [dict(name="Alice", version="alice-v1", description="Cryptography"),
                    dict(name="Bob", version="bob-v1", description="Bell inequalities")]
        with TypeSafeClient(api_key="offline-test", transport=httpx2.MockTransport(handle)) as client:
            results = score_article(client, ARTICLE, profiles)
        self.assertEqual([(e["version"], e["score"], e["confidence"], e["context"]) for e in results["evaluations"]],
                         [("alice-v1", 80, .5, .9), ("bob-v1", 80, .5, .9)])
        self.assertEqual(results["input_tokens"], 456)
        self.assertEqual(len(requests), 1)
        self.assertEqual(len(requests[0]["questions"]), 4)
        self.assertEqual(requests[0]["state"]["abstract"], ARTICLE["abstract"])


class EvaluationTests(unittest.TestCase):
    setUp = fixtures.StoreTests.setUp
    tearDown = fixtures.StoreTests.tearDown
    def test_existing_score_skipped_unless_forced(self):
        self.store.save_evaluations(ARTICLE["arxiv_id"], {"model": "offline", "input_tokens": 100,
            "evaluations": [dict(version=self.version, score=0, confidence=.9, context=.95, probabilities={0: 1})]})
        profiles = [dict(name="test", version=self.version, description="Quantum")]
        with patch("score_articles.readiness", return_value=None), patch("typesafe_sdk.TypeSafeClient") as constructor, patch("score_articles.score_article", return_value={"model": "offline", "input_tokens": 200,
                "evaluations": [dict(version=self.version, score=85, confidence=.8, context=.9, probabilities={3: .6, 4: .4})]}) as scoring:
            self.assertEqual(evaluate(self.store, [ARTICLE], profiles), 0)
            scoring.assert_not_called()
            self.assertEqual(evaluate(self.store, [ARTICLE], profiles, force=True), 1)
            scoring.assert_called_once()
        self.assertEqual(self.store.all_articles(self.version)[0]["score"], 85)
        self.assertEqual(self.store.connection.execute("SELECT sum(input_tokens) FROM model_requests").fetchone()[0], 300)


if __name__ == "__main__":
    unittest.main()
