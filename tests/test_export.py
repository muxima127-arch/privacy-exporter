from __future__ import annotations

import copy
from pathlib import Path

import duckdb
import pytest

from conftest import KEY, POLICY_DICT
from privacy_exporter.errors import PolicyViolation, PrivacyExporterError
from privacy_exporter.exporter import check_source, export
from privacy_exporter.policy import parse_policy


def rows(path: Path, sql: str):
    con = duckdb.connect(str(path), read_only=True)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_export_preserves_joins_and_hides_originals(source_db, policy, tmp_path):
    out = tmp_path / "out.duckdb"
    res = export(source_db, out, policy, KEY)
    assert res.rows == {"customers": 3, "orders": 4}
    assert res.dropped_columns == ["customers.full_name"]

    join = "SELECT count(*) FROM orders o JOIN customers c ON o.customer_id = c.customer_id"
    assert rows(source_db, join) == rows(out, join) == [(3,)]
    per_customer = (
        "SELECT count(*) FROM orders o JOIN customers c ON o.customer_id = c.customer_id "
        "GROUP BY c.customer_id ORDER BY 1"
    )
    assert rows(source_db, per_customer) == rows(out, per_customer) == [(1,), (2,)]

    dump = str(rows(out, "SELECT * FROM customers") + rows(out, "SELECT * FROM orders"))
    for original in ["Alma", "Vasquez", "100001", "900001", "NID-1234", "Harbor", "1984-05-17"]:
        assert original not in dump
    assert "full_name" not in [c[0] for c in rows(out, "DESCRIBE customers")]


def test_null_foreign_key_stays_null(source_db, policy, tmp_path):
    out = tmp_path / "out.duckdb"
    export(source_db, out, policy, KEY)
    assert rows(out, "SELECT count(*) FROM orders WHERE customer_id IS NULL") == [(1,)]
    assert rows(out, "SELECT email FROM customers WHERE city = 'Turin'") == [(None,)]


def test_same_key_same_pseudonyms_other_key_different(source_db, policy, tmp_path):
    a, b, c = (tmp_path / n for n in ("a.duckdb", "b.duckdb", "c.duckdb"))
    export(source_db, a, policy, KEY)
    export(source_db, b, policy, KEY)
    export(source_db, c, policy, b"another-test-key-9876543210")
    q = "SELECT customer_id FROM customers ORDER BY city"
    assert rows(a, q) == rows(b, q)
    assert rows(a, q) != rows(c, q)


def test_new_column_blocks_export_and_writes_nothing(source_db, policy, tmp_path):
    con = duckdb.connect(str(source_db))
    con.execute("ALTER TABLE customers ADD COLUMN loyalty_card VARCHAR")
    con.close()
    out = tmp_path / "out.duckdb"
    with pytest.raises(PolicyViolation) as exc:
        export(source_db, out, policy, KEY)
    assert exc.value.problems == ["column 'customers.loyalty_card' has no policy"]
    assert not out.exists()
    assert not list(tmp_path.glob("out.duckdb*"))


def test_new_table_blocks_export(source_db, policy, tmp_path):
    con = duckdb.connect(str(source_db))
    con.execute("CREATE TABLE audit_log (who VARCHAR)")
    con.close()
    with pytest.raises(PolicyViolation, match="table 'audit_log' has no policy"):
        check_source(source_db, policy)


def test_stale_policy_entries_block(source_db, tmp_path):
    data = copy.deepcopy(POLICY_DICT)
    data["tables"]["customers"]["columns"]["ghost"] = {"rule": "keep"}
    data["tables"]["refunds"] = {"columns": {"id": {"rule": "keep"}}}
    with pytest.raises(PolicyViolation) as exc:
        export(source_db, tmp_path / "o.duckdb", parse_policy(data), KEY)
    msgs = " | ".join(exc.value.problems)
    assert "customers.ghost" in msgs and "table 'refunds'" in msgs


def test_relation_with_different_rules_blocks(source_db, tmp_path):
    data = copy.deepcopy(POLICY_DICT)
    data["tables"]["orders"]["columns"]["customer_id"] = {"rule": "pseudonym", "namespace": "other"}
    with pytest.raises(PolicyViolation, match="joins break"):
        export(source_db, tmp_path / "o.duckdb", parse_policy(data), KEY)


def test_year_only_on_text_column_blocks(source_db, tmp_path):
    data = copy.deepcopy(POLICY_DICT)
    data["tables"]["customers"]["columns"]["city"] = {"rule": "year_only"}
    with pytest.raises(PolicyViolation, match="year_only"):
        export(source_db, tmp_path / "o.duckdb", parse_policy(data), KEY)


def test_refuses_overwrite_and_same_path(source_db, policy, tmp_path):
    out = tmp_path / "out.duckdb"
    export(source_db, out, policy, KEY)
    with pytest.raises(PrivacyExporterError, match="exists"):
        export(source_db, out, policy, KEY)
    export(source_db, out, policy, KEY, force=True)
    with pytest.raises(PrivacyExporterError, match="same"):
        export(source_db, source_db, policy, KEY, force=True)


def test_source_is_not_modified(source_db, policy, tmp_path):
    before = rows(source_db, "SELECT * FROM customers ORDER BY customer_id")
    export(source_db, tmp_path / "o.duckdb", policy, KEY)
    assert rows(source_db, "SELECT * FROM customers ORDER BY customer_id") == before


def test_views_are_skipped_with_a_note(source_db, policy, tmp_path):
    con = duckdb.connect(str(source_db))
    con.execute("CREATE VIEW v AS SELECT city FROM customers")
    con.close()
    res = export(source_db, tmp_path / "o.duckdb", policy, KEY)
    assert res.notes == ["view 'v' is not exported"]


def test_csv_files_written(source_db, policy, tmp_path):
    res = export(source_db, tmp_path / "o.duckdb", policy, KEY, csv_dir=tmp_path / "csv")
    assert sorted(p.name for p in res.csv_files) == ["customers.csv", "orders.csv"]
    assert "customer_id" in (tmp_path / "csv" / "orders.csv").read_text()


def test_relation_with_same_namespace_but_different_prefix_blocks(source_db, tmp_path):
    data = copy.deepcopy(POLICY_DICT)
    data["tables"]["customers"]["columns"]["customer_id"]["prefix"] = "cus_"
    data["tables"]["orders"]["columns"]["customer_id"]["prefix"] = "c_"
    out = tmp_path / "o.duckdb"
    with pytest.raises(PolicyViolation, match="prefix"):
        export(source_db, out, parse_policy(data), KEY)
    assert not out.exists()


def test_relation_with_same_namespace_and_same_prefix_is_accepted(source_db, tmp_path):
    data = copy.deepcopy(POLICY_DICT)
    for t in ("customers", "orders"):
        data["tables"][t]["columns"]["customer_id"]["prefix"] = "cus_"
    export(source_db, tmp_path / "o.duckdb", parse_policy(data), KEY)


def test_table_name_cannot_escape_csv_dir(tmp_path):
    src = tmp_path / "s.duckdb"
    con = duckdb.connect(str(src))
    con.execute('CREATE TABLE "../escape" (a VARCHAR)')
    con.close()
    pol = parse_policy({"tables": {"../escape": {"columns": {"a": {"rule": "keep"}}}}})
    csv_dir = tmp_path / "work" / "csv"
    out = tmp_path / "o.duckdb"
    with pytest.raises(PrivacyExporterError, match="table name"):
        export(src, out, pol, KEY, csv_dir=csv_dir)
    assert not out.exists()
    assert not (tmp_path / "work" / "escape.csv").exists()
