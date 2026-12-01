import pytest

from privacy_exporter.errors import PolicyError
from privacy_exporter.policy import load_policy, parse_policy


def test_demo_policy_loads():
    from pathlib import Path

    p = load_policy(Path(__file__).parent.parent / "demo" / "policy.toml")
    assert set(p.tables) == {"customers", "orders"}
    assert len(p.relations) == 1


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "nonsense"},
        {"rule": "pseudonym"},
        {"rule": "constant"},
        {"rule": "mask_tail", "keep_last": -1},
        {"rule": "mask_tail", "mask_char": "ab"},
        {"nope": 1},
    ],
)
def test_bad_rules_rejected(rule):
    with pytest.raises(PolicyError):
        parse_policy({"tables": {"t": {"columns": {"c": rule}}}})


def test_bad_pseudonym_length_and_empty_policy():
    with pytest.raises(PolicyError):
        parse_policy(
            {
                "settings": {"pseudonym_length": 4},
                "tables": {"t": {"columns": {"c": {"rule": "keep"}}}},
            }
        )
    with pytest.raises(PolicyError):
        parse_policy({})


def test_bad_relation_reference():
    with pytest.raises(PolicyError):
        parse_policy(
            {
                "relations": [{"child": "nodot", "parent": "a.b"}],
                "tables": {"t": {"columns": {"c": {"rule": "keep"}}}},
            }
        )
