from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import pytest

from privacy_exporter.policy import Policy, parse_policy

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "demo"))

KEY = b"test-key-0123456789-abcdef"  # synthetic test key, not a secret

POLICY_DICT = {
    "relations": [{"child": "orders.customer_id", "parent": "customers.customer_id"}],
    "tables": {
        "customers": {
            "columns": {
                "customer_id": {"rule": "pseudonym", "namespace": "customer"},
                "full_name": {"rule": "drop"},
                "email": {"rule": "email"},
                "birth_date": {"rule": "year_only"},
                "national_id": {"rule": "mask_tail", "keep_last": 2},
                "city": {"rule": "keep"},
            }
        },
        "orders": {
            "columns": {
                "order_id": {"rule": "pseudonym", "namespace": "order"},
                "customer_id": {"rule": "pseudonym", "namespace": "customer"},
                "amount": {"rule": "keep"},
                "address": {"rule": "constant", "value": "REDACTED"},
            }
        },
    },
}


@pytest.fixture
def policy() -> Policy:
    return parse_policy(POLICY_DICT)


@pytest.fixture
def source_db(tmp_path: Path) -> Path:
    path = tmp_path / "src.duckdb"
    con = duckdb.connect(str(path))
    con.execute(
        "CREATE TABLE customers (customer_id INTEGER, full_name VARCHAR, email VARCHAR, "
        "birth_date DATE, national_id VARCHAR, city VARCHAR)"
    )
    con.execute(
        "CREATE TABLE orders (order_id INTEGER, customer_id INTEGER, amount DECIMAL(10,2), "
        "address VARCHAR)"
    )
    con.execute(
        "INSERT INTO customers VALUES "
        "(100001, 'Alma Vasquez', 'alma.vasquez@mail.example.com', DATE '1984-05-17', "
        "'NID-12345678', 'Porto'),"
        "(100002, 'Bruno Okafor', 'bruno.okafor@mail.example.com', DATE '1971-11-02', "
        "'NID-87654321', 'Lyon'),"
        "(100003, 'Clara Novak', NULL, NULL, NULL, 'Turin')"
    )
    con.execute(
        "INSERT INTO orders VALUES "
        "(900001, 100001, 10.50, '12 Harbor Lane'),"
        "(900002, 100001, 20.00, '12 Harbor Lane'),"
        "(900003, 100002, 5.25, '3 Mill Road'),"
        "(900004, NULL, 99.99, '8 Orchard Way')"
    )
    con.close()
    return path
