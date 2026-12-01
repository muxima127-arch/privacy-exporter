"""Exception types, one per exit code family of the CLI."""

from __future__ import annotations


class PrivacyExporterError(Exception):
    """Base class."""


class KeyMaterialError(PrivacyExporterError):
    """The pseudonymization key is missing or unusable."""


class PolicyError(PrivacyExporterError):
    """The policy file is malformed."""


class PolicyViolation(PrivacyExporterError):
    """The policy does not cover the database. The export must not run."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems
