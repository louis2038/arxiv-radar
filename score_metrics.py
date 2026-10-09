"""Derived relevance: mean ± one standard deviation of Jev's level distribution.

This describes the model's spread across rubric levels, not a calibrated
confidence interval for a paper's true relevance. Confidence and context stay
separate indicators; neither is an independent relevance measurement.
"""
import math


def summarize(score, probabilities, levels=5):
    raw_score = score * (levels - 1) / 100
    result = {"raw_score": raw_score, "mean": score, "uncertainty": None,
              "lower": None, "upper": None}
    if probabilities is None:
        return result
    weights = {}
    for key, value in probabilities.items():
        index = int(key)
        if str(index) != str(key) or not 0 <= index < levels:
            raise ValueError("Invalid rubric level.")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("Invalid level probability.")
        weights[index] = value
    total = math.fsum(weights.values())
    # Five probabilities rounded to two decimal places can differ from 1 by
    # up to 5 * .005. Normalize for calculations, keeping API values in storage.
    rounding_tolerance = len(weights) * .005 + 1e-12
    if total <= 0 or abs(total - 1) > rounding_tolerance:
        raise ValueError(
            f"Invalid level probability total: {total:.6g}; expected 1 "
            f"within rounding tolerance ({rounding_tolerance:.3g}).")
    scale = 100 / (levels - 1)
    mean = sum(index * scale * p / total for index, p in weights.items())
    variance = sum(p / total * (index * scale - mean) ** 2 for index, p in weights.items())
    spread = math.sqrt(variance)
    result.update(mean=mean, uncertainty=spread, lower=max(0, mean-spread), upper=min(100, mean+spread))
    return result


def qualifies_for_review(summary, threshold):
    """Flag the paper when mean + spread reaches the threshold (inclusive)."""
    return summary["upper"] is not None and summary["upper"] >= threshold
