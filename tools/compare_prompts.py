"""Offline preparation and resumable API experiment; production SQLite stays read-only."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from score_articles import RUBRIC, load_environment
from score_metrics import summarize

DIRECT = [
    "The reported results concern a different problem, with no identifiable bearing on a listed research question.",
    "The reported results concern related scientific objects, but do not address a listed research question or an identifiable part of it.",
    "The reported results address an identifiable part of a listed research question, or address it under assumptions that require a substantive change to the profile's setting.",
    "The reported results provide an answer, bound, counterexample, or limitation directly applicable to a listed research question in the profile's setting.",
]
METHODS = [
    "No method, technique, or reusable result is identifiable as applicable to a task described in the profile.",
    "The paper uses a related methodological approach, but no concrete transfer to a task in the profile is identifiable.",
    "An identifiable method or result could support a specific task in the profile, but requires substantive adaptation.",
    "An identifiable method or result applies to a specific task in the profile with compatible assumptions and little adaptation.",
]
LEGACY_QUESTION = "How closely does the paper's scientific contribution match the research questions described in `research_profile`?"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def save(path, value):
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    temp.replace(path)


def questions(original, candidate):
    def score(question, profile, criteria):
        return dict(type='score', instructions=dict(question=question, research_profile=profile), criteria=criteria)
    result = {
        'legacy_control': score(LEGACY_QUESTION, original, RUBRIC),
        'profile_control': score(LEGACY_QUESTION, candidate, RUBRIC),
        'direct': score("Based on the title and abstract, how directly do the paper's reported results address at least one current research question in the profile, considering its setting and assumptions?", candidate, DIRECT),
        'methods': score("Based on the title and abstract, how applicable is a method, technique, or reusable result presented in the paper to a concrete task or bottleneck described in the research profile?", candidate, METHODS),
    }
    for axis, assessment in [('direct', 'direct relevance to the current research questions and their setting'),
                             ('methods', "methodological applicability to the profile's stated tasks")]:
        result[axis + '_context'] = dict(type='noul', instructions={
            'question': f'Do the title, abstract, and research profile provide enough information to assess {assessment}?',
            'research_profile': candidate,
        }, criteria={
            'true': f'The provided information is specific enough to assess {assessment}, including a clear lack of applicability.',
            'false': f'Key information about the contribution, assumptions, or research needs is missing, so {assessment} cannot be assessed.',
        })
    return result


def prepare(args):
    original = args.original.read_text()
    version = hashlib.sha256((args.person + '\0' + original).encode()).hexdigest()
    candidate = args.candidate.read_text()
    if not candidate.strip():
        raise ValueError('Candidate profile is empty.')
    with sqlite3.connect(args.db.resolve().as_uri() + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute('''SELECT a.*, e.score, e.confidence, e.context, e.probabilities,
            e.evaluated_at, r.model FROM evaluations e JOIN articles a USING(arxiv_id)
            LEFT JOIN model_requests r ON r.id=e.request_id
            WHERE e.project_version=? ORDER BY e.score DESC, a.arxiv_id LIMIT ?''',
            (version, args.limit)).fetchall()
    if not rows:
        raise ValueError('No saved evaluations match this exact original profile version.')
    papers = [dict(row) for row in rows]
    for paper in papers:
        for key in ('authors', 'categories', 'probabilities'):
            paper[key] = json.loads(paper[key]) if paper[key] else None
    definitions = questions(original, candidate)
    manifest = dict(schema_version=1, created_at=datetime.now(timezone.utc).isoformat(),
                    person=args.person, profile_version=version, original_profile=original,
                    candidate_profile=candidate, question_version=digest(definitions),
                    model=args.model, selection='Highest stored scores for exact current profile; ties by arXiv ID.',
                    questions=definitions, papers=papers)
    manifest['experiment_id'] = digest(manifest)
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.output / 'manifest.json'
    if path.exists():
        raise ValueError('Manifest exists. Use a new output directory to prepare a different experiment.')
    save(path, manifest)
    for paper in papers:
        print(f"{paper['arxiv_id']}: {paper['score']:.2f} — {paper['title']}")
    print(f'Prepared {len(papers)} papers, {len(definitions)} questions per call. No API call made.')


def response_metrics(raw, definitions):
    result = {}
    for name, definition in definitions.items():
        answer = raw['answers'][name]
        if definition['type'] == 'noul':
            result[name] = answer['noul']
            continue
        count = len(definition['criteria'])
        normalized = answer['score'] * 100 / (count - 1)
        entry = dict(raw_score=answer['score'], score=normalized, confidence=answer['confidence'],
                     probabilities=answer['probabilities'])
        try:
            entry['distribution'] = summarize(normalized, answer['probabilities'], levels=count)
        except ValueError as exc:
            # Keep the paid raw response even when the derived spread is unavailable.
            entry['distribution_error'] = str(exc)
        result[name] = entry
    return result


def report(directory, manifest):
    rows = []
    for paper in manifest['papers']:
        path = directory / (paper['arxiv_id'].replace('/', '_') + '.json')
        if not path.exists():
            continue
        saved = json.loads(path.read_text())
        if saved['experiment_id'] != manifest['experiment_id']:
            raise ValueError('Result belongs to a different experiment.')
        rows.append(dict(arxiv_id=paper['arxiv_id'], title=paper['title'], abstract=paper['abstract'],
                         old_score=paper['score'], old_confidence=paper['confidence'], old_context=paper['context'],
                         old_model=paper['model'], model=saved['response']['model'],
                         usage=saved['response']['usage'],
                         results=response_metrics(saved['response'], manifest['questions'])))
    save(directory / 'comparison.json', rows)
    lines = ['# Louis: exploratory prompt comparison', '',
             f"Model requested: `{manifest['model']}`. Experiment: `{manifest['experiment_id']}`.", '',
             'Scores below are raw API expectations rescaled to 100 (legacy: 0–4; new axes: 0–3). They measure different constructs.', '',
             '| arXiv | Saved legacy | Legacy rerun | Legacy + restructured profile | Direct | Methods |',
             '|---|---:|---:|---:|---:|---:|']
    for row in rows:
        r = row['results']
        lines.append(f"| {row['arxiv_id']} | {row['old_score']:.1f} | " + ' | '.join(f"{r[k]['score']:.1f}" for k in ('legacy_control','profile_control','direct','methods')) + ' |')
    for row in rows:
        r = row['results']
        lines += ['', f"## {row['arxiv_id']} — {row['title']}", '',
                  f"https://arxiv.org/abs/{row['arxiv_id']}", '', row['abstract'], '',
                  '| Axis | Score / 100 | Confidence | Context sufficiency |', '|---|---:|---:|---:|']
        for axis in ('direct','methods'):
            lines.append(f"| {axis} | {r[axis]['score']:.1f} | {r[axis]['confidence']:.2f} | {r[axis+'_context']:.2f} |")
    tokens = [r['usage'].get('input_tokens') for r in rows]
    lines += ['', f"Completed: {len(rows)}/{len(manifest['papers'])}. Reported input tokens: {sum(tokens) if all(t is not None for t in tokens) else 'unknown'}.", '',
              'Exploratory top-score sample only: no negatives, no human ground truth, no repeated trials. This does not establish improved accuracy or recall.',
              'The profile explicitly names one selected paper, which may favor it. The two controls help separate rerun variation from profile restructuring. Neither changes production scores.']
    (directory / 'comparison.md').write_text('\n'.join(lines) + '\n')
    return rows


def run(args):
    from typesafe_sdk import TypeSafeClient, Score, Noul
    from typesafe_sdk._core.retry import RetryPolicy
    manifest = json.loads((args.output / 'manifest.json').read_text())
    identity = dict(manifest)
    expected = identity.pop('experiment_id')
    if digest(identity) != expected:
        raise ValueError('Manifest changed after preparation. Prepare a new experiment.')
    defs = manifest['questions']
    built = {key: (Score if d['type'] == 'score' else Noul)(instructions=d['instructions'], criteria=d['criteria'])
             for key, d in defs.items()}
    load_environment()
    with TypeSafeClient(model=manifest['model'], timeout=60, retry=RetryPolicy(max_retries=0)) as client:
        for index, paper in enumerate(manifest['papers'], 1):
            path = args.output / (paper['arxiv_id'].replace('/', '_') + '.json')
            if path.exists():
                print(f"Reusing saved response: {paper['arxiv_id']}", flush=True)
                continue
            response = client.system_one(state={k:paper[k] for k in ('title','abstract')}, questions=built)
            save(path, dict(experiment_id=expected, fetched_at=datetime.now(timezone.utc).isoformat(),
                            response=response.raw_http_response.json()))
            report(args.output, manifest)
            print(f"{index}/{len(manifest['papers'])} saved: {paper['arxiv_id']}; input tokens: {response.usage.input_tokens}", flush=True)
    rows = report(args.output, manifest)
    print(f"Comparison saved: {args.output / 'comparison.md'} ({len(rows)} papers)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['prepare','run','report'])
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--db', type=Path, default=ROOT/'articles.sqlite3')
    parser.add_argument('--person', default='louis')
    parser.add_argument('--original', type=Path, default=ROOT/'prompts/louis.md')
    parser.add_argument('--candidate', type=Path)
    parser.add_argument('--model', default='jev-1.14.0')
    parser.add_argument('--limit', type=int, default=5)
    args = parser.parse_args()
    if args.command == 'prepare' and (not args.candidate or not 1 <= args.limit <= 20):
        parser.error('prepare requires --candidate and a limit between 1 and 20.')
    try:
        if args.command == 'prepare':
            prepare(args)
        elif args.command == 'run':
            run(args)
        else:
            report(args.output, json.loads((args.output/'manifest.json').read_text()))
    except Exception as exc:
        # Never print HTTP headers or authentication details.
        parser.exit(1, f"Experiment stopped ({type(exc).__name__}). Saved responses can be resumed.\n")


if __name__ == '__main__':
    main()
