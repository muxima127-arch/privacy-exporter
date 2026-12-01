"""Per-rule value transforms and the SQL type each rule produces."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

from .keys import pseudonym
from .policy import Rule

Transform = Callable[[Any], Any]

EMAIL_DOMAIN = "example.invalid"
DATE_TYPES = ("DATE", "TIMESTAMP")


def output_type(rule: Rule, source_type: str) -> str:
    """SQL type of the column in the exported copy."""
    if rule.kind in {"pseudonym", "email", "mask_tail", "constant"}:
        return "VARCHAR"
    if rule.kind == "year_only":
        return "DATE"
    return source_type  # keep, null


def type_problem(rule: Rule, source_type: str) -> str | None:
    """Return a message when a rule cannot be applied to a column of this type."""
    if rule.kind == "year_only" and not source_type.startswith(DATE_TYPES):
        return f"rule 'year_only' needs a DATE or TIMESTAMP column, found {source_type}"
    return None


def make_transform(rule: Rule, key: bytes, length: int) -> Transform:
    """Build the function applied to each source value. NULL always stays NULL."""
    kind = rule.kind
    p = rule.params

    def wrap(fn: Transform) -> Transform:
        return lambda v: None if v is None else fn(v)

    if kind == "keep":
        return lambda v: v
    if kind == "null":
        return lambda _v: None
    if kind == "constant":
        const = p["value"]
        return lambda _v: const
    if kind == "pseudonym":
        ns, prefix = p["namespace"], p.get("prefix", "")
        return wrap(lambda v: prefix + pseudonym(key, ns, str(v), length))
    if kind == "email":
        prefix = p.get("prefix", "user_")
        return wrap(
            lambda v: (
                f"{prefix}{pseudonym(key, 'email', str(v).strip().lower(), length)}@{EMAIL_DOMAIN}"
            )
        )
    if kind == "mask_tail":
        keep_last: int = p.get("keep_last", 0)
        mask: str = p.get("mask_char", "*")

        def mask_tail(v: Any) -> str:
            s = str(v)
            if len(s) <= keep_last:  # too short to show any part without leaking all of it
                return mask * len(s)
            visible = s[len(s) - keep_last :] if keep_last else ""
            return mask * (len(s) - keep_last) + visible

        return wrap(mask_tail)
    if kind == "year_only":
        return wrap(lambda v: dt.date(v.year, 1, 1))
    raise ValueError(f"no transform for rule {kind!r}")  # unreachable after policy validation
