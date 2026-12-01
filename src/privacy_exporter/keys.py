"""Key handling and HMAC pseudonyms.

The key is never stored in the repo or in the policy file. The operator passes it in
through the PRIVACY_EXPORTER_KEY environment variable or a key file.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from pathlib import Path

from .errors import KeyMaterialError

ENV_VAR = "PRIVACY_EXPORTER_KEY"
MIN_KEY_CHARS = 16
PLACEHOLDERS = {"your_value_here", "changeme", "change_me"}


def load_key(key_file: Path | None = None, environ: dict[str, str] | None = None) -> bytes:
    """Read the key from a file or from the environment. Raises KeyMaterialError if unusable."""
    env = os.environ if environ is None else environ
    if key_file is not None:
        try:
            raw = key_file.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise KeyMaterialError(f"cannot read key file: {exc.strerror}") from exc
        source = "key file"
    else:
        raw = env.get(ENV_VAR, "").strip()
        source = ENV_VAR
        if not raw:
            raise KeyMaterialError(f"no key: set {ENV_VAR} or pass --key-file")
    if raw.lower() in PLACEHOLDERS:
        raise KeyMaterialError(f"{source} still holds a placeholder value")
    if len(raw) < MIN_KEY_CHARS:
        raise KeyMaterialError(f"{source} is too short: need at least {MIN_KEY_CHARS} characters")
    return raw.encode("utf-8")


def pseudonym(key: bytes, namespace: str, value: str, length: int = 16) -> str:
    """HMAC-SHA256(key, namespace NUL value), hex, truncated to `length` characters.

    The namespace keeps unrelated identifiers apart (customer 7 and order 7 get different
    pseudonyms) while columns that share a namespace map the same value to the same
    pseudonym, which is what keeps joins working.
    """
    msg = f"{namespace}\x00{value}".encode()
    return hmac.new(key, msg, hashlib.sha256).hexdigest()[:length]
