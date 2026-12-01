"""Create a small SYNTHETIC two-table DuckDB database for the demo.

All names, emails, phones and ids are generated from fixed lists and a seeded RNG.
Nothing here comes from real people. Run:

    python demo/make_demo_db.py demo/work/shop.duckdb [--with-new-column]
"""

from __future__ import annotations

import argparse
import datetime as dt
import random
from pathlib import Path

import duckdb

FIRST = ["Alma", "Bruno", "Clara", "Dario", "Elisa", "Fabio", "Gina", "Hugo", "Iris", "Joel"]
LAST = ["Vasquez", "Okafor", "Lindqvist", "Marchetti", "Novak", "Yilmaz", "Kowalski", "Dubois"]
CITIES = ["Porto", "Lyon", "Gdansk", "Turin", "Bergen"]
STATUSES = ["paid", "shipped", "refunded", "pending"]
STREETS = ["Harbor Lane", "Mill Road", "Station Square", "Orchard Way"]


def build(path: Path, customers: int = 40, orders: int = 120, new_column: bool = False) -> None:
    rng = random.Random(20260101)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    con = duckdb.connect(str(path))
    extra = ", loyalty_card VARCHAR" if new_column else ""
    con.execute(
        "CREATE TABLE customers (customer_id INTEGER, full_name VARCHAR, email VARCHAR, "
        "phone VARCHAR, birth_date DATE, national_id VARCHAR, city VARCHAR" + extra + ")"
    )
    con.execute(
        "CREATE TABLE orders (order_id INTEGER, customer_id INTEGER, amount DECIMAL(10,2), "
        "status VARCHAR, shipping_address VARCHAR, note VARCHAR)"
    )
    for i in range(customers):
        cid = 100001 + i
        first, last = FIRST[i % len(FIRST)], LAST[(i * 3) % len(LAST)]
        name = f"{first} {last}"
        email = f"{first}.{last}.{cid}@mail.example.com".lower()
        phone = f"+000 555 {rng.randint(100000, 999999)}"
        born = dt.date(1960 + rng.randint(0, 45), rng.randint(1, 12), rng.randint(1, 28))
        nid = f"NID-{rng.randint(10000000, 99999999)}"
        row: list[object] = [cid, name, email, phone, born, nid, CITIES[i % len(CITIES)]]
        if new_column:
            row.append(f"LC{rng.randint(100000, 999999)}")
        con.execute(f"INSERT INTO customers VALUES ({', '.join('?' for _ in row)})", row)
    for j in range(orders):
        owner = 100001 + rng.randrange(customers)
        # Orders 7 and 19 have no customer (NULL), to test that NULL stays NULL.
        cust = None if j in (7, 19) else owner
        addr = f"{rng.randint(1, 99)} {rng.choice(STREETS)}, {rng.choice(CITIES)}"
        note = rng.choice(["", "leave at door", "gift wrap", "call before delivery"])
        con.execute(
            "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)",
            [
                900001 + j,
                cust,
                round(rng.uniform(5, 400), 2),
                rng.choice(STATUSES),
                addr,
                note,
            ],
        )
    con.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--with-new-column", action="store_true")
    a = ap.parse_args()
    build(a.out, new_column=a.with_new_column)
    print(f"wrote {a.out}")
