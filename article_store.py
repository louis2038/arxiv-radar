"""SQLite : articles uniques et évaluations par version de description du projet."""
import argparse
from datetime import date, datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
from domain_scoring import SCORING_VERSION, SPEC, metric, aggregate


class ArticleStore:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, timeout=30)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS articles (
                arxiv_id TEXT PRIMARY KEY NOT NULL,
                publication_date TEXT NOT NULL,
                authors TEXT NOT NULL,
                title TEXT NOT NULL,
                abstract TEXT NOT NULL,
                categories TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS project_versions (
                version TEXT PRIMARY KEY NOT NULL,
                profile_name TEXT NOT NULL DEFAULT 'project',
                description TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS evaluations (
                arxiv_id TEXT NOT NULL REFERENCES articles(arxiv_id),
                project_version TEXT NOT NULL REFERENCES project_versions(version),
                score REAL NOT NULL CHECK(score >= 0 AND score <= 100),
                evaluated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (arxiv_id, project_version)
            );
            CREATE TABLE IF NOT EXISTS paper_lists (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                name_key TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS paper_list_items (
                list_id INTEGER NOT NULL REFERENCES paper_lists(id) ON DELETE CASCADE,
                arxiv_id TEXT NOT NULL REFERENCES articles(arxiv_id) ON DELETE CASCADE,
                added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (list_id, arxiv_id)
            );
        """)
        article_columns = {r["name"] for r in self.connection.execute("PRAGMA table_info(articles)")}
        for name, declaration in {
            "scites": "INTEGER CHECK(scites >= 0)",
            "scites_fetched_at": "TEXT",
        }.items():
            if name not in article_columns:
                self.connection.execute(f"ALTER TABLE articles ADD COLUMN {name} {declaration}")
        version_columns = {row["name"] for row in
                           self.connection.execute("PRAGMA table_info(project_versions)")}
        if "profile_name" not in version_columns:
            self.connection.execute(
                "ALTER TABLE project_versions ADD COLUMN profile_name TEXT NOT NULL DEFAULT 'project'")
        if 'version_number' not in version_columns:
            self.connection.execute('ALTER TABLE project_versions ADD COLUMN version_number INTEGER')
        if 'scoring_version' not in version_columns:
            self.connection.execute('ALTER TABLE project_versions ADD COLUMN scoring_version TEXT')
        for person in self.connection.execute('SELECT DISTINCT profile_name FROM project_versions').fetchall():
            versions = self.connection.execute('SELECT version FROM project_versions WHERE profile_name = ? ORDER BY created_at, rowid', (person[0],)).fetchall()
            for number, row in enumerate(versions, 1):
                self.connection.execute('UPDATE project_versions SET version_number = ? WHERE version = ? AND version_number IS NULL', (number,row[0]))
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS profiles (
                name TEXT PRIMARY KEY,
                current_version TEXT NOT NULL REFERENCES project_versions(version)
            );
            CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS scoring_specs (version TEXT PRIMARY KEY, definition TEXT NOT NULL);
        """)
        self.connection.execute('INSERT OR IGNORE INTO scoring_specs VALUES (?, ?)', (SCORING_VERSION,json.dumps(SPEC)))
        self.connection.commit()
        # Migration atomique de l'ancienne échelle, une seule fois.
        definition = self.connection.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'evaluations'").fetchone()[0]
        if re.search(r"score\s*<=\s*1\s*\)", definition):
            with self.connection:
                self.connection.execute("BEGIN IMMEDIATE")
                self.connection.execute("ALTER TABLE evaluations RENAME TO evaluations_old")
                self.connection.execute("""CREATE TABLE evaluations (
                    arxiv_id TEXT NOT NULL REFERENCES articles(arxiv_id),
                    project_version TEXT NOT NULL REFERENCES project_versions(version),
                    score REAL NOT NULL CHECK(score >= 0 AND score <= 100),
                    evaluated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (arxiv_id, project_version))""")
                self.connection.execute("""INSERT INTO evaluations
                    SELECT arxiv_id, project_version, score * 100, evaluated_at
                    FROM evaluations_old""")
                self.connection.execute("DROP TABLE evaluations_old")
        self.connection.execute("""CREATE TABLE IF NOT EXISTS model_requests (
            id INTEGER PRIMARY KEY,
            arxiv_id TEXT NOT NULL REFERENCES articles(arxiv_id),
            model TEXT NOT NULL,
            input_tokens INTEGER CHECK(input_tokens >= 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        columns = {r["name"] for r in self.connection.execute("PRAGMA table_info(evaluations)")}
        for name, declaration in {
            "confidence": "REAL CHECK(confidence >= 0 AND confidence <= 1)",
            "context": "REAL CHECK(context >= 0 AND context <= 1)",
            "probabilities": "TEXT",
            "domains": "TEXT",
            "scoring_version": "TEXT",
            "request_id": "INTEGER REFERENCES model_requests(id)",
        }.items():
            if name not in columns:
                self.connection.execute(f"ALTER TABLE evaluations ADD COLUMN {name} {declaration}")
        self.connection.commit()

    def close(self):
        self.connection.close()

    def display_settings(self):
        row = self.connection.execute("SELECT value FROM app_settings WHERE key='display'").fetchone()
        return json.loads(row[0]) if row else dict(area_weights=[0,10,50,100],min_context=.7,min_confidence=.5)

    def save_display_settings(self, body):
        def valid(value, maximum):
            return type(value) in (int,float) and 0 <= value <= maximum
        weights = body.get('area_weights')
        if not isinstance(weights,list) or len(weights)!=4 or not all(valid(w,100) for w in weights) or weights!=sorted(weights):
            raise ValueError('Use four ascending level weights between 0 and 100.')
        settings = dict(area_weights=weights)
        for key in ('min_context','min_confidence'):
            if not valid(body.get(key),1):
                raise ValueError('Thresholds must be between 0 and 1.')
            settings[key]=body[key]
        with self.connection:
            self.connection.execute("INSERT OR REPLACE INTO app_settings VALUES ('display',?)",(json.dumps(settings),))

    def delete_person(self,name,version):
        with self.connection:
            removed = self.connection.execute('DELETE FROM profiles WHERE name=? AND current_version=?',(name,version))
            if not removed.rowcount:
                raise ValueError('Profile changed or no longer exists. Reload first.')
            self.connection.execute('DELETE FROM evaluations WHERE project_version IN (SELECT version FROM project_versions WHERE profile_name=?)',(name,))
            self.connection.execute('DELETE FROM project_versions WHERE profile_name=?',(name,))

    def paper_lists(self):
        return [dict(row) for row in self.connection.execute("""SELECT l.id, l.name,
            count(i.arxiv_id) AS count FROM paper_lists l LEFT JOIN paper_list_items i
            ON i.list_id = l.id GROUP BY l.id HAVING count(i.arxiv_id)>0 ORDER BY l.name_key""")]

    def edit_list(self, action, ids, list_id=None, name=None):
        if action not in ("create", "add", "remove"):
            raise ValueError("Unknown list action.")
        if not isinstance(ids, list) or not ids or len(ids) > 10000:
            raise ValueError("Select between 1 and 10000 papers.")
        ids = list(dict.fromkeys(self.normalize_id(uid) for uid in ids))
        if action == "create":
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
                raise ValueError("List names must contain 1–120 characters.")
            name = name.strip()
        elif isinstance(list_id, bool) or not isinstance(list_id, int):
            raise ValueError("Select a list.")
        try:
            with self.connection:
                # Validate the whole selection before modifying membership.
                for uid in ids:
                    if not self.connection.execute("SELECT 1 FROM articles WHERE arxiv_id = ?", (uid,)).fetchone():
                        raise ValueError("A selected paper no longer exists.")
                if action == "create":
                    list_id = self.connection.execute(
                        "INSERT INTO paper_lists (name, name_key) VALUES (?, ?)",
                        (name, name.casefold())).lastrowid
                elif not self.connection.execute("SELECT 1 FROM paper_lists WHERE id = ?", (list_id,)).fetchone():
                    raise ValueError("This list no longer exists.")
                before = self.connection.total_changes
                if action == "remove":
                    self.connection.executemany("DELETE FROM paper_list_items WHERE list_id = ? AND arxiv_id = ?",
                                                [(list_id, uid) for uid in ids])
                else:
                    self.connection.executemany("INSERT OR IGNORE INTO paper_list_items (list_id, arxiv_id) VALUES (?, ?)",
                                                [(list_id, uid) for uid in ids])
                changed = self.connection.total_changes - before
                if action == 'remove':
                    self.connection.execute('DELETE FROM paper_lists WHERE id=? AND NOT EXISTS (SELECT 1 FROM paper_list_items WHERE list_id=?)',(list_id,list_id))
        except sqlite3.IntegrityError as exc:
            raise ValueError("A list with this name already exists.") from exc
        return {"list_id": list_id, "changed": changed}

    @staticmethod
    def normalize_id(value):
        if not isinstance(value, str) or not re.fullmatch(
            r"(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]+)?/\d{7})(?:v[1-9]\d*)?", value
        ):
            raise ValueError(f"Identifiant arXiv invalide : {value!r}")
        return re.sub(r"v\d+$", "", value)

    @staticmethod
    def decode(row):
        return {"arxiv_id": row["arxiv_id"], "date": row["publication_date"],
                "authors": json.loads(row["authors"]), "title": row["title"],
                "abstract": row["abstract"], "categories": json.loads(row["categories"]),
                "scites": row["scites"], "scites_fetched_at": row["scites_fetched_at"]}

    def get(self, uid):
        row = self.connection.execute("SELECT * FROM articles WHERE arxiv_id = ?",
                                      (self.normalize_id(uid),)).fetchone()
        return self.decode(row) if row else None

    def add_articles(self, articles):
        """Import atomique ; un article connu n'est ni remplacé ni réévalué."""
        values = []
        for article in articles:
            uid = self.normalize_id(article["arxiv_id"])
            stamp = date.fromisoformat(article["date"]).isoformat()
            for key in ("title", "abstract"):
                if not isinstance(article[key], str) or not article[key].strip():
                    raise ValueError(f"{key} invalide pour {uid}")
            for key in ("authors", "categories"):
                if not isinstance(article[key], list) or not article[key] or not all(
                    isinstance(item, str) and item.strip() for item in article[key]
                ):
                    raise ValueError(f"{key} invalide pour {uid}")
            values.append((uid, stamp, json.dumps(article["authors"], ensure_ascii=False),
                           article["title"], article["abstract"],
                           json.dumps(article["categories"], ensure_ascii=False)))
        before = self.connection.total_changes
        with self.connection:
            self.connection.executemany("""INSERT INTO articles
                (arxiv_id, publication_date, authors, title, abstract, categories)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(arxiv_id) DO NOTHING""", values)
        return self.connection.total_changes - before

    def save_scites(self, articles):
        """Refresh observed counts independently of cached arXiv metadata and scores."""
        values = []
        for article in articles:
            count, stamp = article.get("scites"), article.get("scites_fetched_at")
            if count is None or stamp is None:
                continue
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise ValueError("Invalid Scite count.")
            observed = datetime.fromisoformat(stamp)
            if observed.tzinfo is None or observed.utcoffset() is None:
                raise ValueError("Scite fetch timestamp must include a timezone.")
            # UTC ISO strings are sortable; older observations cannot overwrite newer ones.
            values.append((count, observed.astimezone(timezone.utc).isoformat(),
                           self.normalize_id(article["arxiv_id"])))
        with self.connection:
            self.connection.executemany("""UPDATE articles
                SET scites = ?, scites_fetched_at = ? WHERE arxiv_id = ?
                AND (scites_fetched_at IS NULL OR scites_fetched_at <= ?)""",
                [(count, stamp, uid, stamp) for count, stamp, uid in values])

    def cached_fetch(self, ids, fetch):
        """Appelle arXiv uniquement pour les identifiants absents."""
        ids = list(dict.fromkeys(self.normalize_id(uid) for uid in ids))
        found = {uid: value for uid in ids if (value := self.get(uid)) is not None}
        missing = [uid for uid in ids if uid not in found]
        if missing:
            metadata = fetch(missing)
            if set(missing) - metadata.keys():
                raise ValueError("Réponse arXiv incomplète ; aucun article du lot enregistré.")
            self.add_articles([metadata[uid] for uid in missing])
            found.update({uid: self.get(uid) for uid in missing})
        return found

    def register_project(self, path, profile_name=None):
        path = Path(path)
        return self.register_description(profile_name or path.stem, path.read_text(encoding='utf-8'))

    def register_description(self, name, description, expected_revision=False):
        if not isinstance(name,str) or not re.fullmatch(r'[\w-]{1,80}',name):
            raise ValueError('Use 1–80 letters, digits, underscores or hyphens for a person name.')
        if not isinstance(description,str) or not description.strip():
            raise ValueError('Research profile is empty.')
        version = hashlib.sha256((name+'\0'+description+'\0'+SCORING_VERSION).encode()).hexdigest()
        with self.connection:
            self.connection.execute('BEGIN IMMEDIATE')
            current = self.connection.execute('SELECT current_version FROM profiles WHERE name = ?', (name,)).fetchone()
            # False is reserved for explicit CLI imports; UI writes always use optimistic concurrency.
            if expected_revision is not False and (current[0] if current else None) != expected_revision:
                raise ValueError('This profile changed or already exists. Reload it before saving.')
            number = self.connection.execute('SELECT COALESCE(MAX(version_number),0)+1 FROM project_versions WHERE profile_name = ?', (name,)).fetchone()[0]
            self.connection.execute("""INSERT OR IGNORE INTO project_versions
                (version,profile_name,description,version_number,scoring_version) VALUES (?,?,?,?,?)""", (version,name,description,number,SCORING_VERSION))
            self.connection.execute("""INSERT INTO profiles VALUES (?,?) ON CONFLICT(name)
                DO UPDATE SET current_version=excluded.current_version""", (name,version))
        return version

    def profiles(self):
        return [dict(row) for row in self.connection.execute("""SELECT v.* FROM profiles p
            JOIN project_versions v ON v.version=p.current_version ORDER BY p.name""")]

    def profile_history(self, name):
        return [dict(row) for row in self.connection.execute("""SELECT version, version_number,
            description, created_at, scoring_version FROM project_versions
            WHERE profile_name=? ORDER BY version_number DESC""",(name,))]

    def annotate(self, articles, version):
        for article in articles:
            row = self.connection.execute(
                "SELECT score, confidence, context FROM evaluations WHERE arxiv_id = ? AND project_version = ?",
                (article["arxiv_id"], version)).fetchone() if version else None
            article["score"] = row["score"] if row else None
            article["confidence"] = row["confidence"] if row else None
            article["context"] = row["context"] if row else None
            article["project_version"] = version
        return articles

    def all_articles(self, version=None, pending=False):
        if pending and not version:
            raise ValueError("Une description du projet est nécessaire pour sélectionner les articles à évaluer.")
        if pending:
            rows = self.connection.execute("""SELECT a.* FROM articles a WHERE NOT EXISTS (
                SELECT 1 FROM evaluations e WHERE e.arxiv_id = a.arxiv_id AND e.project_version = ?
                AND e.confidence IS NOT NULL AND e.context IS NOT NULL
                ) ORDER BY a.arxiv_id""", (version,))
        else:
            rows = self.connection.execute("SELECT * FROM articles ORDER BY arxiv_id")
        return self.annotate([self.decode(row) for row in rows], version)

    def save_scores(self, version, scores):
        if not self.connection.execute("SELECT 1 FROM project_versions WHERE version = ?", (version,)).fetchone():
            raise ValueError("Version de projet inconnue.")
        values = []
        for entry in scores:
            uid, score = self.normalize_id(entry["arxiv_id"]), entry["score"]
            if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 100:
                raise ValueError(f"Score attendu entre 0 et 100 pour {uid}.")
            if self.get(uid) is None:
                raise ValueError(f"Article inconnu : {uid}")
            values.append((uid, version, score))
        with self.connection:
            self.connection.executemany("""INSERT INTO evaluations(arxiv_id, project_version, score)
                VALUES (?, ?, ?) ON CONFLICT(arxiv_id, project_version) DO UPDATE
                SET score = excluded.score, confidence = NULL, context = NULL,
                probabilities = NULL, domains = NULL, scoring_version = NULL, request_id = NULL, evaluated_at = CURRENT_TIMESTAMP""", values)

    def save_evaluations(self, uid, result):
        """Une consommation réelle par appel ; plusieurs personnes peuvent partager cet appel."""
        uid = self.normalize_id(uid)
        tokens = result["input_tokens"]
        if tokens is not None and (isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0):
            raise ValueError("Invalid input token count.")
        entries = result["evaluations"]
        if not entries:
            raise ValueError("Empty evaluation response.")
        for entry in entries:
            if entry.get('domains'):
                if entry.get('scoring_version') != SCORING_VERSION:
                    raise ValueError('Unknown scoring version.')
                ids = []
                for domain in entry['domains']:
                    ids.append(domain['id'])
                    calculated = metric(domain['probabilities'])
                    if not math.isclose(domain['score'],calculated['score'],abs_tol=1e-9):
                        raise ValueError('Area score does not match its probabilities.')
                    for field in ('confidence','context'):
                        value = domain[field]
                        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not 0<=value<=1:
                            raise ValueError(f'Invalid area {field}.')
                if len(set(ids)) != len(ids) or not math.isclose(entry['score'],max(d['score'] for d in entry['domains']),abs_tol=1e-9):
                    raise ValueError('Invalid maximum area score.')
            for key, maximum in (("score", 100), ("confidence", 1), ("context", 1)):
                value = entry[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= maximum:
                    raise ValueError(f"Invalid {key}.")
        with self.connection:
            cursor = self.connection.execute(
                "INSERT INTO model_requests(arxiv_id, model, input_tokens) VALUES (?, ?, ?)",
                (uid, result["model"], tokens))
            for entry in entries:
                self.connection.execute("""INSERT INTO evaluations
                    (arxiv_id, project_version, score, confidence, context, probabilities, request_id, domains, scoring_version)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(arxiv_id, project_version) DO UPDATE SET
                    score = excluded.score, confidence = excluded.confidence,
                    context = excluded.context, probabilities = excluded.probabilities,
                    request_id = excluded.request_id, domains = excluded.domains, scoring_version = excluded.scoring_version, evaluated_at = CURRENT_TIMESTAMP""",
                    (uid, entry["version"], entry["score"], entry["confidence"], entry["context"],
                     json.dumps(entry["probabilities"]), cursor.lastrowid,
                     json.dumps(entry["domains"]) if entry.get("domains") else None, entry.get("scoring_version")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("articles.sqlite3"))
    sub = parser.add_subparsers(dest="command", required=True)
    imp = sub.add_parser("import-json", help="Importer un ancien export, sans requête réseau.")
    imp.add_argument("file", type=Path)
    for name in ("export", "pending"):
        cmd = sub.add_parser(name, help="Exporter la base" if name == "export" else "Articles sans score pour cette description")
        cmd.add_argument("--project", type=Path, required=(name == "pending"))
        cmd.add_argument("--output", type=Path, required=True)
    register = sub.add_parser("register-project", help="Enregistrer une version de la description Markdown.")
    register.add_argument("--project", type=Path, required=True)
    scores = sub.add_parser("scores", help="Importer des scores explicitement associés à une version.")
    scores.add_argument("file", type=Path)
    args = parser.parse_args()
    store = None
    try:
        store = ArticleStore(args.db)
        if args.command == "import-json":
            data = json.loads(args.file.read_text(encoding="utf-8"))
            print(f"{store.add_articles(data['articles'])} nouvel(s) article(s) importé(s).")
        elif args.command == "scores":
            data = json.loads(args.file.read_text(encoding="utf-8"))
            store.save_scores(data["project_version"], data["scores"])
            print(f"{len(data['scores'])} score(s) enregistré(s).")
        elif args.command == "register-project":
            version = store.register_project(args.project)
            print(f"Version du projet : {version}")
        else:
            version = store.register_project(args.project, args.project.stem) if args.project else None
            data = {"profile_name": args.project.stem if args.project else None,
                    "score_scale": 100,
                    "project_version": version,
                    "articles": store.all_articles(version, args.command == "pending")}
            args.output.parent.mkdir(parents=True, exist_ok=True)
            temp = args.output.with_suffix(args.output.suffix + ".tmp")
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temp.replace(args.output)
            print(f"{len(data['articles'])} article(s) exporté(s) dans {args.output}.")
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"Erreur : {exc}\n")
    finally:
        if store:
            store.close()


if __name__ == "__main__":
    main()
