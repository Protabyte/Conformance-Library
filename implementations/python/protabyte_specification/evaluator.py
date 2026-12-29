"""Applies a specification to one input and returns one outcome."""


class SpecificationDefect(Exception):
    """The specification has no defined answer for this input. No outcome is reported."""


def evaluate(specification, data):
    error = _input_error(specification.inputs, data)
    if error:
        return error

    for code, condition in specification.error_rules:
        kind, value = condition.evaluate({"input": data})
        if kind == "error":
            return _arithmetic_error(code, value)
        if not isinstance(value, bool):
            raise SpecificationDefect(f"{code}: the condition is not a boolean")
        if value:
            return {"kind": "error", "code": code}

    output = {}
    for field in specification.outputs:
        name = field["name"]
        kind, value = specification.output_rules[name].evaluate({"input": data})
        if kind == "error":
            return _arithmetic_error(name, value)
        problem = _problem(field, value)
        if problem == "out_of_range":
            return {"kind": "error", "code": "numeric_overflow"}
        if problem:
            raise SpecificationDefect(f"{name}: the rule produced {value!r} ({problem})")
        output[name] = value

    for requirement, condition in specification.assertions:
        if condition.evaluate({"input": data, "output": output}) != ("value", True):
            raise SpecificationDefect(f"{requirement}: the assertion does not hold")
    return {"kind": "output", "output": output}


def _arithmetic_error(where, code):
    if code == "fault":
        raise SpecificationDefect(f"{where}: the expression failed")
    return {"kind": "error", "code": code}


def _input_error(fields, data):
    declared = {field["name"] for field in fields}
    for name in sorted(data):
        if name not in declared:
            return {"kind": "error", "code": "unknown_field", "field": name}
    for field in fields:
        name = field["name"]
        if name not in data:
            if field.get("optional", False):
                continue
            return {"kind": "error", "code": "missing_field", "field": name}
        problem = _problem(field, data[name])
        if problem:
            return {"kind": "error", "code": problem, "field": name}
    return None


def _problem(field, value):
    if value is None:
        return None if field.get("nullable", False) else "null_not_allowed"
    # bool is a subclass of int in Python, so it must be excluded by name.
    if field["type"] == "bool":
        return None if isinstance(value, bool) else "wrong_type"
    if field["type"] == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            return "wrong_type"
        return None if field["min"] <= value <= field["max"] else "out_of_range"
    if not isinstance(value, str):
        return "wrong_type"
    return None if value in field["enum"] else "value_not_allowed"
