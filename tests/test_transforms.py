import datetime as dt

from privacy_exporter.policy import Rule
from privacy_exporter.transforms import make_transform, type_problem

KEY = b"k" * 20


def tf(kind, **params):
    return make_transform(Rule(kind, params), KEY, 16)


def test_null_stays_null_for_value_rules():
    for kind, params in [
        ("pseudonym", {"namespace": "x"}),
        ("email", {}),
        ("mask_tail", {"keep_last": 2}),
        ("year_only", {}),
    ]:
        assert tf(kind, **params)(None) is None


def test_mask_tail_keeps_last_chars_only():
    assert tf("mask_tail", keep_last=2)("NID-12345678") == "**********78"


def test_mask_tail_short_value_is_fully_masked():
    assert tf("mask_tail", keep_last=4)("123") == "***"
    assert tf("mask_tail", keep_last=0)("abc") == "***"


def test_email_is_normalised_before_hashing():
    f = tf("email")
    assert f("  Alma@Example.COM ") == f("alma@example.com")
    assert f("alma@example.com").endswith("@example.invalid")


def test_year_only():
    assert tf("year_only")(dt.date(1984, 5, 17)) == dt.date(1984, 1, 1)
    assert tf("year_only")(dt.datetime(1999, 12, 31, 23, 59)) == dt.date(1999, 1, 1)


def test_pseudonym_prefix_and_int_equals_text():
    f = tf("pseudonym", namespace="c", prefix="cus_")
    assert f(7).startswith("cus_")
    assert f(7) == f("7")


def test_year_only_type_check():
    assert type_problem(Rule("year_only"), "VARCHAR") is not None
    assert type_problem(Rule("year_only"), "DATE") is None
    assert type_problem(Rule("year_only"), "TIMESTAMP WITH TIME ZONE") is None
