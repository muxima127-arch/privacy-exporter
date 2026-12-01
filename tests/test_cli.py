from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from make_demo_db import build
from privacy_exporter.cli import main

DEMO_POLICY = Path(__file__).parent.parent / "demo" / "policy.toml"
KEY_ENV = "PRIVACY_EXPORTER_KEY"


def run(*args: str) -> int:
    return main([str(a) for a in args])


def test_demo_end_to_end(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(KEY_ENV, "synthetic-test-key-for-ci-0001")
    src, out = tmp_path / "shop.duckdb", tmp_path / "masked.duckdb"
    build(src)
    assert run("check", "--db", src, "--policy", DEMO_POLICY) == 0
    assert (
        run(
            "export",
            "--db",
            src,
            "--policy",
            DEMO_POLICY,
            "--out",
            out,
            "--csv-dir",
            tmp_path / "csv",
        )
        == 0
    )
    assert (
        run(
            "verify",
            "--db",
            src,
            "--policy",
            DEMO_POLICY,
            "--out",
            out,
            "--csv-dir",
            tmp_path / "csv",
        )
        == 0
    )
    assert "6/6 checks passed" in capsys.readouterr().out


def test_new_column_exits_2_and_names_the_column(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(KEY_ENV, "synthetic-test-key-for-ci-0001")
    src, out = tmp_path / "shop.duckdb", tmp_path / "masked.duckdb"
    build(src, new_column=True)
    assert run("export", "--db", src, "--policy", DEMO_POLICY, "--out", out) == 2
    err = capsys.readouterr().err
    assert "BLOCKED" in err and "customers.loyalty_card" in err
    assert not out.exists()


def test_missing_key_exits_3(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(KEY_ENV, raising=False)
    src = tmp_path / "shop.duckdb"
    build(src)
    code = run("export", "--db", src, "--policy", DEMO_POLICY, "--out", tmp_path / "o.duckdb")
    assert code == 3
    assert "no key" in capsys.readouterr().err


def test_verify_exit_1_on_leak(tmp_path, monkeypatch):
    monkeypatch.setenv(KEY_ENV, "synthetic-test-key-for-ci-0001")
    src, out = tmp_path / "shop.duckdb", tmp_path / "masked.duckdb"
    build(src)
    run("export", "--db", src, "--policy", DEMO_POLICY, "--out", out)
    original = (
        duckdb.connect(str(src), read_only=True)
        .execute("SELECT email FROM customers LIMIT 1")
        .fetchone()[0]
    )
    con = duckdb.connect(str(out))
    con.execute("UPDATE orders SET note = ? WHERE order_id LIKE 'ord_%'", [original])
    con.close()
    assert run("verify", "--db", src, "--policy", DEMO_POLICY, "--out", out) == 1


def test_bad_policy_exits_3(tmp_path, capsys):
    bad = tmp_path / "p.toml"
    bad.write_text("this is = = not toml", encoding="utf-8")
    assert run("check", "--db", tmp_path / "x.duckdb", "--policy", bad) == 3
    assert "not valid TOML" in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["--version"])
def test_version(flag, capsys):
    with pytest.raises(SystemExit) as e:
        main([flag])
    assert e.value.code == 0


def test_missing_output_file_exits_3_without_traceback(tmp_path, capsys):
    src = tmp_path / "shop.duckdb"
    build(src)
    code = run("verify", "--db", src, "--policy", DEMO_POLICY, "--out", tmp_path / "nope.duckdb")
    err = capsys.readouterr().err
    assert code == 3
    assert "Traceback" not in err and err.startswith("error:")
    assert str(tmp_path) not in err


def test_corrupt_source_exits_3(tmp_path, capsys):
    bad = tmp_path / "bad.duckdb"
    bad.write_text("not a database", encoding="utf-8")
    assert run("check", "--db", bad, "--policy", DEMO_POLICY) == 3
    assert "Traceback" not in capsys.readouterr().err


def test_output_dir_missing_exits_3(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(KEY_ENV, "synthetic-test-key-for-ci-0001")
    src = tmp_path / "shop.duckdb"
    build(src)
    out = tmp_path / "no_such_dir" / "o.duckdb"
    assert run("export", "--db", src, "--policy", DEMO_POLICY, "--out", out) == 3
    assert "Traceback" not in capsys.readouterr().err


def test_key_file_option_works_and_gives_same_result_as_env(tmp_path, monkeypatch):
    monkeypatch.delenv(KEY_ENV, raising=False)
    keyfile = tmp_path / "key.txt"
    keyfile.write_text("synthetic-test-key-for-ci-0001\n", encoding="utf-8")
    src = tmp_path / "shop.duckdb"
    build(src)
    a, b = tmp_path / "a.duckdb", tmp_path / "b.duckdb"
    assert (
        run("export", "--db", src, "--policy", DEMO_POLICY, "--out", a, "--key-file", keyfile) == 0
    )
    monkeypatch.setenv(KEY_ENV, "synthetic-test-key-for-ci-0001")
    assert run("export", "--db", src, "--policy", DEMO_POLICY, "--out", b) == 0
    q = "SELECT customer_id FROM customers ORDER BY 1"
    ra = duckdb.connect(str(a), read_only=True).execute(q).fetchall()
    rb = duckdb.connect(str(b), read_only=True).execute(q).fetchall()
    assert ra == rb and ra


def test_short_key_in_key_file_exits_3(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(KEY_ENV, raising=False)
    keyfile = tmp_path / "key.txt"
    keyfile.write_text("short", encoding="utf-8")
    src = tmp_path / "shop.duckdb"
    build(src)
    code = run(
        "export", "--db", src, "--policy", DEMO_POLICY, "--out", tmp_path / "o.duckdb",
        "--key-file", keyfile,
    )  # fmt: skip
    assert code == 3
    assert "too short" in capsys.readouterr().err
