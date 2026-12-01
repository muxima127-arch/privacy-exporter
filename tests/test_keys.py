from pathlib import Path

import pytest

from privacy_exporter.errors import KeyMaterialError
from privacy_exporter.keys import ENV_VAR, load_key, pseudonym

GOOD = "a-synthetic-test-key-1234"


def test_key_from_env():
    assert load_key(environ={ENV_VAR: GOOD}) == GOOD.encode()


def test_missing_key_is_an_error():
    with pytest.raises(KeyMaterialError, match="no key"):
        load_key(environ={})


@pytest.mark.parametrize("bad", ["short", "your_value_here", "   "])
def test_short_or_placeholder_key_rejected(bad):
    with pytest.raises(KeyMaterialError):
        load_key(environ={ENV_VAR: bad})


def test_key_file(tmp_path: Path):
    f = tmp_path / "k"
    f.write_text(GOOD + "\n", encoding="utf-8")
    assert load_key(f, environ={}) == GOOD.encode()


def test_unreadable_key_file(tmp_path: Path):
    with pytest.raises(KeyMaterialError, match="cannot read"):
        load_key(tmp_path / "nope", environ={})


def test_pseudonym_is_deterministic_and_keyed():
    k1, k2 = b"k" * 20, b"j" * 20
    assert pseudonym(k1, "customer", "7") == pseudonym(k1, "customer", "7")
    assert pseudonym(k1, "customer", "7") != pseudonym(k2, "customer", "7")
    assert pseudonym(k1, "customer", "7") != pseudonym(k1, "order", "7")
    assert pseudonym(k1, "customer", "7") != pseudonym(k1, "customer", "8")


def test_pseudonym_length_and_empty_string():
    assert len(pseudonym(b"k" * 20, "n", "", 12)) == 12


def test_pseudonym_known_answer():
    # Pins the construction HMAC-SHA256(key, namespace NUL value), hex. Computed outside
    # the package with hmac/hashlib, so a change in the construction fails this test.
    full = "5b29fd207df3c75e01c6e43aa2d0729912856f04e98d5917ebb29d241f9d43ba"
    assert pseudonym(b"known-answer-test-key-0001", "customer", "100001", 64) == full
    assert pseudonym(b"known-answer-test-key-0001", "customer", "100001") == full[:16]
