"""Bounded, boundary-biased inputs, and the checks that apply to any observation.

Everything here comes from a seed that the operator chooses and the receipt records,
so a run can be repeated exactly and an implementer cannot know the inputs beforehand.
This finds mistakes. It does not show that there are none.
"""

import hashlib
import json
import random
import types
from pathlib import Path

from . import documents

PROPERTIES = Path(__file__).resolve().parents[1] / "properties"
SAFE_MAX = documents.SAFE_MAX
# The places where a narrower or a floating-point number type starts to give other answers.
EDGES = sorted({sign * (base + off) for base in (0, 2**15, 2**16, 2**24, 2**31, 2**32, 2**33, 2**52, SAFE_MAX - 1) for off in (-1, 0, 1) for sign in (1, -1)})
BUILT_IN = {"unknown_field", "missing_field", "null_not_allowed", "wrong_type", "out_of_range", "value_not_allowed"}


def load_properties(capability):
    """The checks for this capability version, as (module, digest), or (None, None) if nobody wrote any."""
    identity = capability.identity()
    path = PROPERTIES / f"{identity['id']}-{identity['version']}.py"
    if not path.is_file():
        return None, None
    source, module = path.read_bytes(), types.ModuleType("properties")
    exec(compile(source, str(path), "exec"), module.__dict__)  # these bytes and no compiled copy, so that the digest names what ran
    return module, hashlib.sha256(source).hexdigest()


def input_error(fields, data):
    """The input error the profile calls for, or None. Steps 1 and 2 of its order of evaluation."""
    undeclared = sorted(set(data) - {field["name"] for field in fields})
    if undeclared:
        return {"kind": "error", "code": "unknown_field", "field": undeclared[0]}
    for field in fields:
        code, name = None, field["name"]
        if name not in data:
            code = None if field.get("optional") else "missing_field"
        elif data[name] is None:
            code = None if field.get("nullable") else "null_not_allowed"
        elif type(data[name]) is not {"int": int, "string": str, "bool": bool}[field["type"]]:
            code = "wrong_type"
        elif field["type"] == "int" and not field["min"] <= data[name] <= field["max"]:
            code = "out_of_range"
        elif field["type"] == "string" and data[name] not in field["enum"]:
            code = "value_not_allowed"
        if code:
            return {"kind": "error", "code": code, "field": name}
    return None


def malformed(specification, outcome):
    """Why this is not an outcome the specification allows at all, or None."""
    if not isinstance(outcome, dict):
        return "the outcome is not an object"
    if outcome.get("kind") == "output" and outcome.keys() == {"kind", "output"} and isinstance(outcome["output"], dict):
        problem = input_error(specification["outputs"], outcome["output"])
        return f"output field {problem['field']}: {problem['code']}" if problem else None
    if outcome.get("kind") == "error" and isinstance(outcome.get("code"), str):
        if outcome["code"] in BUILT_IN:
            return None if outcome.keys() == {"kind", "code", "field"} and isinstance(outcome["field"], str) else "an input error needs exactly a code and a field"
        declared = {error["code"] for error in specification.get("errors", ())} | {"numeric_overflow", "division_by_zero"}
        return None if outcome.keys() == {"kind", "code"} and outcome["code"] in declared else "the error is not declared, or has extra members"
    return "the outcome is neither an output nor an error"


def check(module, specification, data, outcome):
    """{requirement: True, False or None} for one observation with a well-formed outcome."""
    expected = input_error(specification["inputs"], data)
    is_input_error = outcome["kind"] == "error" and outcome["code"] in BUILT_IN
    results = {module.INPUT_CHECKS: outcome == expected if expected else not is_input_error}
    out, code = outcome.get("output"), outcome.get("code")
    return {**results, **{requirement: None if expected else function(data, out, code) for requirement, function in module.CHECKS.items()}}


def _altered(specification, outcome):
    """Outcomes that differ from this one in one place."""
    first = specification["inputs"][0]["name"]
    for code in sorted({error["code"] for error in specification.get("errors", ())} | {"numeric_overflow", "division_by_zero"}):
        if code != outcome.get("code"):
            yield {"kind": "error", "code": code}
    for code in sorted(BUILT_IN):
        if code != outcome.get("code"):
            yield {"kind": "error", "code": code, "field": outcome.get("field", first)}
    if "field" in outcome:
        yield {**outcome, "field": outcome["field"] + "_"}
    for field in specification["outputs"] if outcome["kind"] == "output" else ():
        value = outcome["output"].get(field["name"])
        others = field["enum"] if field["type"] == "string" else (True, False) if field["type"] == "bool" else (0, 1, (value or 0) + 1, (value or 0) - 1)
        for other in (*others, None):
            if repr(other) != repr(value):
                yield {"kind": "output", "output": {**outcome["output"], field["name"]: other}}


def able_to_object(module, specification, data, outcome, requirement):
    """Whether the check of this requirement would refuse at least one other answer to the same input.

    A check that cannot say no has shown nothing by saying yes. This finds checks that are empty. It does not
    find checks that are too weak: tests/test_mistakes.py measures those.
    """
    for other in _altered(specification, outcome):
        try:
            if check(module, specification, data, other).get(requirement) is False:
                return True
        except (TypeError, KeyError):
            continue  # not an answer this check can read, so not one it refuses
    return False


def inputs(module, specification, seed, count):
    """The inputs for this seed. Of every five, one is plain, three are near the limits in the statements, and one has an invalid field."""
    source = random.Random(f"{seed}:{module.SPECIFICATION}")
    fields = {field["name"]: field for field in specification["inputs"]}

    def pick(name):
        field = fields[name]
        if field["type"] == "bool":
            return source.random() < 0.5
        if field["type"] == "string":
            return source.choice(field["enum"])
        low, high = field["min"], field["max"]
        if source.random() < 0.5:
            return source.choice([value for value in (*EDGES, low, low + 1, high - 1, high) if low <= value <= high])
        size = 10 ** source.randint(0, 16)
        return source.randint(max(low, -size), max(low, min(high, size)))

    def plain():
        data = {}
        for name, field in fields.items():
            if field.get("optional") and source.random() < 0.2:
                continue
            data[name] = None if field.get("nullable") and source.random() < 0.15 else pick(name)
        return data

    def spoiled(data):
        name = source.choice(list(fields))
        field, kind = fields[name], source.choice(("absent", "null", "type", "low", "high", "far", "undeclared"))
        if kind == "absent":
            data.pop(name, None)
        elif kind == "null":
            data[name] = None
        elif kind == "undeclared":
            data[source.choice((name.upper(), name + "_", "zz", "Z"))] = 1
        elif kind == "type" or field["type"] != "int":
            data[name] = source.choice(("1", "", True, 1.5, 1.0, "RUNNING") if field["type"] == "int" else (1, True, "", "RUNNING", "running "))
        else:
            data[name] = {"low": field["min"] - 1, "high": field["max"] + 1, "far": source.choice((2**63, -(2**63) - 1, 2**64, 10**30))}[kind]
        return data

    made = []
    for number in range(count):
        data = plain() if number % 5 == 0 else module.near_limits(source, pick)
        made.append(spoiled(data) if number % 5 == 1 else data)
    return made


def digest(made):
    return documents.digest_any(json.loads(json.dumps(made)))
