"""The expression profile and the only module that touches the CEL library.

check() is a filter over tokens. It decides which CEL is allowed; it never
evaluates anything.
"""

import re

from cel_expr_python import cel

from .tree import SAFE_MAX

_TOKEN = re.compile(
    r"""\s*(?:(?P<name>[A-Za-z_][A-Za-z0-9_]*)
      |(?P<int>(?:0|[1-9][0-9]*)(?![0-9A-Za-z_.]))
      |(?P<text>'[^'"\\\r\n]*'|"[^'"\\\r\n]*")
      |(?P<op>&&|\|\||[=!<>]=|[<>+\-*/%!?:().]))""",
    re.VERBOSE,
)


class ProfileError(Exception):
    """The expression uses something outside the supported profile."""


def check(expression, fields):
    """fields maps an allowed root ("input", "output") to its declared field names."""
    tokens, position, text = [], 0, expression.rstrip()
    while position < len(text):
        match = _TOKEN.match(text, position)
        if not match:
            raise ProfileError(f"not in the profile at character {position}: {text[position:position + 12]!r}")
        tokens.append((match.lastgroup, match.group(match.lastgroup)))
        position = match.end()

    def at(index):
        return tokens[index] if 0 <= index < len(tokens) else (None, None)

    for index, (kind, value) in enumerate(tokens):
        if kind == "int" and int(value) > SAFE_MAX:
            raise ProfileError(f"integer {value} is outside the safe range")
        if kind == "name":
            if at(index - 1) == ("op", "."):
                root = at(index - 2)[1]
                if value not in fields.get(root, ()):
                    raise ProfileError(f"{root}.{value} is not declared")
                if at(index + 1)[1] in (".", "(") and at(index + 1)[0] == "op":
                    raise ProfileError(f"{root}.{value} cannot be called or selected from")
            elif value == "has":
                inside = [at(index + n) for n in range(1, 6)]
                if [v for _, v in inside[:1] + inside[2:3] + inside[4:]] != ["(", ".", ")"] or inside[1][1] not in fields:
                    raise ProfileError("has() takes exactly one declared field")
            elif value in fields:
                if at(index + 1) != ("op", "."):
                    raise ProfileError(f"{value} must be followed by a field name")
            elif value not in ("true", "false", "null"):
                raise ProfileError(f"{value} is not in the profile")
        if (kind, value) == ("op", ".") and (at(index - 1)[0] != "name" or at(index + 1)[0] != "name"):
            raise ProfileError("a dot may only select a declared field")


class Expression:
    """A compiled expression. evaluate() returns ("value", v) or ("error", code)."""

    def __init__(self, text):
        try:
            self._compiled = _ENVIRONMENT.compile(text, disable_check=True)
        except Exception as error:
            raise ProfileError(f"CEL cannot compile it: {error}") from None

    def evaluate(self, variables):
        result = self._compiled.eval(data=variables)
        kind, value = result.type().name(), result.plain_value()
        if kind in ("BOOL", "INT", "STRING", "NULL"):
            return "value", value
        if kind == "ERROR":
            return "error", _ERRORS.get(str(value), "fault")
        return "error", "fault"


_ENVIRONMENT = cel.NewEnv(
    variables={name: cel.Type.Map(cel.Type.STRING, cel.Type.DYN) for name in ("input", "output")}
)
# The library reports errors as text only, so the text is matched exactly. Anything
# unrecognized becomes a fault, which can never count as a pass.
_ERRORS = {
    "OUT_OF_RANGE: integer overflow": "numeric_overflow",
    "INVALID_ARGUMENT: divide by zero": "division_by_zero",
    "INVALID_ARGUMENT: modulus by zero": "division_by_zero",
}
