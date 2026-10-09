"""Scite observation maturity and freshness; maturity is fixed at fetch time."""
from datetime import date, datetime, timezone


def scite_indicator(article, now=None):
    count, stamp = article.get("scites"), article.get("scites_fetched_at")
    if count is None or not stamp:
        return None
    fetched = datetime.fromisoformat(stamp).astimezone(timezone.utc)
    now = now or datetime.now(timezone.utc)
    publication = date.fromisoformat(article["date"])
    paper_age = max(0, (fetched.date() - publication).days)
    fetch_age = max(0, int((now - fetched).total_seconds() // 86400))
    maturity = "A" if paper_age >= 10 else "B" if paper_age >= 3 else "C"
    label = f"{count} - {maturity}" + (f"-{fetch_age}d" if maturity != "A" else "")
    return {"label": label, "maturity": maturity, "fetch_age_days": fetch_age,
            "paper_age_at_fetch_days": paper_age,
            "tooltip": f"{count} Scites · fetched {fetched.isoformat()} · "
                       f"paper age at fetch: {paper_age} days · "
                       "C: under 3 days; B: 3–9 days; A: 10 days or more. "
                       "Maturity is a heuristic, not a guarantee of stable counts."}
