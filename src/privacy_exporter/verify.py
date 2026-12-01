"""Post-export checks: row counts, joins, pseudonym collisions, leak scan.

The leak scan looks for the ORIGINAL values of every column whose rule is not 'keep'
inside the exported files. It is evidence, not proof: it only finds values that appear
verbatim (case-insensitive), not re-identification through combinations of kept columns.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import duckdb

from .policy import Policy
from .schema import ensure_covered, other_schemas, qident, read_schema

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
DEFAULT_MIN_LEN = 4


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""


def _sensitive_values(
    src: duckdb.DuckDBPyConnection, policy: Policy, min_len: int
) -> tuple[set[str], int]:
    """Distinct original values of non-'keep' columns (as text), and how many were too short."""
    values: set[str] = set()
    skipped = 0
    for table, rules in policy.tables.items():
        for col, rule in rules.items():
            if rule.kind == "keep":
                continue
            rows = src.execute(
                f"SELECT DISTINCT {qident(col)} FROM {qident(table)} "
                f"WHERE {qident(col)} IS NOT NULL"
            ).fetchall()
            for (v,) in rows:
                s = str(v).strip()
                if len(s) >= min_len:
                    values.add(s)
                elif s:
                    skipped += 1
    return values, skipped


def _compile(values: set[str]) -> re.Pattern[str] | None:
    if not values:
        return None
    ordered = sorted((v.casefold() for v in values), key=len, reverse=True)
    return re.compile("|".join(re.escape(v) for v in ordered))


def verify(
    source: Path,
    output: Path,
    policy: Policy,
    csv_dir: Path | None = None,
    min_len: int = DEFAULT_MIN_LEN,
) -> list[Check]:
    checks: list[Check] = []
    src = duckdb.connect(str(source), read_only=True)
    out = duckdb.connect(str(output), read_only=True)
    try:
        schema, _ = read_schema(src)
        ensure_covered(schema, policy, other_schemas(src))
        checks += _row_counts(src, out, schema)
        checks += _collisions(src, out, policy)
        checks += _joins(src, out, policy)
        values, skipped = _sensitive_values(src, policy, min_len)
        checks.append(_cell_scan(out, values, skipped, min_len))
        files = [output, output.with_name(output.name + ".wal")]
        if csv_dir is not None:
            files += sorted(csv_dir.glob("*.csv"))
        checks.append(_byte_scan(files, values))
        checks.append(_email_pattern_scan(out))
    finally:
        src.close()
        out.close()
    return checks


def _count(con: duckdb.DuckDBPyConnection, sql: str) -> int:
    row = con.execute(sql).fetchone()
    assert row is not None
    return int(row[0])


def _row_counts(
    src: duckdb.DuckDBPyConnection,
    out: duckdb.DuckDBPyConnection,
    schema: dict[str, list[tuple[str, str]]],
) -> list[Check]:
    bad = []
    for table in schema:
        a = _count(src, f"SELECT count(*) FROM {qident(table)}")
        try:
            b = _count(out, f"SELECT count(*) FROM {qident(table)}")
        except duckdb.Error:
            bad.append(f"{table}: missing in output")
            continue
        if a != b:
            bad.append(f"{table}: {a} source rows vs {b} output rows")
    return [Check("row counts match", not bad, "; ".join(bad))]


def _collisions(
    src: duckdb.DuckDBPyConnection, out: duckdb.DuckDBPyConnection, policy: Policy
) -> list[Check]:
    bad = []
    n = 0
    for table, rules in policy.tables.items():
        for col, rule in rules.items():
            if rule.kind not in {"pseudonym", "email"}:
                continue
            n += 1
            qo = f"SELECT count(DISTINCT {qident(col)}) FROM {qident(table)}"
            # The email rule trims and lower-cases before hashing, so originals that differ
            # only in case or surrounding whitespace map to one pseudonym on purpose.
            qs = (
                f"SELECT count(DISTINCT lower(trim({qident(col)}))) FROM {qident(table)}"
                if rule.kind == "email"
                else qo
            )
            a, b = _count(src, qs), _count(out, qo)
            if a != b:
                bad.append(f"{table}.{col}: {a} distinct originals became {b} distinct pseudonyms")
    return [Check(f"no pseudonym collisions ({n} columns)", not bad, "; ".join(bad))]


def _joins(
    src: duckdb.DuckDBPyConnection, out: duckdb.DuckDBPyConnection, policy: Policy
) -> list[Check]:
    checks = []
    for rel in policy.relations:
        c, cc = qident(rel.child_table), qident(rel.child_column)
        p, pc = qident(rel.parent_table), qident(rel.parent_column)
        join = f"SELECT count(*) FROM {c} c JOIN {p} p ON c.{cc} = p.{pc}"
        orphan = (
            f"SELECT count(*) FROM {c} c WHERE c.{cc} IS NOT NULL "
            f"AND NOT EXISTS (SELECT 1 FROM {p} p WHERE p.{pc} = c.{cc})"
        )
        sj, oj = _count(src, join), _count(out, join)
        so, oo = _count(src, orphan), _count(out, orphan)
        ok = sj == oj and so == oo
        detail = f"joined rows source={sj} output={oj}; orphans source={so} output={oo}"
        checks.append(Check(f"join {rel.label()}", ok, detail))
    if not policy.relations:
        checks.append(Check("join checks", True, "no relations declared in the policy"))
    return checks


def _cell_scan(
    out: duckdb.DuckDBPyConnection, values: set[str], skipped: int, min_len: int
) -> Check:
    pattern = _compile(values)
    exact = {v.casefold() for v in values}
    hits: dict[str, int] = {}
    tables = [
        r[0]
        for r in out.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'main' AND table_type = 'BASE TABLE'"
        ).fetchall()
    ]
    for table in tables:
        cols = out.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'main' AND table_name = ?",
            [table],
        ).fetchall()
        for col, dtype in cols:
            for (v,) in out.execute(f"SELECT {qident(col)} FROM {qident(table)}").fetchall():
                if v is None:
                    continue
                text = str(v).strip().casefold()
                found = text in exact or (
                    dtype == "VARCHAR" and pattern is not None and pattern.search(text) is not None
                )
                if found:
                    key = f"{table}.{col}"
                    hits[key] = hits.get(key, 0) + 1
    note = f" ({skipped} values shorter than {min_len} chars were not scanned)" if skipped else ""
    if hits:
        where = ", ".join(f"{k} x{n}" for k, n in sorted(hits.items()))
        return Check("leak scan, cells", False, f"original values found in: {where}")
    return Check("leak scan, cells", True, f"{len(values)} original values searched{note}")


def _byte_scan(files: list[Path], values: set[str]) -> Check:
    needles = [v.lower().encode("utf-8") for v in values]
    scanned, hits = [], []
    for f in files:
        if not f.is_file():
            continue
        data = f.read_bytes().lower()
        scanned.append(f.name)
        n = sum(1 for nd in needles if nd in data)
        if n:
            hits.append(f"{f.name}: {n} original values")
    if hits:
        return Check("leak scan, raw bytes", False, "; ".join(hits))
    return Check(
        "leak scan, raw bytes", True, f"{len(needles)} values searched in {', '.join(scanned)}"
    )


def _email_pattern_scan(out: duckdb.DuckDBPyConnection) -> Check:
    hits: dict[str, int] = {}
    tables = [
        r[0]
        for r in out.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'main' AND table_type = 'BASE TABLE'"
        ).fetchall()
    ]
    for table in tables:
        cols = out.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'main' AND table_name = ? AND data_type = 'VARCHAR'",
            [table],
        ).fetchall()
        for (col,) in cols:
            for (v,) in out.execute(f"SELECT {qident(col)} FROM {qident(table)}").fetchall():
                if v is None:
                    continue
                for m in EMAIL_RE.finditer(v):
                    if not m.group(1).lower().endswith(".invalid"):
                        hits[f"{table}.{col}"] = hits.get(f"{table}.{col}", 0) + 1
    if hits:
        where = ", ".join(f"{k} x{n}" for k, n in sorted(hits.items()))
        return Check("no email-shaped values left", False, f"found in: {where}")
    return Check("no email-shaped values left", True, "")
