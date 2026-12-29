"""Restricted YAML and JSON reading, canonical JSON, and digests.

A document is a tree of dict, list, str, int, bool and None. Anything whose
meaning differs between YAML versions or JSON libraries is refused, not guessed.
"""

import hashlib
import json
import re

import yaml

SAFE_MAX = 9007199254740991  # 2^53 - 1, the largest integer every JSON reader agrees on
MAX_DEPTH = 64

_INTEGER = re.compile(r"-?(0|[1-9][0-9]*)")
_AMBIGUOUS = re.compile(
    r"[-+]?(\.[0-9]+|[0-9][0-9_]*(\.[0-9]*)?)([eE][-+]?[0-9]+)?|0[xob][0-9A-Fa-f]+"
    r"|~|[-+]?\.(inf|nan)|null|true|false|yes|no|on|off|y|n",
    re.IGNORECASE,
)
# Places where YAML libraries were seen to disagree: control characters, halves of surrogate pairs, and a comment that touches a quote.
_DISPUTED = re.compile(r"""[\x00-\x09\x0b\x0c\x0e-\x1f\x7f]|\\u[dD][89A-Fa-f]|["']#""")


class DataError(Exception):
    """The document cannot be read without guessing."""


def decode(data):
    """UTF-8 without a byte order mark. Nothing is replaced or skipped."""
    if data.startswith(b"\xef\xbb\xbf"):
        raise DataError("the text starts with a byte order mark")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise DataError("the text is not valid UTF-8") from None


def integer(digits):
    # Python refuses to convert very long integers. Any stand-in beyond every declared range will do.
    return int(digits) if len(digits) <= 20 else int(digits[0] + "9" * 19 if digits[0] == "-" else "9" * 20)


def parse_yaml(text):
    """For authors only. What is evaluated and verified is the exported JSON."""
    if disputed := _DISPUTED.search(text):
        raise DataError(f"YAML libraries read {disputed.group()!r} differently: write it another way")
    events = iter(yaml.parse(text, Loader=yaml.SafeLoader))

    def plain(value):
        if value in ("null", "true", "false"):
            return {"null": None, "true": True, "false": False}[value]
        if _INTEGER.fullmatch(value) and value != "-0":
            return integer(value)
        if value == "" or _AMBIGUOUS.fullmatch(value):
            raise DataError(f"ambiguous unquoted value {value!r}: quote it")
        return value

    def node(event, depth):
        if isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None):
            raise DataError("anchors and aliases are not allowed")
        if getattr(event, "tag", None):
            raise DataError("tags are not allowed")
        if isinstance(event, yaml.ScalarEvent):
            return plain(event.value) if event.style is None else event.value
        if depth > MAX_DEPTH:
            raise DataError(f"nested deeper than {MAX_DEPTH}")
        if isinstance(event, yaml.SequenceStartEvent):
            items = []
            while not isinstance(event := next(events), yaml.SequenceEndEvent):
                items.append(node(event, depth + 1))
            return items
        if isinstance(event, yaml.MappingStartEvent):
            result = {}
            while not isinstance(event := next(events), yaml.MappingEndEvent):
                key = node(event, depth + 1)
                if not isinstance(key, str):
                    raise DataError("mapping keys must be text")
                if key in result:
                    raise DataError(f"duplicate key {key!r}")
                result[key] = node(next(events), depth + 1)
            return result
        raise DataError(f"unexpected {type(event).__name__}")

    try:
        next(events)  # stream start
        if not isinstance(next(events), yaml.DocumentStartEvent):
            raise DataError("the document is empty")
        root = node(next(events), 1)
        next(events)  # document end
        if not isinstance(next(events), yaml.StreamEndEvent):
            raise DataError("only one document is allowed")
        return root
    except yaml.YAMLError as error:
        raise DataError(f"invalid YAML: {error}") from None


def parse_json(text):
    """Integers of any size stay int. Other numbers become float, which canonical() refuses."""

    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise DataError("duplicate key")
        return result

    def no_constant(name):
        raise DataError(f"{name} is not JSON")

    def check(node, depth):
        if isinstance(node, str) and any("\ud800" <= c <= "\udfff" for c in node):
            raise DataError("text contains an unpaired surrogate")
        if isinstance(node, (dict, list)):
            if depth > MAX_DEPTH:
                raise DataError(f"nested deeper than {MAX_DEPTH}")
            for child in [*node, *node.values()] if isinstance(node, dict) else node:
                check(child, depth + 1)

    try:
        root = json.loads(text, object_pairs_hook=unique, parse_constant=no_constant, parse_int=integer)
        check(root, 1)
        return root
    except (ValueError, RecursionError) as error:
        raise DataError(f"invalid JSON: {error}") from None


def canonical(value):
    """The RFC 8785 form, for trees with text keys and integers in the safe range."""
    if value is None or isinstance(value, bool):
        return json.dumps(value)
    if isinstance(value, int):
        if abs(value) > SAFE_MAX:
            raise DataError(f"integer {value} is outside the safe range")
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ",".join(canonical(item) for item in value) + "]"
    if isinstance(value, dict):
        for key in value:
            if not key.isascii():
                raise DataError(f"key {key!r} is not ASCII")
        return "{" + ",".join(f"{canonical(k)}:{canonical(value[k])}" for k in sorted(value)) + "}"
    raise DataError(f"{value!r} is not allowed in a document")


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()
