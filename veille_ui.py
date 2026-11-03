"""Interface locale pour la veille arXiv (aucune dépendance web supplémentaire)."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import re
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import urlparse

from article_store import ArticleStore
from score_metrics import summarize
from scite_metrics import scite_indicator
from domain_scoring import metric, aggregate, RUBRIC as AREA_RUBRIC, WEIGHTS, SCORING_VERSION
from research_profiles import format_profile, revision
from score_articles import evaluate, load_profiles, readiness, MIN_CONFIDENCE, MIN_CONTEXT

ROOT = Path(__file__).resolve().parent


class Application:
    def __init__(self, db):
        self.db = db
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.reviews = {}
        self.job = {"status": "idle", "done": 0, "total": 0, "scores": 0, "input_tokens": 0, "message": ""}

    def snapshot(self):
        store = ArticleStore(self.db)
        try:
            settings = store.display_settings()
            profiles = load_profiles(store)
            current = {p['name']:p['version'] for p in profiles}
            articles = store.all_articles()
            by_id = {a["arxiv_id"]: a for a in articles}
            for article in articles:
                article["list_ids"] = []
            for row in store.connection.execute("SELECT list_id, arxiv_id FROM paper_list_items"):
                by_id[row["arxiv_id"]]["list_ids"].append(row["list_id"])
            for article in articles:
                article["scite_indicator"] = scite_indicator(article)
                article.pop("score", None)
                article.pop("project_version", None)
                article.pop("confidence", None)
                article.pop("context", None)
                article["scores"] = {p["name"]: None for p in profiles}
                article["evaluations"] = {p["name"]: None for p in profiles}
                article["history"] = []
            context_questions = {r['version']: json.loads(r['definition']).get('context_question')
                                 for r in store.connection.execute('SELECT version, definition FROM scoring_specs')}
            rows = store.connection.execute("""SELECT e.*, p.profile_name, p.version_number,
                r.input_tokens AS request_input_tokens, r.model FROM evaluations e
                JOIN project_versions p ON p.version=e.project_version
                LEFT JOIN model_requests r ON r.id=e.request_id
                ORDER BY e.evaluated_at DESC, p.version_number DESC""").fetchall()
            for row in rows:
                article, name = by_id[row['arxiv_id']], row['profile_name']
                evaluation = dict(score=row['score'], confidence=row['confidence'], context=row['context'],
                                  input_tokens=row['request_input_tokens'], model=row['model'],
                                  probabilities=json.loads(row['probabilities']) if row['probabilities'] else None,
                                  version=row['project_version'], version_number=row['version_number'],
                                  date=row['evaluated_at'], scoring_version=row['scoring_version'],
                                  outdated=row['project_version']!=current.get(name))
                if row['domains']:
                    domains = json.loads(row['domains'])
                    for domain in domains:
                        domain.update(metric(domain['probabilities'],settings['area_weights']))
                    evaluation.update(aggregate(domains))
                    evaluation['scoring_version'] = row['scoring_version']
                    evaluation['context_question'] = context_questions.get(row['scoring_version'])
                else:
                    evaluation.update(summarize(evaluation['score'],evaluation['probabilities']))
                article['history'].append(dict(evaluation, person=name))
                previous = article['evaluations'].get(name)
                if name in current and (previous is None or (previous['outdated'] and not evaluation['outdated'])):
                    article['evaluations'][name] = evaluation
                    article['scores'][name] = evaluation['score']
            with self.lock:
                job = dict(self.job)
            return {"profiles": profiles, "articles": articles, "job": job, "lists": store.paper_lists(),
                    "area_rubric": AREA_RUBRIC, **settings, "scoring_version": SCORING_VERSION,
                    "model_error": readiness()}
        finally:
            store.close()

    def save_profile(self, body):
        text = format_profile(body.get('domains'))
        expected = body.get('expected_revision')
        if expected is not None and not isinstance(expected,str):
            raise ValueError('Invalid profile revision.')
        store = ArticleStore(self.db)
        try:
            version = store.register_description(body.get('name'),text,expected_revision=expected)
            return {'name':body['name'],'description':text,'revision':version}
        finally:
            store.close()

    def prepare(self, body):
        persons, ids = body.get("persons"), body.get("ids")
        if not isinstance(persons, list) or not persons or not all(isinstance(p, str) for p in persons):
            raise ValueError("Select at least one person.")
        if not isinstance(ids, list) or not ids or not all(isinstance(uid, str) for uid in ids):
            raise ValueError("Select at least one paper.")
        force = body.get("force", False)
        if not isinstance(force, bool):
            raise ValueError("Invalid rerun option.")
        store = ArticleStore(self.db)
        try:
            available = {p["name"]: p for p in load_profiles(store)}
            if set(persons) - available.keys():
                raise ValueError("A selected person no longer exists.")
            profiles = [available[p] for p in dict.fromkeys(persons)]
            for profile in profiles:
                if profile['error']:
                    raise ValueError(f"Invalid profile {profile['name']}: {profile['error']}")
            articles = [store.get(uid) for uid in dict.fromkeys(ids)]
            if any(a is None for a in articles):
                raise ValueError("A selected paper does not exist.")
            error = readiness()
            if error:
                raise ValueError(error)
        finally:
            store.close()
        review_id = secrets.token_urlsafe(24)
        with self.lock:
            self.reviews = {key: value for key, value in self.reviews.items() if value["expires"] > time.monotonic()}
            self.reviews[review_id] = {"articles": articles, "profiles": profiles, "force": force,
                                       "expires": time.monotonic() + 600}
        return {"review_id": review_id, "papers": len(articles),
                "persons": [p["name"] for p in profiles], "force": force}

    def start(self, body):
        with self.lock:
            review = self.reviews.pop(body.get("review_id", ""), None)
            if review is None or review["expires"] < time.monotonic():
                raise ValueError("This review has expired. Review your selection again.")
            if self.job["status"] == "running":
                raise ValueError("An evaluation is already running.")
            articles, profiles, force = review["articles"], review["profiles"], review["force"]
            self.job = {"status": "running", "done": 0, "total": len(articles), "scores": 0,
                        "input_tokens": 0, "message": "Evaluation in progress…"}
        threading.Thread(target=self.worker, args=(articles, profiles, force), daemon=True).start()
        return {"ok": True}

    def worker(self, articles, profiles, force):
        store = None
        try:
            store = ArticleStore(self.db)
            def progress(done, total, scores, tokens):
                with self.lock:
                    self.job.update(done=done, total=total, scores=scores, input_tokens=tokens)
            evaluate(store, articles, profiles, force, progress)
            with self.lock:
                self.job.update(status="done", message="Evaluation completed.")
        except Exception as exc:
            with self.lock:
                self.job.update(status="error", message=(str(exc) if isinstance(exc, ValueError)
                    else f"API failure: {type(exc).__name__}. Previously saved results are preserved."))
        finally:
            if store:
                store.close()


class Handler(BaseHTTPRequestHandler):
    def send(self, status, content, mime="application/json; charset=utf-8"):
        payload = content if isinstance(content, bytes) else json.dumps(content, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)

    def valid_host(self):
        return self.headers.get("Host") in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}

    def do_GET(self):
        if not self.valid_host():
            return self.send(403, {"error": "Unauthorized host."})
        path = urlparse(self.path).path
        try:
            if path == "/":
                html = (ROOT / "web/index.html").read_text(encoding="utf-8")
                return self.send(200, html.replace("__TOKEN__", self.server.app.token).encode(), "text/html; charset=utf-8")
            if path.startswith("/vendor/"):
                root = (ROOT / "web/vendor").resolve()
                asset = (ROOT / "web" / path[1:]).resolve()
                if not asset.is_relative_to(root) or not asset.is_file():
                    return self.send(404, {"error": "Not found."})
                return self.send(200, asset.read_bytes(), mimetypes.guess_type(str(asset))[0] or "application/octet-stream")
            if path in ("/app.js", "/style.css", "/rich-text.js", "/profile-editor.js"):
                mime = "text/javascript" if path.endswith("js") else "text/css"
                return self.send(200, (ROOT / "web" / path[1:]).read_bytes(), mime + "; charset=utf-8")
            if path == "/api/data":
                return self.send(200, self.server.app.snapshot())
            self.send(404, {"error": "Not found."})
        except (ValueError, OSError) as exc:
            self.send(400, {"error": str(exc)})

    def do_POST(self):
        if not self.valid_host() or self.headers.get("X-Veille-Token") != self.server.app.token:
            return self.send(403, {"error": "Unauthorized request."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 1024 * 1024:
                raise ValueError("Request too large or empty.")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("Invalid request.")
            if self.path in ("/api/settings","/api/delete-person"):
                store = ArticleStore(self.server.app.db)
                try:
                    if self.path == "/api/settings":
                        store.save_display_settings(body)
                    else:
                        with self.server.app.lock:
                            if self.server.app.job['status']=='running':
                                raise ValueError('Wait for the current evaluation to finish.')
                            store.delete_person(body['name'],body['version'])
                            self.server.app.reviews.clear()
                    return self.send(200, {'ok':True})
                finally:
                    store.close()
            if self.path == "/api/profiles":
                return self.send(200, self.server.app.save_profile(body))
            if self.path == "/api/review":
                return self.send(200, self.server.app.prepare(body))
            if self.path == "/api/run":
                return self.send(200, self.server.app.start(body))
            if self.path == "/api/lists":
                store = ArticleStore(self.server.app.db)
                try:
                    result = store.edit_list(body.get("action"), body.get("ids"),
                                             body.get("list_id"), body.get("name"))
                    return self.send(200, result)
                finally:
                    store.close()
            self.send(404, {"error": "Not found."})
        except (ValueError, KeyError, TypeError) as exc:
            self.send(400, {"error": str(exc)})

    def log_message(self, format, *args):
        pass


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  ./ui.sh
  ./ui.sh --port 8767
  python veille_ui.py --db articles.sqlite3 --port 8767

Open http://127.0.0.1:8765 (or your chosen port). Stop with Ctrl+C.
To evaluate papers, install requirements-model.txt, set TYPESAFE_API_KEY in
.env, and create research profiles in the interface.
Select people and papers, then Review evaluation -> Confirm and send.
Input tokens are reported after each API call. Use collect.sh to collect papers.
""")
    parser.add_argument("--db", type=Path, default=ROOT / "articles.sqlite3", help="SQLite database (default: articles.sqlite3).")
    parser.add_argument("--port", type=int, default=8765, help="Local HTTP port (default: 8765).")
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.app = Application(args.db)
    print(f"Interface : http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
