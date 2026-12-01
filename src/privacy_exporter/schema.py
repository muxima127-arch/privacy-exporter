"""Schema introspection and the policy coverage check that blocks the export."""

from __future__ import annotations

import duckdb

from .errors import PolicyViolation
from .policy import Policy
from .transforms import type_problem

Schema = dict[str, list[tuple[str, str]]]  # table -> [(column, data_type)] in order


def qident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def read_schema(con: duckdb.DuckDBPyConnection) -> tuple[Schema, list[str]]:
    """Return base tables of schema main, plus notes about things that are not exported."""
    notes: list[str] = []
    rows = con.execute(
        "SELECT table_name, table_type FROM information_schema.tables "
        "WHERE table_catalog = current_database() AND table_schema = 'main' ORDER BY table_name"
    ).fetchall()
    schema: Schema = {}
    for name, ttype in rows:
        if ttype != "BASE TABLE":
            notes.append(f"view '{name}' is not exported")
            continue
        cols = con.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_catalog = current_database() AND table_schema = 'main' "
            "AND table_name = ? ORDER BY ordinal_position",
            [name],
        ).fetchall()
        schema[name] = [(c, t) for c, t in cols]
    return schema, notes


def other_schemas(con: duckdb.DuckDBPyConnection) -> list[str]:
    rows = con.execute(
        "SELECT DISTINCT table_schema FROM information_schema.tables "
        "WHERE table_catalog = current_database() "
        "AND table_schema NOT IN ('main', 'information_schema', 'pg_catalog') "
        "ORDER BY table_schema"
    ).fetchall()
    return [r[0] for r in rows]


def coverage_problems(schema: Schema, policy: Policy, extra_schemas: list[str]) -> list[str]:
    """Every difference between the source schema and the policy, as readable messages."""
    problems: list[str] = []
    for s in extra_schemas:
        problems.append(f"schema '{s}' has tables but only schema 'main' is supported")
    for table, cols in schema.items():
        rules = policy.tables.get(table)
        if rules is None:
            problems.append(f"table '{table}' has no policy")
            continue
        for col, ctype in cols:
            rule = rules.get(col)
            if rule is None:
                problems.append(f"column '{table}.{col}' has no policy")
                continue
            msg = type_problem(rule, ctype)
            if msg:
                problems.append(f"column '{table}.{col}': {msg}")
        known = {c for c, _ in cols}
        for col in rules:
            if col not in known:
                problems.append(f"policy names column '{table}.{col}' which is not in the source")
    for table in policy.tables:
        if table not in schema:
            problems.append(f"policy names table '{table}' which is not in the source")
    problems.extend(relation_problems(schema, policy))
    return problems


def relation_problems(schema: Schema, policy: Policy) -> list[str]:
    problems: list[str] = []
    for rel in policy.relations:
        ends = []
        for table, col in (
            (rel.child_table, rel.child_column),
            (rel.parent_table, rel.parent_column),
        ):
            rule = policy.tables.get(table, {}).get(col)
            exists = any(c == col for c, _ in schema.get(table, []))
            if rule is None or not exists:
                problems.append(f"relation {rel.label()}: '{table}.{col}' does not exist")
            ends.append(rule)
        child, parent = ends
        if child is None or parent is None:
            continue
        if child.kind == "keep" and parent.kind == "keep":
            continue
        same_ns = (
            child.kind == "pseudonym"
            and parent.kind == "pseudonym"
            and child.namespace == parent.namespace
        )
        if not same_ns:
            problems.append(
                f"relation {rel.label()}: both columns must be 'keep' or 'pseudonym' with the "
                f"same namespace, otherwise joins break (found {child.kind} / {parent.kind})"
            )
        elif child.params.get("prefix", "") != parent.params.get("prefix", ""):
            problems.append(
                f"relation {rel.label()}: both pseudonym columns must use the same prefix, "
                "otherwise joins break"
            )
    return problems


def ensure_covered(schema: Schema, policy: Policy, extra_schemas: list[str]) -> None:
    problems = coverage_problems(schema, policy, extra_schemas)
    if problems:
        raise PolicyViolation(problems)
