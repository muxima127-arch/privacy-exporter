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
