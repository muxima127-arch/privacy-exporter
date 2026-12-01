# privacy-exporter

Prepare masked or pseudonymized copies of DuckDB databases for testing, using per-column
rules. Identifiers are replaced the same way in every table, so joins keep working. If the
source gains a column that has no rule, the export is blocked.

This is masking and pseudonymization. It is not guaranteed anonymization and it does not make
you GDPR compliant by itself. See [Limitations](#limitations).

Status: early prototype (v0.1.0). Not production-ready.

## The problem

Developers and QA need a database that looks like production: same tables, same relations,
realistic volumes. Copying production data into a test machine moves personal data to a place
with weaker controls. Two things usually go wrong:

1. A one-off script masks the columns somebody remembered. Months later a migration adds a
   column (a loyalty card number, a second email) and the next copy leaks it silently.
2. Each table is masked on its own, so `orders.customer_id` no longer matches
   `customers.customer_id` and the test data is useless for anything with a join.

privacy-exporter makes the policy cover every column (or refuse to run) and makes related
columns share one pseudonym space.

## Install

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/) (or any venv plus `pip install -e .`).

```sh
uv sync                       # installs from uv.lock into .venv
source .venv/bin/activate
```

Without uv: `python3 -m venv .venv && . .venv/bin/activate && pip install -e . pytest ruff mypy`
(this path ignores the lockfile).

## Commands

```text
privacy-exporter check   --db SRC --policy POLICY
privacy-exporter export  --db SRC --policy POLICY --out OUT [--csv-dir DIR] [--key-file F] [--force]
privacy-exporter verify  --db SRC --policy POLICY --out OUT [--csv-dir DIR] [--min-len N]
```

Exit codes: 0 ok, 1 verification failed, 2 export blocked by the policy, 3 key, policy,
usage or database file error (missing, corrupt or unwritable file; no traceback).

The key comes from the `PRIVACY_EXPORTER_KEY` environment variable (or `--key-file`). It is
never read from the policy, never passed as a command line argument and never written to the
output. Minimum 16 characters. With `--key-file` the tool does not check the file's
permissions: keep it readable by you only (for example `chmod 600`). `.env.example` shows the variable name with a placeholder.

### Rules

| rule | effect | output type |
| --- | --- | --- |
| `keep` | copy unchanged | same |
| `drop` | column is not in the output | none |
| `null` | column kept, every value NULL | same |
| `constant` (`value`) | every row gets `value` | VARCHAR |
| `pseudonym` (`namespace`, `prefix`) | `prefix` + HMAC-SHA256(key, namespace + value), truncated | VARCHAR |
| `email` (`prefix`) | HMAC of the lower-cased address, as `user_<hex>@example.invalid` | VARCHAR |
| `mask_tail` (`keep_last`, `mask_char`) | replace all but the last N characters | VARCHAR |
| `year_only` | date becomes 1 January of the same year | DATE |

NULL stays NULL for `pseudonym`, `email`, `mask_tail` and `year_only`, so an order without a
customer stays an order without a customer. Columns named in `[[relations]]` must both be
`keep`, or both `pseudonym` with the same `namespace` and the same `prefix`; anything else
is blocked by `check` and `export` because it would break the join. Joins work only under
that condition. `verify` also compares join results on both copies.

The `email` rule lower-cases and trims before hashing, so two source addresses that differ
only in case or spaces become one pseudonym. `verify` counts them as one original.

## Reproducible example (synthetic data)

`demo/make_demo_db.py` builds a two-table shop database (40 customers, 120 orders, two
orders with a NULL customer) from fixed name lists and a seeded random generator. Nothing in
it is real. `demo/policy.toml` is the policy.

Environment for the outputs below: macOS (Darwin 27.3.0, arm64, Apple M2), Python 3.12.13 in
the uv-managed `.venv`, duckdb 2.0.1.

```sh
source .venv/bin/activate
export PRIVACY_EXPORTER_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
python demo/make_demo_db.py demo/work/shop.duckdb
privacy-exporter check  --db demo/work/shop.duckdb --policy demo/policy.toml
privacy-exporter export --db demo/work/shop.duckdb --policy demo/policy.toml \
  --out demo/work/shop_masked.duckdb --csv-dir demo/work/csv
privacy-exporter verify --db demo/work/shop.duckdb --policy demo/policy.toml \
  --out demo/work/shop_masked.duckdb --csv-dir demo/work/csv
```

Output:

```text
wrote demo/work/shop.duckdb
OK: every table and column in the source has a rule.
exported customers: 40 rows
exported orders: 120 rows
dropped columns: customers.full_name
wrote demo/work/shop_masked.duckdb
wrote demo/work/csv/customers.csv
wrote demo/work/csv/orders.csv
PASS  row counts match
PASS  no pseudonym collisions (4 columns)
PASS  join orders.customer_id -> customers.customer_id: joined rows source=118 output=118; orphans source=0 output=0
PASS  leak scan, cells: 478 original values searched
PASS  leak scan, raw bytes: 478 values searched in shop_masked.duckdb, customers.csv, orders.csv
PASS  no email-shaped values left
6/6 checks passed
```

The first rows of the exported CSV (the hex values change with every key, the rest does not):

```text
customer_id,email,phone,birth_date,national_id,city
cus_e9acb3207c947d50,user_02855a958075657a@example.invalid,,1960-01-01,**********72,Porto
cus_75fb3bed111213af,user_c7bb27bd6b5b918c@example.invalid,,1984-01-01,**********15,Lyon

order_id,customer_id,amount,status,shipping_address,note
ord_cf3a232f68499948,cus_20eed75e94138a67,212.36,refunded,REDACTED,leave at door
```

Joins give the same answer on both copies (orders per city and total amount):

```text
source [('Bergen', 18, Decimal('4072.90')), ('Gdansk', 27, Decimal('5266.89')), ('Lyon', 27, Decimal('5567.53')), ('Porto', 25, Decimal('5653.80')), ('Turin', 21, Decimal('4720.16'))]
masked [('Bergen', 18, Decimal('4072.90')), ('Gdansk', 27, Decimal('5266.89')), ('Lyon', 27, Decimal('5567.53')), ('Porto', 25, Decimal('5653.80')), ('Turin', 21, Decimal('4720.16'))]
```

A plain grep of the CSV files for sample original values (`Vasquez`, `Okafor`,
`mail.example.com`, `NID-`, `Harbor Lane`, `Alma`) found 0 matches in both files.

The `verify` leak scan collects the original values of every column whose rule is not `keep`
(478 distinct values of 4 characters or more) and searches for them in (a) every cell of the
output database, case-insensitive, and (b) the raw bytes of the output database file and the
CSV files. The cell scan is the stronger check: DuckDB compresses its storage, so a byte scan
of the `.duckdb` file can miss values that are present. The CSV byte scan has no such gap.

## Provoked failures

### 1. A new column with no policy

`demo/make_demo_db.py --with-new-column` builds the same database with an extra
`customers.loyalty_card` column, as if a migration had added it.

```sh
python demo/make_demo_db.py demo/work/shop_v2.duckdb --with-new-column
privacy-exporter export --db demo/work/shop_v2.duckdb --policy demo/policy.toml \
  --out demo/work/shop_v2_masked.duckdb ; echo "exit=$?"
ls demo/work
```

Expected and observed: the export is blocked, exit code 2, and no output file exists.

```text
wrote demo/work/shop_v2.duckdb
BLOCKED: the policy does not cover this database. Nothing was written.
  - column 'customers.loyalty_card' has no policy
Add a rule for each item above (use 'keep' only if it is safe), then retry.
exit=2
csv
shop.duckdb
shop_masked.duckdb
shop_v2.duckdb
```

(`shop_v2_masked.duckdb` is not in the listing.)

### 2. An original value leaks into the output

A copy of the masked database is edited by hand so that one order note holds a real customer
email from the source, then verified:

```sh
cp demo/work/shop_masked.duckdb demo/work/shop_tampered.duckdb
# (UPDATE orders SET note = <original email> for one order, via the duckdb Python module)
privacy-exporter verify --db demo/work/shop.duckdb --policy demo/policy.toml \
  --out demo/work/shop_tampered.duckdb ; echo "exit=$?"
```

Expected and observed: verification fails, exit code 1, and the report names the column but
does not print the value.

```text
PASS  row counts match
PASS  no pseudonym collisions (4 columns)
PASS  join orders.customer_id -> customers.customer_id: joined rows source=118 output=118; orphans source=0 output=0
FAIL  leak scan, cells: original values found in: orders.note x1
FAIL  leak scan, raw bytes: shop_tampered.duckdb: 2 original values
FAIL  no email-shaped values left: found in: orders.note x1
3/6 checks passed
exit=1
```

("2 original values" is the email plus the 6-digit customer id embedded in it.)

## Technical decision: keyed HMAC pseudonyms

Pseudonyms are `HMAC-SHA256(key, namespace NUL value)`, hex, first 16 characters by default.
The key is supplied by the operator at run time.

Alternative considered: a random mapping table (generate a random token the first time a value
is seen, store the value-to-token map).

Why HMAC:

- Same key, same value, same namespace gives the same pseudonym in any table and in any later
  export, with no state to store, back up or protect. Re-exports stay comparable.
- No mapping table to leak. A mapping table is a list of originals next to their tokens, which
  is exactly the thing you do not want next to test data.
- An unkeyed hash is not an option: anyone could hash a list of customer ids or emails and
  match them. The key is what stops that.

Trade-off accepted:

- Whoever holds the key (or the key plus a list of candidate values) can recompute pseudonyms
  and re-identify records, so the output is pseudonymized personal data, not anonymous data,
  and the key must be handled like a secret.
- Losing or rotating the key changes every pseudonym. Two exports with different keys cannot
  be joined, and two exports with the same key can be linked to each other on purpose or not.
- Truncation to 16 hex characters (64 bits) makes a collision unlikely but possible.
  `verify` compares distinct counts per pseudonym column and fails if two originals collapsed.
  `pseudonym_length` can go up to 64.
- Low-entropy values (a country code, a yes/no flag) are guessable even with the key held
  back, because there are few candidates. Use `keep`, `null` or `constant` for those.

## Limitations

- Masking is not anonymization. Kept columns (city, status, amount, free-text notes) plus
  pseudonymized ids can still single out people. Quasi-identifier risk (k-anonymity and
  similar) is not measured.
- Free-text columns are not scanned or cleaned. Use `keep` on them only if you know what they
  contain. `verify` flags email-shaped strings only, and only matches original values that
  appear verbatim (case-insensitive). A name written differently in a note would pass.
- Values shorter than 4 characters are not scanned (`--min-len`). Pseudonymizing short numeric
  ids is fine, but the scan cannot tell you if they leaked.
- The leak scan reports false positives when a sensitive value also legitimately appears in a
  kept column.
- Only DuckDB files, only schema `main`, only base tables. Views are skipped with a note.
  Other schemas block the export. Primary keys, foreign key constraints, indexes and
  sequences are not recreated in the copy; relations are checked through the policy's
  `[[relations]]` instead.
- CSV output is not protected against spreadsheet formula injection: a kept text value that
  starts with `=`, `+`, `-` or `@` is written as is and can run as a formula when opened in a
  spreadsheet. Drop or mask such columns, or do not open the CSV in a spreadsheet.
- Table names are used as CSV file names; a table name with a path separator blocks the export
  when `--csv-dir` is given.
- `pseudonym` columns become VARCHAR in the output, so code that expects INTEGER ids needs
  adjusting.
- The whole source is read through Python in batches of 5000 rows. It is meant for test-sized
  databases. No performance claims are made and none were measured.
- The key is kept in process memory while it runs. There is no key rotation or key escrow.
- The tool does not decide whether you have a legal basis to copy the data, or whether the
  target environment is allowed to hold pseudonymized personal data.

## Tests

```sh
ruff check . && ruff format --check . && mypy && pytest -q
```

Tests are offline and use only synthetic data and a synthetic test key. They cover: a
successful export with joins and NULL foreign keys, determinism per key, a new column or
table blocking the export (and leaving no output file), stale policy entries, relation
mismatches, type problems, overwrite protection, leak, join and row count detection in
`verify`, key validation (including `--key-file`), a known-answer test for the HMAC construction, CSV
file name checks and CLI exit codes (including missing or corrupt database files).

Results of the last local run are under [Verification status](#verification-status).

## Which integrations are real and which are mocked

There are no external services. DuckDB is the real engine in every test and in the demo.
Nothing is mocked. There is no PostgreSQL support, so no PostgreSQL tests exist.

## Verification status

Run locally on macOS arm64, Python 3.12.13, duckdb 2.0.1, ruff 0.17.6, mypy and pytest 9.2.0
from `uv.lock`:

After deleting `.venv` and reinstalling with `uv sync --locked`:

- `ruff check .`: all checks passed.
- `ruff format --check .`: 19 files already formatted.
- `mypy` (strict, `src`): no issues found in 9 source files.
- `pytest -q`: 50 passed in 2.53s.
- The demo (export + verify, with a throwaway synthetic key): 6/6 checks passed.
- The commands in the demo sections above were run and the output pasted is real.

NOT run yet (PENDING):

- The GitHub Actions workflow `.github/workflows/ci.yml`. The YAML parses with
  `yaml.safe_load`, but no run happened on GitHub.
- Python 3.11 and 3.13 (the CI matrix). Only 3.12.13 was used locally.
- Linux. Only macOS was used.

## License

MIT, see [LICENSE](LICENSE).
