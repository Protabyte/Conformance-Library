"""Strict JSON, canonical form and digests. Deliberately separate from the implementations' own code."""

import collections
import hashlib
import json
import math
from pathlib import Path

SAFE_MAX = 9007199254740991
DEEPEST = 64  # PROFILE.md, "Reading JSON"


class DocumentError(Exception):
    pass


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise DocumentError("duplicate key")
    return result


def _refuse(name):
    raise DocumentError(f"{name} is not JSON")


def _has_half_a_pair(text):
    return any("\ud800" <= letter <= "\udfff" for letter in text)


def parse(text):
    """The same rules for what people wrote and for what a program under test answered, so that neither can stop the verifier."""
    try:
        value = json.loads(text, object_pairs_hook=_unique, parse_constant=_refuse)
    except (ValueError, RecursionError) as error:
        raise DocumentError(f"not JSON: {error}") from None
    waiting = [(value, 1)]
    while waiting:
        node, level = waiting.pop()
        if isinstance(node, str) and _has_half_a_pair(node):
            raise DocumentError("text contains an unpaired surrogate")
        if isinstance(node, float) and not math.isfinite(node):
            raise DocumentError("a number is too large to be read")
        if isinstance(node, (dict, list)):
            if level > DEEPEST:
                raise DocumentError(f"nested more than {DEEPEST} deep")
            waiting += [(child, level + 1) for child in ([*node, *node.values()] if isinstance(node, dict) else node)]
    return value


def load(path):
    return parse(Path(path).read_text(encoding="utf-8"))


def members(document, where, required, optional=()):
    """Refuse a member that nobody defined, so that a misspelled or newer one is never silently ignored (CORE-ID-6)."""
    if not isinstance(document, dict):
        raise DocumentError(f"{where} is not an object")
    for name in document:
        if name not in required and name not in optional:
            raise DocumentError(f"{where} has a member that is not defined: {json.dumps(name)}")
    for name in required:
        if name not in document:
            raise DocumentError(f"{where} has no member {name}")
    return document


def no_repeats(names, what):
    names = [json.dumps(name) for name in names]
    counted = collections.Counter(names)
    for name in names:
        if counted[name] > 1:
            raise DocumentError(f"{what} {name} is used twice")


def canonical(value):
    """RFC 8785 for ASCII keys and safe integers. Comparing this text never treats 1, 1.0 and true as equal."""

    def check(node):
        if isinstance(node, str) and _has_half_a_pair(node):
            raise DocumentError("text contains an unpaired surrogate")
        if isinstance(node, float):
            raise DocumentError(f"{node} is not an integer")
        if isinstance(node, int) and not isinstance(node, bool) and abs(node) > SAFE_MAX:
            raise DocumentError(f"{node} is outside the safe integer range")
        if isinstance(node, dict) and not all(key.isascii() for key in node):
            raise DocumentError("a key is not ASCII")
        for child in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
            check(child)

    check(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def shown(value):
    """An input as text, for people. Some inputs hold numbers that canonical() refuses, because a program has to refuse them too."""
    return json.dumps(value, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def digest_any(value):
    """For values that may hold deliberately invalid numbers, which canonical() refuses."""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def one_line(text):
    """For the screen. A program under test must not be able to add a line of its own, such as a verdict."""
    return "".join(letter if letter.isprintable() else f"\\u{ord(letter):04x}" for letter in str(text))
