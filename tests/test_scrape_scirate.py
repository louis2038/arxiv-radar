"""Tests hors réseau avec HTML synthétique basé sur les vues publiques de SciRate."""
from datetime import date
import unittest
from unittest.mock import Mock, patch
from tempfile import TemporaryDirectory
from pathlib import Path
import json
from contextlib import ExitStack
from types import ModuleType
import argparse
import io
from contextlib import redirect_stderr

from scrape_scirate import (ScrapeError, collect, parse_listing, parse_arxiv_feed,
                            enrich, arxiv_id, manual_entries, ArxivClient, main,
                            SeleniumBaseFetcher, build_parser, category_arg)


def paper(uid="2610.00001", count=1, authors='<a>Alice Example,</a><a>Bob Example</a>'):
    return f'''<li class="paper tex2jax"><div class="title"><a href="/arxiv/{uid}">Quantum &amp; keys</a></div>
    <div class="authors">{authors}</div><div class="uid">Oct 05 2026 <a>quant-ph</a> arXiv:{uid}v1</div>
    <div data-paper-uid="{uid}"><div class="scites-count"><a><button class="count">{count}</button></a></div></div>
    <div class="abstract">A full abstract with $x &lt; y$.</div></li>'''


def listing(content, following=""):
    return f'<div id="feed-page"><div class="paperlist"><ul class="papers">{content}</ul></div>{following}</div>'


class ScraperTests(unittest.TestCase):
    def test_fresh_scites_override_cached_counts_but_manual_keeps_cached_observation(self):
        uid = '2610.00001'
        cached = {uid: dict(arxiv_id=uid, title='Example',
                           scites=4, scites_fetched_at='2026-10-10T12:00:00+00:00')}
        selected = [dict(arxiv_id=uid, scites=9, matched_categories=['quant-ph'],
                         scites_fetched_at='2026-10-16T12:00:00+00:00')]
        result = enrich(selected, [], lambda ids: cached)[0]
        self.assertEqual((result['scites'], result['scites_fetched_at']),
                         (9, '2026-10-16T12:00:00+00:00'))
        result = enrich([], [uid], lambda ids: cached)[0]
        self.assertEqual((result['scites'], result['scites_fetched_at']),
                         (4, '2026-10-10T12:00:00+00:00'))

    def test_launcher_presets_are_overridden_by_python_arguments(self):
        args = build_parser().parse_args([
            "--range", "7", "--alpha", "3", "--manual-file", "articles_manuels.txt",
            "--range", "5", "--alpha", "5", "--categories", "quant-ph", "cs.CR",
        ])
        self.assertEqual(args.days, 5)
        self.assertEqual(args.min_scites, 5)
        self.assertEqual(args.category_options, ["quant-ph", "cs.CR"])

    def test_categories_support_subcategories_urls_and_repeated_options(self):
        args = build_parser().parse_args([
            "--categories", "quant-ph", "physics.optics", "math-ph", "math.OC",
            "--categories", "https://scirate.com/arxiv/cs.CR?range=5", "astro-ph.CO",
        ])
        self.assertEqual(args.category_options,
                         ["quant-ph", "physics.optics", "math-ph", "math.OC", "cs.CR", "astro-ph.CO"])
        for invalid in ["5", "quant ph", "../quant-ph", "cs."]:
            with self.subTest(invalid=invalid), self.assertRaises(argparse.ArgumentTypeError):
                category_arg(invalid)

    def test_missing_option_dashes_explain_range_syntax(self):
        error = io.StringIO()
        with redirect_stderr(error), self.assertRaises(SystemExit) as raised:
            build_parser().parse_args(["range", "5", "--alpha", "5", "--categories", "quant-ph"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("use --range 5, not range 5", error.getvalue())

    def test_seleniumbase_waits_and_reuses_session_for_pagination(self):
        module = ModuleType("seleniumbase")
        module.sb_cdp = Mock()
        browser = module.sb_cdp.Chrome.return_value
        browser.get_page_source.side_effect = [
            '<title>Just a moment...</title>',
            listing(paper(), '<div class="pagination"><a class="next_page" href="?page=2">Next</a></div>'),
            listing(paper("2610.00002", 3)),
        ]
        with patch.dict("sys.modules", {"seleniumbase": module}), patch("scrape_scirate.time.sleep"):
            with ExitStack() as stack:
                fetcher = SeleniumBaseFetcher(stack, binary="/example/brave")
                rows = collect(fetcher.get, ["quant-ph"])
            self.assertEqual(len(rows), 2)
            self.assertEqual(browser.goto.call_count, 2)
            module.sb_cdp.Chrome.assert_called_once()
            browser.quit.assert_called_once()

    def test_seleniumbase_timeout_closes_browser(self):
        module = ModuleType("seleniumbase")
        module.sb_cdp = Mock()
        browser = module.sb_cdp.Chrome.return_value
        browser.get_page_source.return_value = '<title>Just a moment...</title>'
        with patch.dict("sys.modules", {"seleniumbase": module}), patch("scrape_scirate.time.sleep"):
            with self.assertRaises(ScrapeError), ExitStack() as stack:
                SeleniumBaseFetcher(stack, binary="/example/brave", wait=0).get("https://scirate.com/arxiv/quant-ph")
            browser.quit.assert_called_once()

    def test_threshold_and_metadata(self):
        rows, next_url = parse_listing(listing(paper("2610.00002", 1) + paper(count=0)), "https://scirate.com/arxiv/quant-ph")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], {"arxiv_id": "2610.00002", "scites": 1})
        self.assertIsNone(next_url)

    def test_stops_below_threshold_but_continues_other_categories(self):
        for threshold, counts in ((1, [3, 1, 0]), (3, [5, 3, 2])):
            with self.subTest(threshold=threshold):
                html = listing("".join(paper(f"2610.{i:05}", count) for i, count in enumerate(counts)),
                    '<div class="pagination"><a class="next_page" href="?page=2">Next</a></div>')
                fetch = Mock(return_value=html)
                rows = collect(fetch, ["quant-ph", "cs.CR"], min_scites=threshold)
                self.assertEqual(fetch.call_count, 2)  # Une page par catégorie.
                self.assertEqual(len(rows), 2)
                self.assertEqual(rows[0]["matched_categories"], ["cs.CR", "quant-ph"])

    def test_threshold_zero_keeps_zero_scites_and_pagination(self):
        html = listing(paper(count=0), '<div class="pagination"><a class="next_page" href="?page=2">Next</a></div>')
        rows, following = parse_listing(html, "https://scirate.com/arxiv/quant-ph", 0)
        self.assertEqual(len(rows), 1)
        self.assertIsNotNone(following)

    def test_pagination_and_cross_category_duplicates(self):
        calls = []
        def fetch(url):
            calls.append(url)
            if "page=2" in url:
                return listing(paper("2610.00002", 2))
            if "/cs.CR?" in url:
                return listing(paper(count=3))
            return listing(paper(), '<div class="pagination"><a class="next_page" href="?range=7&amp;page=2">Next</a></div>')
        rows = collect(fetch, ["quant-ph", "cs.CR"])
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["matched_categories"], ["cs.CR", "quant-ph"])
        self.assertEqual(rows[0]["scites"], 3)
        self.assertNotIn("_authors_truncated", rows[0])

    def test_selection_needs_only_id_and_scites(self):
        html = listing('<li class="paper"><div data-paper-uid="2610.00001"></div><div class="scites-count"><button class="count">3</button></div></li>')
        self.assertEqual(len(parse_listing(html, "https://scirate.com/arxiv/quant-ph", 3)[0]), 1)
        self.assertEqual(len(parse_listing(html, "https://scirate.com/arxiv/quant-ph", 4)[0]), 0)

    def test_explicit_empty_page(self):
        self.assertEqual(parse_listing(listing('<p>No papers found!</p>'), "https://scirate.com/arxiv/quant-ph"), ([], None))

    def test_blocked_or_changed_pages_fail(self):
        for html in ('<title>Just a moment...</title>', '<html>Error</html>', listing(paper(count="?"))):
            with self.subTest(html=html), self.assertRaises(ScrapeError):
                parse_listing(html, "https://scirate.com/arxiv/quant-ph")

    def test_pagination_loop_fails(self):
        html = listing(paper(), '<div class="pagination"><a class="next_page" href="?range=7">Next</a></div>')
        with self.assertRaises(ScrapeError):
            collect(lambda url: html, ["quant-ph"])


def feed(ids):
    entries = "".join(f"""<entry><id>http://arxiv.org/abs/{uid}v2</id>
        <title> Title from API </title><summary> Full abstract from API. </summary>
        <author><name>Alice</name></author><author><name>Bob</name></author>
        <published>2026-10-01T12:00:00Z</published><updated>2026-10-05T12:00:00Z</updated>
        <category term="quant-ph"/><arxiv:doi>10.1234/example</arxiv:doi></entry>""" for uid in ids)
    return f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">{entries}</feed>'


class ArxivTests(unittest.TestCase):
    def test_metadata_from_atom(self):
        article = parse_arxiv_feed(feed(["2610.00001"]))["2610.00001"]
        self.assertEqual(article["title"], "Title from API")
        self.assertEqual(article["authors"], ["Alice", "Bob"])
        self.assertEqual(article["abstract"], "Full abstract from API.")
        self.assertEqual(article["date"], "2026-10-01")
        self.assertEqual(article["updated"], "2026-10-05T12:00:00Z")
        self.assertEqual(article["doi"], "10.1234/example")

    def test_manual_union_and_latest_version(self):
        selected = [{"arxiv_id": "2610.00001", "scites": 5, "matched_categories": ["quant-ph"]}]
        fetch = Mock(side_effect=lambda ids: parse_arxiv_feed(feed(reversed(ids))))
        rows = enrich(selected, ["https://arxiv.org/pdf/2610.00001v1.pdf", "arXiv:2610.00002"], fetch)
        fetch.assert_called_once_with(["2610.00001", "2610.00002"])
        self.assertEqual(rows[0]["selected_by"], ["scirate", "manual"])
        self.assertEqual(rows[0]["scites"], 5)
        self.assertIsNone(rows[1]["scites"])
        self.assertEqual(rows[1]["selected_by"], ["manual"])
        self.assertEqual(rows[1]["matched_categories"], [])

    def test_ids_and_manual_file(self):
        self.assertEqual(arxiv_id("https://arxiv.org/abs/quant-ph/9901001v2"), "quant-ph/9901001")
        with self.assertRaises(ValueError):
            arxiv_id("https://example.org/abs/2610.00001")
        with TemporaryDirectory() as folder:
            path = Path(folder) / "manual.txt"
            path.write_text("# Liste\n2610.00001\n\nhttps://arxiv.org/abs/2610.00002 # commentaire\n")
            self.assertEqual(manual_entries(["2610.00001v2"], path), ["2610.00001", "2610.00002"])

    def test_api_errors_and_missing_metadata(self):
        for xml in ('<html/>', 'invalid', '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Error</title><summary>Bad ID</summary></entry></feed>'):
            with self.subTest(xml=xml), self.assertRaises(ScrapeError):
                parse_arxiv_feed(xml)
        session = Mock()
        session.get.return_value.content = feed([]).encode()
        with self.assertRaises(ScrapeError):
            ArxivClient(session).fetch(["2610.00001"])

    @patch("scrape_scirate.time.sleep")
    def test_api_batches_and_delay(self, sleep):
        session = Mock()
        session.get.side_effect = lambda url, params, timeout: Mock(content=feed(params["id_list"].split(",")).encode())
        ids = [f"2610.{i:05}" for i in range(51)]
        rows = ArxivClient(session).fetch(ids)
        self.assertEqual(len(rows), 51)
        self.assertEqual(session.get.call_count, 2)
        self.assertEqual(session.get.call_args_list[0].kwargs["params"]["max_results"], 50)
        sleep.assert_called_once()
        self.assertGreater(sleep.call_args.args[0], 2)

    def test_manual_only_cli_and_failed_export_preservation(self):
        with TemporaryDirectory() as folder:
            output = Path(folder) / "articles.json"
            argv = ["scrape_scirate.py", "--manual-only", "--add", "2610.00001", "--output", str(output), "--db", str(Path(folder) / "test.sqlite3")]
            with patch("sys.argv", argv), patch("scrape_scirate.Fetcher") as scirate, patch("scrape_scirate.SeleniumBaseFetcher") as selenium, patch.object(ArxivClient, "fetch", return_value=parse_arxiv_feed(feed(["2610.00001"]))):
                self.assertEqual(main(), 0)
                scirate.assert_not_called()
                selenium.assert_not_called()
            data = json.loads(output.read_text())
            self.assertEqual(data["articles"][0]["selected_by"], ["manual"])
            self.assertIsNone(data["articles"][0]["scites"])
            self.assertEqual(data["categories"], [])
            original = output.read_text()
            argv[3] = "2610.00002"
            with patch("sys.argv", argv), patch.object(ArxivClient, "fetch", side_effect=ScrapeError("API unavailable")):
                self.assertEqual(main(), 1)
            self.assertEqual(output.read_text(), original)


if __name__ == "__main__":
    unittest.main()
