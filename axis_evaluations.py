"""One background worker per server, with owner-bound immutable reviews."""

from contextlib import ExitStack
import importlib.util
import math
import os
from pathlib import Path
import secrets
import threading
import time

from article_store import ArticleStore
from domain_scoring import CONTEXT_CRITERIA, CONTEXT_QUESTION, QUESTION, RUBRIC, metric
from server_store import NotFound, RevisionConflict, ServerStore


def idle() -> dict:
    return dict(status='idle', done=0, total=0, scores=0, input_tokens=0, message='')


class AxisEvaluationService:
    def __init__(self, db: Path):
        self.db = db
        self.lock = threading.Lock()
        self.reviews = {}
        self.jobs = {}
        self.active_axes = set()

    def readiness(self) -> str | None:
        if not importlib.util.find_spec('typesafe_sdk'):
            return 'Install requirements-model.txt to evaluate papers.'
        if not os.environ.get('TYPESAFE_API_KEY', '').strip():
            return 'Set TYPESAFE_API_KEY on the server to evaluate papers.'
        return None

    def client(self):
        from typesafe_sdk import TypeSafeClient
        return TypeSafeClient(timeout=60)

    def prepare(self, owner_id: int, ids: list[str], axis_ids: list[int], force: bool) -> dict:
        if not isinstance(ids, list) or not ids or not isinstance(axis_ids, list) or not axis_ids or type(force) is not bool:
            raise ValueError('Select at least one paper and one research axis.')
        ids = list(dict.fromkeys(ArticleStore.normalize_id(uid) for uid in ids))
        if not all(type(axis_id) is int for axis_id in axis_ids):
            raise ValueError('Invalid axis ID.')
        with self.lock, ServerStore(self.db) as store:
            axes = store.reviewed_axes(owner_id, list(dict.fromkeys(axis_ids)))
            articles = []
            for uid in ids:
                row = store.connection.execute('SELECT * FROM articles WHERE arxiv_id = ?', (uid,)).fetchone()
                if row is None:
                    raise NotFound('Article not found.')
                articles.append(ArticleStore.decode(row))
            if error := self.readiness():
                raise ValueError(error)
            review_id = secrets.token_urlsafe(24)
            now = time.monotonic()
            self.reviews = {key: review for key, review in self.reviews.items() if review['expires'] > now}
            self.reviews[review_id] = dict(owner_id=owner_id, axes=axes, papers=articles, force=force, expires=now + 600)
        return dict(review_id=review_id, papers=[{k: a[k] for k in ('arxiv_id', 'title')} for a in articles],
                    axes=[{k: a[k] for k in ('id', 'name', 'version_id', 'version_number')} for a in axes], force=force)

    def start(self, owner_id: int, review_id: str) -> dict:
        if not isinstance(review_id, str):
            raise ValueError('Invalid review ID.')
        with self.lock:
            review = self.reviews.get(review_id)
            if not review or review['owner_id'] != owner_id or review['expires'] <= time.monotonic():
                raise NotFound('Review not found or expired.')
            if self.active_axes:
                raise RevisionConflict('An evaluation is already running. Try again shortly.')
            del self.reviews[review_id]
            self.active_axes = {axis['id'] for axis in review['axes']}
            self.jobs[owner_id] = dict(idle(), status='running', total=len(review['papers']), message='Evaluation in progress…')
        threading.Thread(target=self.worker, args=(review,), daemon=True).start()
        return {'ok': True}

    def status(self, owner_id: int) -> dict:
        with self.lock:
            return dict(self.jobs.get(owner_id, idle()))

    def delete_axis(self, owner_id: int, axis_id: int, expected_version: int) -> None:
        with self.lock, ServerStore(self.db) as store:
            store.reviewed_axes(owner_id, [axis_id])
            if axis_id in self.active_axes:
                raise RevisionConflict('Wait for the current evaluation to finish.')
            store.delete_axis(owner_id, axis_id, expected_version)
            self.reviews = {key: review for key, review in self.reviews.items()
                            if not any(axis['id'] == axis_id for axis in review['axes'])}

    def delete_account(self, owner_id: int, confirmation: str) -> None:
        with self.lock, ServerStore(self.db) as store:
            if self.jobs.get(owner_id, {}).get('status') == 'running':
                raise RevisionConflict('Wait for this account’s current evaluation to finish.')
            store.delete_account(owner_id, confirmation)
            self.reviews = {key: review for key, review in self.reviews.items() if review['owner_id'] != owner_id}
            self.jobs.pop(owner_id, None)

    def worker(self, review: dict) -> None:
        owner_id = review['owner_id']
        status, message = 'done', 'Evaluation completed.'
        try:
            with ServerStore(self.db) as store, ExitStack() as stack:
                client, count, tokens = None, 0, 0
                for done, paper in enumerate(review['papers'], 1):
                    uid = paper['arxiv_id']
                    axes = [a for a in review['axes'] if review['force'] or not store.has_axis_result(uid, owner_id, a['id'])]
                    if axes:
                        if client is None:
                            client = stack.enter_context(self.client())
                        rows, model, input_tokens = score_axes(client, paper, axes)
                        store.save_axis_results(uid, rows, model, input_tokens)
                        count += len(rows)
                        tokens = tokens + input_tokens if tokens is not None and input_tokens is not None else None
                    with self.lock:
                        self.jobs[owner_id].update(done=done, scores=count, input_tokens=tokens)
        except Exception as exc:
            status, message = 'error', f'Evaluation failed ({type(exc).__name__}). Previously saved results are preserved.'
        finally:
            with self.lock:
                self.jobs[owner_id].update(status=status, message=message)
                self.active_axes.clear()


def score_axes(client, paper: dict, axes: list[dict]) -> tuple[list[tuple[int, dict]], str, int | None]:
    from typesafe_sdk import Noul, Score

    questions = {}
    for axis in axes:
        key = f"axis_{axis['id']}"
        instructions = dict(research_area=axis['context'], research_questions=[
            dict(id=str(index), text=text) for index, text in enumerate(axis['questions'], 1)])
        questions[key] = Score(instructions=dict(question=QUESTION, **instructions), criteria=RUBRIC)
        questions[key + '_context'] = Noul(instructions=dict(question=CONTEXT_QUESTION, **instructions), criteria=CONTEXT_CRITERIA)
    response = client.system_one(state={'title': paper['title'], 'abstract': paper['abstract']}, questions=questions)
    results = []
    for axis in axes:
        key = f"axis_{axis['id']}"
        answer, context = response.scores[key], response.nouls[key + '_context'].noul
        for value, maximum in ((answer.score, 3), (answer.confidence, 1), (context, 1)):
            if type(value) not in (int, float) or not 0 <= value <= maximum or not math.isfinite(value):
                raise ValueError('Invalid TypeSafe axis response.')
        metric(answer.probabilities)
        results.append((axis['version_id'], dict(raw_score=answer.score, confidence=answer.confidence,
                                                  context=context, probabilities=answer.probabilities)))
    return results, response.model, response.usage.input_tokens
