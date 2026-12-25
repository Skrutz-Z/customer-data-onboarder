"""Match the customer's columns to the target schema, using headers and values together."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

import numpy as np
from scipy.optimize import linear_sum_assignment

from .formats import infer_format, is_null
from .schema import Field

# Chosen on the development headers only (see evaluate.py), then frozen.
ACCEPT_SCORE = 0.75
ACCEPT_MARGIN = 0.10
SUGGEST_SCORE = 0.15  # low: a needless question is cheaper than a silently dropped column
ENUM_SCORE = 0.90
MIN_FIT = 0.60  # below this share of parseable values, the column cannot be this field

ABBREVIATIONS = {
    "acct": "account", "amt": "amount", "bal": "balance", "client": "customer",
    "cnt": "count", "cust": "customer", "ctry": "country", "dt": "date", "mail": "email",
    "mob": "mobile", "nbr": "number",
    "no": "number", "nr": "number", "num": "number", "ord": "order", "ph": "phone",
    "qty": "quantity", "tel": "telephone",
}  # fmt: skip
# Words that say what kind of value it is, not which one. "Phone No." is still the phone, while
# "Manager Email" is not the customer's email.
GENERIC = frozenset("address amount code count date id name number".split())
GENERIC_WEIGHT = 0.3
STOPWORDS = frozenset({"the", "of", "a", "is", "field", "value", "in"})


def tokens(name: str) -> list[str]:
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", name).lower().replace("e-mail", "email")
    words = [ABBREVIATIONS.get(w, w) for w in re.findall(r"[^\W\d_]+|\d+", name)]
    return [w for w in words if w not in STOPWORDS]


def name_similarity(header: str, field: Field) -> float:
    """1.0 for an exact match up to case, punctuation, abbreviations and word order."""
    return max(_similarity(tokens(header), tokens(n)) for n in (field.name, *field.aliases))


def _similarity(a: list[str], b: list[str]) -> float:
    if not a or not b:
        return 0.0
    if "".join(a) == "".join(b):
        return 1.0

    def coverage(xs: list[str], ys: list[str]) -> float:
        weights = [GENERIC_WEIGHT if x in GENERIC else 1.0 for x in xs]
        best = [max(SequenceMatcher(None, x, y).ratio() for y in ys) for x in xs]
        matched = sum(w * b for w, b in zip(weights, best, strict=True) if b >= 0.75)
        return matched / sum(weights)

    forward, backward = coverage(a, b), coverage(b, a)
    return 2 * forward * backward / (forward + backward) if forward + backward else 0.0


@dataclass(frozen=True)
class Match:
    field: str
    column: str | None
    status: str  # accepted, review, or missing (optional fields only)
    score: float
    reason: str


def score_matrix(
    columns: dict[str, list[str]], fields: list[Field], use_names: bool, use_values: bool
) -> np.ndarray:
    scores = np.zeros((len(columns), len(fields)))
    for i, (header, values) in enumerate(columns.items()):
        sample = [v for v in values if not is_null(v)][:500]
        for j, field in enumerate(fields):
            name = name_similarity(header, field) if use_names else 0.0
            if not use_values:
                scores[i, j] = name
                continue
            fit = infer_format(sample, field).fit if sample else 0.0
            # Exports do contain duplicate records, so only heavy repetition rules out a key.
            if field.unique and sample and len(set(sample)) < 0.5 * len(sample):
                fit = 0.0
            if fit < MIN_FIT:
                continue
            if field.type == "text":
                fit *= 0.5  # anything is valid text, so it is weak evidence
            scores[i, j] = 0.8 * name + 0.2 * fit if use_names else fit
            # A column made up of this field's own allowed values identifies itself.
            if field.type == "enum" and len({v.lower() for v in sample}) >= 2:
                scores[i, j] = max(scores[i, j], ENUM_SCORE * fit)
    return scores


def match_columns(
    columns: dict[str, list[str]],
    fields: list[Field],
    *,
    use_names: bool = True,
    use_values: bool = True,
    accept: float = ACCEPT_SCORE,
    margin: float = ACCEPT_MARGIN,
) -> list[Match]:
    """One-to-one matching. Weak or contested matches are suggestions for a person to review."""
    headers = list(columns)
    scores = score_matrix(columns, fields, use_names, use_values)
    rows, cols = linear_sum_assignment(-scores)
    chosen = {int(c): int(r) for r, c in zip(rows, cols, strict=True)}
    matches: list[Match] = []
    for j, field in enumerate(fields):
        i = chosen.get(j)
        if i is None or scores[i, j] < SUGGEST_SCORE:
            matches.append(Match(field.name, None, "missing", 0.0, "no plausible column"))
            continue
        score = float(scores[i, j])
        rivals = [(scores[k, j], headers[k]) for k in range(len(headers)) if k != i]
        rivals += [(scores[i, k], fields[k].name) for k in range(len(fields)) if k != j]
        rival_score, rival = max(rivals, default=(0.0, ""))
        if score < accept:
            status, reason = "review", "weak match"
        elif score - rival_score < margin:
            status, reason = "review", f"too close to {rival!r}"
        else:
            status, reason = "accepted", "clear match"
        matches.append(Match(field.name, headers[i], status, round(score, 3), reason))

    # A field is safely missing only if every column that could hold it is firmly taken.
    taken = {m.column for m in matches if m.status == "accepted"}
    for j, field in enumerate(fields):
        if matches[j].status == "missing":
            possible = [h for i, h in enumerate(headers) if scores[i, j] >= SUGGEST_SCORE]
            if field.required or any(h not in taken for h in possible):
                matches[j] = Match(field.name, None, "review", 0.0, "could be one of the others")
    return matches
