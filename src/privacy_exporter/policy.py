"""Policy file (TOML) loading and validation."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import PolicyError

RULE_KINDS = {
    "keep",
    "drop",
    "null",
    "constant",
    "pseudonym",
    "email",
    "mask_tail",
    "year_only",
}


@dataclass(frozen=True)
class Rule:
    kind: str
    params: dict[str, Any] = field(default_factory=dict)

    @property
    def namespace(self) -> str | None:
        ns = self.params.get("namespace")
        return ns if isinstance(ns, str) else None


@dataclass(frozen=True)
class Relation:
    child_table: str
    child_column: str
    parent_table: str
    parent_column: str

    def label(self) -> str:
        return f"{self.child_table}.{self.child_column} -> {self.parent_table}.{self.parent_column}"


@dataclass(frozen=True)
class Policy:
    tables: dict[str, dict[str, Rule]]
    relations: list[Relation]
    pseudonym_length: int = 16


def _split_ref(ref: object, what: str) -> tuple[str, str]:
    if not isinstance(ref, str) or ref.count(".") != 1:
        raise PolicyError(f"relation {what} must look like 'table.column', got {ref!r}")
    table, column = ref.split(".")
    if not table or not column:
        raise PolicyError(f"relation {what} must look like 'table.column', got {ref!r}")
    return table, column


def _parse_rule(table: str, column: str, raw: object) -> Rule:
    where = f"{table}.{column}"
    if not isinstance(raw, dict) or "rule" not in raw:
        raise PolicyError(f"{where}: expected an inline table with a 'rule' key")
    kind = raw["rule"]
    if kind not in RULE_KINDS:
        raise PolicyError(f"{where}: unknown rule {kind!r}; known: {sorted(RULE_KINDS)}")
    params = {k: v for k, v in raw.items() if k != "rule"}
    if kind == "pseudonym":
        ns = params.get("namespace")
        if not isinstance(ns, str) or not ns:
            raise PolicyError(f"{where}: rule 'pseudonym' needs a non-empty 'namespace'")
    if kind == "constant" and not isinstance(params.get("value"), str):
        raise PolicyError(f"{where}: rule 'constant' needs a string 'value'")
    if kind == "mask_tail":
        n = params.get("keep_last", 0)
        if not isinstance(n, int) or isinstance(n, bool) or n < 0:
            raise PolicyError(f"{where}: 'keep_last' must be an integer >= 0")
        mc = params.get("mask_char", "*")
        if not isinstance(mc, str) or len(mc) != 1:
            raise PolicyError(f"{where}: 'mask_char' must be a single character")
    for opt in ("prefix",):
        if opt in params and not isinstance(params[opt], str):
            raise PolicyError(f"{where}: '{opt}' must be a string")
    return Rule(kind, params)


def parse_policy(data: dict[str, Any]) -> Policy:
    settings = data.get("settings", {})
    length = settings.get("pseudonym_length", 16)
    if not isinstance(length, int) or isinstance(length, bool) or not 8 <= length <= 64:
        raise PolicyError("settings.pseudonym_length must be an integer between 8 and 64")

    tables: dict[str, dict[str, Rule]] = {}
    for tname, tbody in data.get("tables", {}).items():
        cols = tbody.get("columns") if isinstance(tbody, dict) else None
        if not isinstance(cols, dict) or not cols:
            raise PolicyError(f"table {tname!r}: needs a [tables.{tname}.columns] section")
        tables[tname] = {c: _parse_rule(tname, c, r) for c, r in cols.items()}
    if not tables:
        raise PolicyError("policy defines no tables")

    relations = []
    for i, rel in enumerate(data.get("relations", [])):
        ct, cc = _split_ref(rel.get("child"), f"#{i + 1} child")
        pt, pc = _split_ref(rel.get("parent"), f"#{i + 1} parent")
        relations.append(Relation(ct, cc, pt, pc))
    return Policy(tables, relations, length)


def load_policy(path: Path) -> Policy:
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    except OSError as exc:
        raise PolicyError(f"cannot read policy: {exc.strerror}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise PolicyError(f"policy is not valid TOML: {exc}") from exc
    return parse_policy(data)
