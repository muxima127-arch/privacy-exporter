# Contributing

Small, focused changes are easiest to review.

## Setup

```sh
uv sync            # creates .venv from uv.lock
source .venv/bin/activate
```

## Before you open a pull request

```sh
ruff check .
ruff format --check .
mypy
pytest
```

All four must pass. New behavior needs a test for the success case, the failure case and one
edge case (NULLs, empty strings, short values, unusual types).

## Rules for this repo

- Test data must be synthetic. Never commit a real database, real names, emails or ids.
- Fixtures and examples must not contain strings shaped like real tokens or keys.
- No network access in tests.
- Never commit a pseudonymization key. `.env.example` holds placeholders only.
- Do not describe the output as "anonymous" or "GDPR compliant". It is masking and
  pseudonymization, and the README says what that does and does not give you.
- Changing how a pseudonym is computed changes every exported value for existing users. Say so
  in the pull request.
