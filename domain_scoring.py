"""Versioned area rubric and nonlinear level weights (0, 10, 50, 100)."""
import hashlib
import json
import math

WEIGHTS = [0, 10, 50, 100]
RUBRIC = [
 "The abstract describes a contribution outside this research area, with no identifiable connection to its listed questions.",
 "The contribution concerns this research area, but no specific connection to a listed question is identifiable from the abstract.",
 "The contribution has an identifiable connection to at least one listed question, but the abstract does not report a result directly answering it.",
 "The abstract reports a result that directly answers at least part of a listed question, under assumptions relevant to that question. An answer may be a bound, counterexample, or impossibility result.",
]
QUESTION = "Based on the abstract, what is the relationship between the paper's reported contribution and this research area and its listed open questions?"
CONTEXT_QUESTION = 'Do the abstract and the area description provide enough information to assess the contribution against the listed research questions?'
CONTEXT_CRITERIA = {
 'true': 'The contribution and research questions are specific enough to assess their relationship, including a clear lack of relevance.',
 'false': 'Missing information about the contribution, assumptions, or research questions prevents this assessment.',
}
SPEC = dict(format='areas-v1', rubric=RUBRIC, question=QUESTION, context_question=CONTEXT_QUESTION,
            context_criteria=CONTEXT_CRITERIA, weights=WEIGHTS, aggregation='max-mean; winning-area-spread')
SCORING_VERSION = hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()


def metric(probabilities, level_weights=WEIGHTS):
    if not isinstance(probabilities, dict) or not probabilities:
        raise ValueError('Missing area probabilities.')
    weights = {}
    for key, value in probabilities.items():
        index = int(key)
        if str(index) != str(key) or index not in range(4):
            raise ValueError('Invalid area level.')
        if isinstance(value, bool) or not isinstance(value, (int,float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError('Invalid area probability.')
        weights[index] = value
    total = math.fsum(weights.values())
    if total <= 0 or abs(total-1) > len(weights)*.005+1e-12:
        raise ValueError(f'Invalid area probability total: {total:.6g}.')
    p = [weights.get(i,0)/total for i in range(4)]
    mean = sum(v*w for v,w in zip(p,level_weights))
    spread = math.sqrt(sum(v*(w-mean)**2 for v,w in zip(p,level_weights)))
    return dict(score=mean, mean=mean, uncertainty=spread, lower=max(0,mean-spread),
                upper=min(100,mean+spread), s1=sum(p[1:]), s2=sum(p[2:]), s3=p[3])


def aggregate(domains):
    if not domains:
        raise ValueError('No domain evaluations.')
    winner = max(domains, key=lambda d:d['score'])
    return {**winner, 'winning_domain':winner['id'], 'domains':domains, 'scoring_version':SCORING_VERSION}
