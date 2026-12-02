#!/usr/bin/env python3
"""Sélection SciRate (Scites >= alpha), ajouts manuels et métadonnées API arXiv."""

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import time
import xml.etree.ElementTree as ET
from urllib.parse import urlencode, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from article_store import ArticleStore
from push_articles import push_export, report

BASE = "https://scirate.com"
ARXIV_API = "https://export.arxiv.org/api/query"
NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


class ScrapeError(Exception):
    pass


def clean(node):
    return " ".join(node.get_text(" ", strip=True).split()) if node else ""


def arxiv_id(value):
    """Normalise identifiant/URL et fusionne les versions (dernière version demandée)."""
    original = value
    value = value.strip()
    if value.startswith(("https://", "http://")):
        url = urlparse(value)
        if url.hostname not in {"arxiv.org", "www.arxiv.org", "export.arxiv.org", "scirate.com"}:
            raise ValueError(f"URL arXiv/SciRate attendue : {original}")
        match = re.fullmatch(r"/(?:abs|pdf|html|arxiv)/(.+?)/?", url.path)
        if not match:
            raise ValueError(f"URL d'article invalide : {original}")
        value = match[1]
    value = re.sub(r"^arxiv:\s*", "", value, flags=re.I).removesuffix(".pdf")
    if not re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]+)?/\d{7})(?:v[1-9]\d*)?", value):
        raise ValueError(f"Identifiant arXiv invalide : {original}")
    return re.sub(r"v\d+$", "", value)


def document(html):
    soup = BeautifulSoup(html, "html.parser")
    if soup.select_one("#challenge-form, #cf-challenge-running") or any(
        phrase in clean(soup.title).lower()
        for phrase in ("just a moment", "attention required")
    ):
        raise ScrapeError("Vérification Cloudflare toujours présente ; accès aux articles non obtenu.")
    return soup


def parse_listing(html, url, min_scites=1):
    """Parse le HTML serveur ; un changement de structure ne vaut pas un résultat vide."""
    soup = document(html)
    if not soup.select_one("#feed-page .paperlist ul.papers"):
        raise ScrapeError(f"Page de catégorie SciRate non reconnue : {url}")
    rows = soup.select("ul.papers > li.paper")
    if not rows and "No papers found!" not in clean(soup.select_one("ul.papers")):
        raise ScrapeError(f"Liste vide sans indication explicite : {url}")
    articles = []
    for row in rows:
        count = clean(row.select_one(".scites-count .count"))
        if not re.fullmatch(r"[0-9]+", count):
            raise ScrapeError("Compteur de Scites absent ou invalide.")
        if int(count) < min_scites:
            # Le flux SciRate est trié par nombre de Scites décroissant.
            # Aucun article suivant (sur cette page ou les suivantes) ne convient.
            return articles, None
        uid_node = row.select_one("[data-paper-uid]")
        uid = uid_node.get("data-paper-uid", "") if uid_node else ""
        articles.append({"arxiv_id": arxiv_id(uid), "scites": int(count)})
    link = soup.select_one(".pagination a.next_page[href], .pagination a[rel~=next][href]")
    next_url = urljoin(url, link["href"]) if link else None
    if next_url and (urlparse(next_url).netloc != "scirate.com" or urlparse(next_url).path != urlparse(url).path):
        raise ScrapeError("Lien de pagination inattendu.")
    return articles, next_url


def parse_arxiv_feed(xml):
    """Décode Atom sans dépendre de l'ordre des résultats de l'API."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ScrapeError("Réponse XML arXiv invalide.") from exc
    if root.tag != f"{{{NS['atom']}}}feed":
        raise ScrapeError("Flux Atom arXiv attendu.")
    result = {}
    for entry in root.findall("atom:entry", NS):
        def field(name):
            return " ".join((entry.findtext(name, default="", namespaces=NS)).split())
        if field("atom:title").lower() == "error" or "/api/errors" in field("atom:id"):
            raise ScrapeError(f"Erreur API arXiv : {field('atom:summary')}")
        uid = arxiv_id(field("atom:id"))
        title, abstract = field("atom:title"), field("atom:summary")
        authors = [" ".join((a.findtext("atom:name", default="", namespaces=NS)).split())
                   for a in entry.findall("atom:author", NS)]
        published, updated = field("atom:published"), field("atom:updated")
        categories = [c.get("term") for c in entry.findall("atom:category", NS) if c.get("term")]
        if not title or not abstract or not authors or not all(authors) or not categories or not published or not updated:
            raise ScrapeError(f"Métadonnées API arXiv incomplètes : {uid}")
        published_date = datetime.fromisoformat(published.replace("Z", "+00:00")).date().isoformat()
        datetime.fromisoformat(updated.replace("Z", "+00:00"))
        result[uid] = {
            "arxiv_id": uid, "arxiv_url": f"https://arxiv.org/abs/{uid}",
            "title": title, "authors": authors, "date": published_date,
            "published": published, "updated": updated, "abstract": abstract,
            "categories": categories, "doi": field("arxiv:doi") or None,
            "metadata_source": "arxiv_api",
        }
    return result


class ArxivClient:
    def __init__(self, session):
        self.session = session
        self.last_request = None

    def fetch(self, ids):
        result = {}
        for offset in range(0, len(ids), 50):
            batch = ids[offset:offset + 50]
            if self.last_request is not None:
                time.sleep(max(0, 3 - (time.monotonic() - self.last_request)))
            print(f"API arXiv : {len(batch)} article(s)", file=sys.stderr)
            self.last_request = time.monotonic()
            response = self.session.get(ARXIV_API, params={
                "id_list": ",".join(batch), "max_results": len(batch),
            }, timeout=60)
            response.raise_for_status()
            metadata = parse_arxiv_feed(response.content)
            missing = set(batch) - metadata.keys()
            if missing:
                raise ScrapeError("Articles absents de l'API arXiv : " + ", ".join(sorted(missing)))
            result.update({uid: metadata[uid] for uid in batch})
        return result


class Fetcher:
    def __init__(self, stack, browser=False, profile=Path(".scirate-browser"), delay=2, cdp=None):
        self.delay = delay
        self.last_request = 0.0
        self.page = None
        if browser or cdp:
            try:
                from playwright.sync_api import sync_playwright, Error as PlaywrightError
            except ImportError as exc:
                raise ScrapeError("Installer le mode navigateur : pip install playwright puis playwright install chromium") from exc
            runtime = stack.enter_context(sync_playwright())
            try:
                if cdp:
                    # Le navigateur appartient à l'utilisateur : ne pas le fermer.
                    self.external_browser = runtime.chromium.connect_over_cdp(cdp)
                    if not self.external_browser.contexts:
                        raise ScrapeError("Aucune session disponible dans le navigateur connecté.")
                    context = self.external_browser.contexts[0]
                    self.page = context.new_page()
                    stack.callback(self.page.close)
                else:
                    context = runtime.chromium.launch_persistent_context(str(profile.resolve()), headless=False)
                    stack.callback(context.close)
                    self.page = context.pages[0] if context.pages else context.new_page()
            except PlaywrightError as exc:
                raise ScrapeError(f"Impossible d'ouvrir ou de connecter le navigateur : {exc}") from exc
        else:
            self.session = stack.enter_context(requests.Session())
            self.session.headers["User-Agent"] = "veille-arxiv/0.1 (personal research digest)"

    def get(self, url):
        time.sleep(max(0, self.delay - (time.monotonic() - self.last_request)))
        self.last_request = time.monotonic()
        print(f"Lecture : {url}", file=sys.stderr)
        if self.page:
            response = self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
            html = self.page.content()
            try:
                document(html)
            except ScrapeError:
                print("Passe la vérification dans le navigateur, puis appuie sur Entrée ici.", file=sys.stderr)
                input()
                html = self.page.content()
                document(html)
                return html
            if response and response.status >= 400:
                raise ScrapeError(f"HTTP {response.status} : {url}")
            return html
        response = self.session.get(url, timeout=45)
        if response.status_code == 403:
            raise ScrapeError("SciRate refuse l'accès (HTTP 403). Essaie --browser ; une vérification manuelle peut être nécessaire.")
        response.raise_for_status()
        document(response.text)
        return response.text


class SeleniumBaseFetcher:
    """Une seule session Pure CDP pour toutes les catégories et toutes les pages."""
    def __init__(self, stack, profile=Path(".scirate-seleniumbase"), delay=2,
                 binary=None, wait=45):
        try:
            from seleniumbase import sb_cdp
        except ImportError as exc:
            raise ScrapeError("SeleniumBase manquant : pip install -r requirements.txt") from exc
        self.delay, self.wait = delay, wait
        self.last_request = 0.0
        executable = binary or next((path for name in (
            "brave-browser", "google-chrome", "chromium", "chromium-browser"
        ) if (path := shutil.which(name))), None)
        options = {"headless": False, "user_data_dir": str(profile.resolve())}
        options["browser_executable_path"] = executable or "_cft_"
        try:
            self.browser = sb_cdp.Chrome(**options)
        except Exception as exc:
            raise ScrapeError(f"Démarrage SeleniumBase impossible : {exc}") from exc
        stack.callback(self.browser.quit)

    def get(self, url):
        time.sleep(max(0, self.delay - (time.monotonic() - self.last_request)))
        self.last_request = time.monotonic()
        print(f"Lecture SeleniumBase : {url}", file=sys.stderr)
        try:
            self.browser.goto(url)
            deadline = time.monotonic() + self.wait
            while True:
                html = self.browser.get_page_source()
                soup = BeautifulSoup(html, "html.parser")
                if soup.select_one("#feed-page .paperlist ul.papers"):
                    return html
                if time.monotonic() >= deadline:
                    raise ScrapeError(
                        f"SciRate inaccessible après {self.wait} s : {clean(soup.title)!r}. "
                        "La vérification n'a pas abouti ou la page est inattendue."
                    )
                time.sleep(min(2, max(0, deadline - time.monotonic())))
        except ScrapeError:
            raise
        except Exception as exc:
            raise ScrapeError(f"Lecture SeleniumBase impossible : {exc}") from exc


def collect(fetch, categories, days=7, min_scites=1):
    articles = {}
    for category in categories:
        url = f"{BASE}/arxiv/{category}?" + urlencode({"range": days})
        visited = set()
        while url:
            if url in visited:
                raise ScrapeError("Boucle de pagination détectée.")
            visited.add(url)
            page_articles, url = parse_listing(fetch(url), url, min_scites)
            fetched_at = datetime.now(timezone.utc).isoformat()
            for article in page_articles:
                article["scites_fetched_at"] = fetched_at
                uid = article["arxiv_id"]
                if uid in articles:
                    existing = articles[uid]
                    existing["matched_categories"] = sorted(set(existing["matched_categories"] + [category]))
                    existing["scites"] = article["scites"]
                    existing["scites_fetched_at"] = fetched_at
                    continue
                article["matched_categories"] = [category]
                articles[uid] = article
    return sorted(articles.values(), key=lambda a: (-a["scites"], a["arxiv_id"]))


def enrich(selected, manual_ids, fetch_metadata):
    articles = {a["arxiv_id"]: {**a, "selected_by": ["scirate"]} for a in selected}
    for value in manual_ids:
        uid = arxiv_id(value)
        if uid not in articles:
            articles[uid] = {"arxiv_id": uid, "scites": None, "matched_categories": [], "selected_by": []}
        if "manual" not in articles[uid]["selected_by"]:
            articles[uid]["selected_by"].append("manual")
    metadata = fetch_metadata(list(articles)) if articles else {}
    for uid, article in articles.items():
        if uid not in metadata:
            raise ScrapeError(f"Article absent de l'API arXiv : {uid}")
        # Fresh SciRate observations take precedence over cached values.
        observation = {key: article[key] for key in ("scites", "scites_fetched_at")
                       if article.get(key) is not None}
        article.update(metadata[uid])
        article.update(observation)
        article["arxiv_url"] = f"https://arxiv.org/abs/{uid}"
        article["scirate_url"] = f"{BASE}/arxiv/{uid}"
    return sorted(articles.values(), key=lambda a: (-(a["scites"] if a["scites"] is not None else -1), a["arxiv_id"]))


def manual_entries(values, path=None):
    if path:
        values = [*values, *(line.split("#", 1)[0].strip() for line in path.read_text(encoding="utf-8").splitlines()
                             if line.split("#", 1)[0].strip())]
    return list(dict.fromkeys(arxiv_id(value) for value in values))


def category_arg(value):
    if value.startswith("https://scirate.com/arxiv/"):
        value = urlparse(value).path.removeprefix("/arxiv/").rstrip("/")
    if not re.fullmatch(r"[a-z][a-z-]*(?:\.[A-Za-z][A-Za-z0-9-]*)?", value):
        raise argparse.ArgumentTypeError(
            f"Invalid category {value!r}. Examples: quant-ph, cs.CR, physics.optics. "
            "Options need --: use --range 5, not range 5.")
    return value


def build_parser():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  ./collect.sh --range 5 --alpha 5 --categories quant-ph
  ./collect.sh --categories quant-ph cs.CR physics.optics --range 7
  ./collect.sh --manual-only --add 1706.03762
  python scrape_scirate.py --categories quant-ph cs.CR --range 5 --alpha 5

The Bash launcher only supplies presets: --range 7 --alpha 3
--manual-file articles_manuels.txt. Later arguments override these presets.
Without categories, quant-ph is used. SciRate pages stop once Scites fall
below alpha; only new IDs require arXiv metadata requests.
SQLite stores all collected papers; JSON exports this run's selection only.
Launcher paths are relative to the project directory.
""")
    parser.add_argument("categories", nargs="*", type=category_arg, metavar="CATEGORY", help="Catégories positionnelles ; défaut : quant-ph.")
    parser.add_argument("--categories", nargs="+", type=category_arg, dest="category_options", action="extend", metavar="CATEGORY", help="Plusieurs catégories, par exemple quant-ph cs.CR.")
    parser.add_argument("--range", "--days", dest="days", type=int, default=7, help="Fenêtre SciRate : 1 = un jour, 2 = deux jours, etc. Entre 1 et 1100 (défaut : 7).")
    parser.add_argument("--db", type=Path, default=Path("articles.sqlite3"), help="Base SQLite persistante (défaut : articles.sqlite3).")
    parser.add_argument("--project", type=Path, help="Description Markdown du projet : version et score à joindre à l'export.")
    parser.add_argument("--min-scites", "--alpha", dest="min_scites", type=int, default=1, help="Seuil alpha inclusif (défaut : 1).")
    parser.add_argument("--add", nargs="+", action="append", default=[], metavar="ID_OU_URL", help="Articles manuels, hors filtre SciRate ; option répétable.")
    parser.add_argument("--manual-file", type=Path, help="Fichier texte : un identifiant ou une URL par ligne.")
    parser.add_argument("--manual-only", action="store_true", help="Uniquement les ajouts manuels, sans contacter SciRate.")
    parser.add_argument("--output", type=Path, default=Path("articles.json"), help="Export JSON de la sélection (défaut : articles.json).")
    parser.add_argument("--push-url", help="Envoyer l’export via MCP après la collecte (origine du serveur, clé VEILLE_IMPORT_TOKEN).")
    parser.add_argument("--engine", choices=["seleniumbase", "requests", "playwright"], help="Moteur SciRate (défaut : seleniumbase).")
    parser.add_argument("--browser", action="store_true", help="Alias du moteur SeleniumBase, désormais utilisé par défaut.")
    parser.add_argument("--cdp", metavar="URL", help="Connexion à un Brave/Chrome déjà lancé, par exemple http://127.0.0.1:9222.")
    parser.add_argument("--profile", type=Path, help="Profil persistant ; distinct par moteur par défaut.")
    parser.add_argument("--binary", help="Chemin du navigateur pour SeleniumBase (Brave/Chrome détecté automatiquement).")
    parser.add_argument("--browser-wait", type=int, default=45, help="Attente maximale de la liste après navigation, en secondes (SeleniumBase).")
    parser.add_argument("--delay", type=float, default=2, help="Délai minimal entre requêtes, en secondes (au moins 1).")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if args.browser and (args.cdp or args.engine not in (None, "seleniumbase")):
        parser.error("--browser désigne SeleniumBase et ne se combine pas avec un autre moteur ou --cdp.")
    if args.cdp and args.engine not in (None, "playwright"):
        parser.error("--cdp nécessite le moteur playwright.")
    engine = args.engine or ("playwright" if args.cdp else "seleniumbase")
    if args.binary and engine != "seleniumbase":
        parser.error("--binary est réservé à SeleniumBase.")
    if args.browser_wait < 1:
        parser.error("--browser-wait doit être au moins 1.")
    if not 1 <= args.days <= 1100 or args.min_scites < 0 or not 1 <= args.delay < float("inf"):
        parser.error("range doit être entre 1 et 1100, alpha >= 0 et delay >= 1.")
    try:
        manual = manual_entries([value for group in args.add for value in group], args.manual_file)
        if args.manual_only and not manual:
            parser.error("--manual-only nécessite --add ou un --manual-file non vide.")
        categories = [] if args.manual_only else list(dict.fromkeys(
            args.categories + (args.category_options or []) or ["quant-ph"]))
        with ExitStack() as stack:
            store = ArticleStore(args.db)
            stack.callback(store.close)
            version = store.register_project(args.project) if args.project else None
            selected = []
            if categories:
                with ExitStack() as browser_stack:
                    if engine == "seleniumbase":
                        fetcher = SeleniumBaseFetcher(browser_stack,
                            args.profile or Path(".scirate-seleniumbase"), args.delay,
                            args.binary, args.browser_wait)
                    else:
                        fetcher = Fetcher(browser_stack, engine == "playwright",
                            args.profile or Path(".scirate-browser"), args.delay, cdp=args.cdp)
                    selected = collect(fetcher.get, categories, args.days, args.min_scites)
            session = stack.enter_context(requests.Session())
            session.headers["User-Agent"] = "veille-arxiv/0.2 (personal research digest)"
            client = ArxivClient(session)
            changes_before = store.connection.total_changes
            articles = enrich(selected, manual, lambda ids: store.cached_fetch(ids, client.fetch))
            added = store.connection.total_changes - changes_before
            store.save_scites(articles)
            database_total = store.connection.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
            store.annotate(articles, version)
        print(f"SQLite: {added} new papers saved, {len(articles) - added} selected papers reused from cache.")
        print(f"Database: {args.db.resolve()} ({database_total} papers in total)")
        result = {
            "schema_version": 5, "score_scale": 100,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "categories": categories, "range": args.days, "min_scites": args.min_scites,
            "database": str(args.db), "project_version": version,
            "profile_name": args.project.stem if args.project else None,
            "manual_articles": manual, "manual_only": args.manual_only,
            "scirate_engine": engine if categories else None,
            "date_meaning": "Date de première soumission arXiv ; la période de sélection utilise le paramètre range de SciRate.",
            "articles": articles,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.output.with_suffix(args.output.suffix + ".tmp")
        temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(args.output)
    except (ScrapeError, requests.RequestException, OSError, ValueError, EOFError, sqlite3.Error) as exc:
        print(f"Erreur : {exc}\nExport non remplacé.", file=sys.stderr)
        return 1
    print(f"Additional JSON export: {len(articles)} selected papers in {args.output.resolve()}")
    if args.push_url:
        try:
            report(push_export(args.output, args.push_url, os.environ.get('VEILLE_IMPORT_TOKEN', '')))
        except (OSError, ValueError) as exc:
            print(f'Import : {exc}\nExport conservé.', file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
