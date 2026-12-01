from __future__ import annotations

import duckdb

from conftest import KEY
from privacy_exporter.exporter import export
from privacy_exporter.verify import verify


def by_name(checks):
    return {c.name.split(" (")[0]: c for c in checks}


def test_clean_export_passes_all_checks(source_db, policy, tmp_path):
    out = tmp_path / "out.duckdb"
    export(source_db, out, policy, KEY, csv_dir=tmp_path / "csv")
    checks = verify(source_db, out, policy, tmp_path / "csv")
    assert all(c.passed for c in checks), [c for c in checks if not c.passed]
    assert "join orders.customer_id -> customers.customer_id" in by_name(checks)


def test_leaked_original_value_is_detected(source_db, policy, tmp_path):
    out = tmp_path / "out.duckdb"
    export(source_db, out, policy, KEY)
    con = duckdb.connect(str(out))
    con.execute("UPDATE orders SET address = 'ship to Alma Vasquez' WHERE amount = 5.25")
    con.close()
    checks = by_name(verify(source_db, out, policy))
    assert not checks["leak scan, cells"].passed
    assert "orders.address" in checks["leak scan, cells"].detail
    assert "Vasquez" not in checks["leak scan, cells"].detail  # the report must not echo the value


def test_leak_found_in_csv_bytes(source_db, policy, tmp_path):
    out = tmp_path / "out.duckdb"
    export(source_db, out, policy, KEY, csv_dir=tmp_path / "csv")
    with (tmp_path / "csv" / "orders.csv").open("a", encoding="utf-8") as fh:
        fh.write("NID-87654321\n")
    checks = by_name(verify(source_db, out, policy, tmp_path / "csv"))
    assert not checks["leak scan, raw bytes"].passed
    assert "orders.csv" in checks["leak scan, raw bytes"].detail


def test_broken_join_is_detected(source_db, policy, tmp_path):
    out = tmp_path / "out.duckdb"
    export(source_db, out, policy, KEY)
    con = duckdb.connect(str(out))
    con.execute("UPDATE orders SET customer_id = 'cus_unknown' WHERE amount = 20.00")
    con.close()
    checks = by_name(verify(source_db, out, policy))
    assert not checks["join orders.customer_id -> customers.customer_id"].passed


def test_row_count_mismatch_is_detected(source_db, policy, tmp_path):
    out = tmp_path / "out.duckdb"
    export(source_db, out, policy, KEY)
    con = duckdb.connect(str(out))
    con.execute("DELETE FROM orders WHERE amount = 99.99")
    con.close()
    assert not by_name(verify(source_db, out, policy))["row counts match"].passed


def test_email_shaped_value_in_kept_column_is_flagged(source_db, policy, tmp_path):
    out = tmp_path / "out.duckdb"
    export(source_db, out, policy, KEY)
    con = duckdb.connect(str(out))
    con.execute("UPDATE customers SET city = 'write to x@corp.test' WHERE city = 'Lyon'")
    con.close()
    assert not by_name(verify(source_db, out, policy))["no email-shaped values left"].passed


def test_short_values_are_reported_as_not_scanned(source_db, policy, tmp_path):
    out = tmp_path / "out.duckdb"
    export(source_db, out, policy, KEY)
    con = duckdb.connect(str(source_db))
    con.execute("INSERT INTO customers VALUES (7, 'Al', 'e@x.co', NULL, 'N1', 'Bergen')")
    con.close()
    # source changed after export, so only look at the scan wording
    out2 = tmp_path / "out2.duckdb"
    export(source_db, out2, policy, KEY)
    detail = by_name(verify(source_db, out2, policy))["leak scan, cells"].detail
    assert "not scanned" in detail


def test_emails_differing_only_in_case_do_not_fail_collision_check(tmp_path):
    from privacy_exporter.policy import parse_policy

    src = tmp_path / "s.duckdb"
    con = duckdb.connect(str(src))
    con.execute("CREATE TABLE t (email VARCHAR)")
    con.execute("INSERT INTO t VALUES ('Ann@Mail.Example.com'), (' ann@mail.example.com ')")
    con.close()
    pol = parse_policy({"tables": {"t": {"columns": {"email": {"rule": "email"}}}}})
    out = tmp_path / "o.duckdb"
    export(src, out, pol, KEY)
    checks = verify(src, out, pol)
    assert by_name(checks)["no pseudonym collisions"].passed
