"""Export: read a source DuckDB file, write a transformed copy."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

from .errors import PrivacyExporterError
from .policy import Policy
from .schema import ensure_covered, other_schemas, qident, read_schema
from .transforms import make_transform, output_type

BATCH = 5000


@dataclass
class ExportResult:
    rows: dict[str, int] = field(default_factory=dict)
    dropped_columns: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    csv_files: list[Path] = field(default_factory=list)


def check_source(source: Path, policy: Policy) -> list[str]:
    """Raise PolicyViolation when the policy does not cover the source. Return notes."""
    con = duckdb.connect(str(source), read_only=True)
    try:
        schema, notes = read_schema(con)
        ensure_covered(schema, policy, other_schemas(con))
    finally:
        con.close()
    return notes


def export(
    source: Path,
    out: Path,
    policy: Policy,
    key: bytes,
    csv_dir: Path | None = None,
    force: bool = False,
) -> ExportResult:
    """Write a masked copy of `source` to `out`.

    The coverage check runs first and nothing is written when it fails. The copy is built
    in a temporary file next to `out` and renamed at the end, so a failed run leaves no
    half-written output behind.
    """
    if not source.is_file():
        raise PrivacyExporterError(f"source database not found: {source}")
    if out.resolve() == source.resolve():
        raise PrivacyExporterError("output path is the same as the source path")
    if out.exists() and not force:
        raise PrivacyExporterError(f"output exists: {out} (use --force to overwrite)")

    result = ExportResult()
    src = duckdb.connect(str(source), read_only=True)
    tmp = out.with_name(out.name + ".tmp")
    for stale in (tmp, tmp.with_name(tmp.name + ".wal")):
        stale.unlink(missing_ok=True)
    try:
        schema, result.notes = read_schema(src)
        ensure_covered(schema, policy, other_schemas(src))
        if csv_dir is not None:
            for table in schema:
                _check_csv_name(table)

        dst = duckdb.connect(str(tmp))
        try:
            for table, cols in schema.items():
                rules = policy.tables[table]
                kept = [(c, t) for c, t in cols if rules[c].kind != "drop"]
                result.dropped_columns += [
                    f"{table}.{c}" for c, _ in cols if rules[c].kind == "drop"
                ]
                if not kept:
                    raise PrivacyExporterError(f"table '{table}' would have no columns left")
                ddl = ", ".join(f"{qident(c)} {output_type(rules[c], t)}" for c, t in kept)
                dst.execute(f"CREATE TABLE {qident(table)} ({ddl})")
                fns = [make_transform(rules[c], key, policy.pseudonym_length) for c, _ in kept]
                select = ", ".join(qident(c) for c, _ in kept)
                cur = src.execute(f"SELECT {select} FROM {qident(table)}")
                insert = f"INSERT INTO {qident(table)} VALUES ({', '.join('?' for _ in kept)})"
                n = 0
                while batch := cur.fetchmany(BATCH):
                    dst.executemany(
                        insert, [[f(v) for f, v in zip(fns, row, strict=True)] for row in batch]
                    )
                    n += len(batch)
                result.rows[table] = n
            dst.execute("CHECKPOINT")
        finally:
            dst.close()
    except BaseException:
        for leftover in (tmp, tmp.with_name(tmp.name + ".wal")):
            leftover.unlink(missing_ok=True)
        raise
    finally:
        src.close()

    os.replace(tmp, out)
    if csv_dir is not None:
        result.csv_files = write_csv(out, csv_dir, list(result.rows))
    return result


def _check_csv_name(table: str) -> None:
    if table in {".", ".."} or Path(table).name != table or "\\" in table or "\0" in table:
        raise PrivacyExporterError(
            f"table name {table!r} cannot be used as a CSV file name; export without --csv-dir"
        )


def write_csv(db: Path, csv_dir: Path, tables: list[str]) -> list[Path]:
    for table in tables:
        _check_csv_name(table)
    csv_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db), read_only=True)
    paths: list[Path] = []
    try:
        for table in tables:
            target = csv_dir / f"{table}.csv"
            safe = str(target).replace("'", "''")
            con.execute(f"COPY {qident(table)} TO '{safe}' (HEADER, DELIMITER ',')")
            paths.append(target)
    finally:
        con.close()
    return paths
