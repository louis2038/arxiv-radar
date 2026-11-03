"""Évaluer un article pour plusieurs profils via le SDK officiel TypeSafe."""
import argparse
import importlib.util
import math
import os
from pathlib import Path

from article_store import ArticleStore
from research_profiles import parse_profile, revision
from domain_scoring import RUBRIC as AREA_RUBRIC, QUESTION, CONTEXT_QUESTION, CONTEXT_CRITERIA, SCORING_VERSION, metric, aggregate

# Cinq niveaux descriptifs : Jev retourne une position de 0 à 4.
RUBRIC = [
    "The paper studies a different scientific problem with no identifiable connection to the research profile.",
    "The paper shares a broad research area, but its contribution does not address the profile's research questions.",
    "The paper presents a method or result that could be applied indirectly to a research question in the profile.",
    "The paper's main contribution directly addresses a research question in the profile.",
    "The paper's main contribution addresses the central research problem described in the profile.",
]
MIN_CONFIDENCE = 0.5
MIN_CONTEXT = 0.7



def load_environment():
    """Lit le .env du projet ; les variables du shell restent prioritaires."""
    path = Path(__file__).resolve().parent / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            if separator and key.strip() in {"TYPESAFE_API_KEY", "TYPESAFE_DEFAULT_MODEL"}:
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def load_profiles(store, directory):
    store.import_profiles_once(directory)
    profiles = []
    for row in store.profiles():
        # A rubric change gets an immutable version too, without calling the API.
        if row['scoring_version'] != SCORING_VERSION:
            store.register_description(row['profile_name'],row['description'])
            row = next(r for r in store.profiles() if r['profile_name']==row['profile_name'])
        try:
            domains, error = parse_profile(row['description']), None
        except ValueError as exc:
            domains, error = [], str(exc)
        profiles.append(dict(name=row['profile_name'], version=row['version'],
                             version_number=row['version_number'], description=row['description'],
                             revision=row['version'], domains=domains, error=error,
                             versions=store.profile_history(row['profile_name'])))
    return profiles


def readiness():
    load_environment()
    if not importlib.util.find_spec("typesafe_sdk"):
        return "Install requirements-model.txt in this Python environment."
    if not os.environ.get("TYPESAFE_API_KEY", "").strip():
        return "Set TYPESAFE_API_KEY in the project .env file, then restart the interface."
    return None


def score_article(client, article, profiles):
    from typesafe_sdk import Noul, Score
    questions, parsed = {}, []
    for i, profile in enumerate(profiles):
        domains = parse_profile(profile['description'])
        parsed.append(domains)
        for domain in domains:
            key = f"person_{i}_{domain['id']}"
            context = dict(research_area=domain['description'], research_questions=domain['questions'])
            questions[key] = Score(instructions=dict(question=QUESTION, **context), criteria=AREA_RUBRIC)
            questions[key+'_context'] = Noul(instructions=dict(question=CONTEXT_QUESTION, **context), criteria=CONTEXT_CRITERIA)
    response = client.system_one(state={'title':article['title'], 'abstract':article['abstract']}, questions=questions)
    result = []
    for i, (profile, domains) in enumerate(zip(profiles,parsed)):
        evaluated = []
        for domain in domains:
            key = f"person_{i}_{domain['id']}"
            answer = response.scores[key]
            context = response.nouls[key+'_context'].noul
            for value, maximum in ((answer.score,3),(answer.confidence,1),(context,1)):
                if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not 0 <= value <= maximum:
                    raise ValueError('Invalid TypeSafe area response.')
            evaluated.append({**domain, **metric(answer.probabilities), 'raw_score':answer.score,
                              'confidence':answer.confidence, 'context':context, 'probabilities':answer.probabilities})
        result.append(dict(aggregate(evaluated), version=profile['version']))
    return {'evaluations':result,'input_tokens':response.usage.input_tokens,'model':response.model}


def evaluate(store, articles, profiles, force=False, progress=None):
    """Conserve chaque article terminé ; une erreur n'efface pas les résultats précédents."""
    error = readiness()
    if error:
        raise ValueError(error)
    from typesafe_sdk import TypeSafeClient
    completed, input_tokens, tokens_available = 0, 0, True
    with TypeSafeClient(timeout=60) as client:
        for index, article in enumerate(articles):
            targets = [p for p in profiles if force or not store.connection.execute(
                """SELECT 1 FROM evaluations e JOIN project_versions v ON v.version=e.project_version
                   WHERE e.arxiv_id = ? AND v.profile_name = ?
                   AND e.confidence IS NOT NULL AND e.context IS NOT NULL AND e.domains IS NOT NULL""",
                (article["arxiv_id"], p["name"])).fetchone()]
            if targets:
                result = score_article(client, article, targets)
                store.save_evaluations(article["arxiv_id"], result)
                completed += len(result["evaluations"])
                if result["input_tokens"] is None:
                    tokens_available = False
                else:
                    input_tokens += result["input_tokens"]
            if progress:
                progress(index + 1, len(articles), completed, input_tokens if tokens_available else None)
    return completed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("articles.sqlite3"))
    parser.add_argument("--prompts", type=Path, default=Path("prompts"))
    parser.add_argument("--persons", nargs="+", required=True)
    parser.add_argument("--ids", nargs="+", required=True)
    parser.add_argument("--force", action="store_true", help="Recalculer les scores déjà présents.")
    args = parser.parse_args()
    store = ArticleStore(args.db)
    try:
        available = {p["name"]: p for p in load_profiles(store, args.prompts)}
        if set(args.persons) - available.keys():
            raise ValueError("Profil inconnu.")
        articles = [store.get(uid) for uid in dict.fromkeys(args.ids)]
        if any(a is None for a in articles):
            raise ValueError("Article absent de la base.")
        count = evaluate(store, articles, [available[n] for n in dict.fromkeys(args.persons)], args.force,
                         lambda done, total, scores, tokens: print(f"{done}/{total} papers; {scores} evaluations saved; input tokens: {tokens if tokens is not None else 'unavailable'}.", flush=True))
        print(f"Terminé : {count} scores.")
    except Exception as exc:
        # Ne pas afficher les réponses HTTP du SDK : elles peuvent contenir le contexte envoyé.
        parser.exit(1, f"Erreur : {exc if isinstance(exc, ValueError) else type(exc).__name__}\n")
    finally:
        store.close()


if __name__ == "__main__":
    main()
