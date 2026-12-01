import unittest
from article_store import ArticleStore
from tests import test_article_store as fixtures
ARTICLE = fixtures.ARTICLE


class PaperListTests(unittest.TestCase):
    setUp = fixtures.StoreTests.setUp
    tearDown = fixtures.StoreTests.tearDown

    def test_membership_is_persistent_idempotent_and_can_span_lists(self):
        ids = [ARTICLE['arxiv_id']]
        first = self.store.edit_list('create', ids, name='Papers to read')['list_id']
        second = self.store.edit_list('create', ids, name='References')['list_id']
        self.assertEqual(self.store.edit_list('add', ids + ids, first)['changed'], 0)
        other = ArticleStore(self.db)
        try:
            self.assertEqual(len(other.paper_lists()), 2)
        finally:
            other.close()
        members = lambda: {row[0] for row in self.store.connection.execute(
            'SELECT list_id FROM paper_list_items WHERE arxiv_id = ?', ids)}
        self.assertEqual(members(), {first, second})
        self.assertEqual(self.store.edit_list('remove', ids, first)['changed'], 1)
        self.assertIsNotNone(self.store.get(ids[0]))
        self.assertEqual(members(), {second})
        self.assertNotIn(first,[l['id'] for l in self.store.paper_lists()])

    def test_invalid_selection_does_not_create_or_partially_fill_a_list(self):
        with self.assertRaises(ValueError):
            self.store.edit_list('create', [ARTICLE['arxiv_id'], '2610.99999'], name='Invalid')
        self.assertEqual(self.store.paper_lists(), [])
        list_id = self.store.edit_list('create', [ARTICLE['arxiv_id']], name='Read')['list_id']
        with self.assertRaises(ValueError):
            self.store.edit_list('remove', [ARTICLE['arxiv_id'], '2610.99999'], list_id)
        self.assertEqual(self.store.paper_lists()[0]['count'], 1)
        with self.assertRaises(ValueError):
            self.store.edit_list('create', [ARTICLE['arxiv_id']], name=' READ ')
        self.assertEqual(len(self.store.paper_lists()), 1)
        with self.assertRaises(ValueError):
            self.store.edit_list('add', [ARTICLE['arxiv_id']], 9999)
