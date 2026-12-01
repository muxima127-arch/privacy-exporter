"""Command line interface.

Exit codes: 0 ok, 1 verification failed, 2 export blocked by the policy,
3 key, policy or usage error.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import duckdb

from . import __version__
from .errors import KeyMaterialError, PolicyError, PolicyViolation, PrivacyExporterError
from .exporter import check_source, export
from .keys import ENV_VAR, load_key
from .policy import load_policy
from .verify import DEFAULT_MIN_LEN, verify

EXIT_OK, EXIT_VERIFY, EXIT_BLOCKED, EXIT_USAGE = 0, 1, 2, 3


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="privacy-exporter",
        description="Masked / pseudonymized copies of DuckDB databases. "
        "Not guaranteed anonymization.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="check that the policy covers every table and column")
    c.add_argument("--db", type=Path, required=True)
    c.add_argument("--policy", type=Path, required=True)

    e = sub.add_parser("export", help="write a masked copy")
    e.add_argument("--db", type=Path, required=True, help="source DuckDB file (opened read-only)")
    e.add_argument("--policy", type=Path, required=True)
    e.add_argument("--out", type=Path, required=True, help="output DuckDB file")
    e.add_argument("--csv-dir", type=Path, help="also write one CSV per table here")
    e.add_argument("--key-file", type=Path, help=f"read the key from a file instead of ${ENV_VAR}")
    e.add_argument("--force", action="store_true", help="overwrite an existing output file")

    v = sub.add_parser("verify", help="check joins and scan the output for original values")
    v.add_argument("--db", type=Path, required=True, help="source DuckDB file")
    v.add_argument("--out", type=Path, required=True, help="exported DuckDB file")
    v.add_argument("--policy", type=Path, required=True)
    v.add_argument("--csv-dir", type=Path, help="also scan the CSV files in this directory")
    v.add_argument("--min-len", type=int, default=DEFAULT_MIN_LEN, help="shortest value to scan")
    return p


def _blocked(exc: PolicyViolation) -> int:
    print("BLOCKED: the policy does not cover this database. Nothing was written.", file=sys.stderr)
    for problem in exc.problems:
        print(f"  - {problem}", file=sys.stderr)
    print(
        "Add a rule for each item above (use 'keep' only if it is safe), then retry.",
        file=sys.stderr,
    )
    return EXIT_BLOCKED


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        policy = load_policy(args.policy)
        if args.command == "check":
            notes = check_source(args.db, policy)
            for n in notes:
                print(f"note: {n}")
            print("OK: every table and column in the source has a rule.")
            return EXIT_OK
        if args.command == "export":
            key = load_key(args.key_file)
            res = export(args.db, args.out, policy, key, args.csv_dir, args.force)
            for n in res.notes:
                print(f"note: {n}")
            for table, count in res.rows.items():
                print(f"exported {table}: {count} rows")
            if res.dropped_columns:
                print("dropped columns: " + ", ".join(res.dropped_columns))
            print(f"wrote {args.out}")
            for f in res.csv_files:
                print(f"wrote {f}")
            return EXIT_OK
        checks = verify(args.db, args.out, policy, args.csv_dir, args.min_len)
        for c in checks:
            status = "PASS" if c.passed else "FAIL"
            print(f"{status}  {c.name}" + (f": {c.detail}" if c.detail else ""))
        failed = [c for c in checks if not c.passed]
        print(f"{len(checks) - len(failed)}/{len(checks)} checks passed")
        return EXIT_VERIFY if failed else EXIT_OK
    except PolicyViolation as exc:
        return _blocked(exc)
    except (KeyMaterialError, PolicyError, PrivacyExporterError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except (duckdb.Error, OSError) as exc:
        # A missing, corrupt or unwritable database is a usage error (3), not a failed
        # verification (1). The engine message is not printed because it contains full paths.
        print(
            f"error: cannot use a database file ({type(exc).__name__}): check that the --db and "
            "--out paths exist, are DuckDB files and are readable or writable",
            file=sys.stderr,
        )
        return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
