"""Loads a specification and refuses one that is structurally or semantically invalid."""

import json
from pathlib import Path

import jsonschema

from . import tree
from .expressions import Expression, ProfileError, check

SCHEMA = Path(__file__).resolve().parents[3] / "specification" / "schema" / "specification.schema.json"

INPUT_ERRORS = ("unknown_field", "missing_field", "null_not_allowed", "wrong_type", "out_of_range", "value_not_allowed")
ARITHMETIC_ERRORS = ("numeric_overflow", "division_by_zero")


class SpecificationError(Exception):
    """The specification is not valid."""


class Specification:
    def __init__(self, path):
        try:
            text = tree.decode(Path(path).read_bytes())
            self.document = tree.parse_json(text) if str(path).endswith(".json") else tree.parse_yaml(text)
            self.digest = tree.digest(self.document)
        except tree.DataError as error:
            raise SpecificationError(str(error)) from None

        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        problem = next(jsonschema.Draft7Validator(schema).iter_errors(self.document), None)
        if problem:
            raise SpecificationError(f"schema: {problem.json_path}: {problem.message}")

        self.id = self.document["id"]
        self.version = self.document["version"]
        self.inputs = self.document["inputs"]
        self.outputs = self.document["outputs"]
        self._check_meaning()

    def _check_meaning(self):
        requirements = self.document["requirements"]
        inputs, outputs = [f["name"] for f in self.inputs], [f["name"] for f in self.outputs]
        codes = [e["code"] for e in self.document["errors"]]
        for label, names in (("input", inputs), ("output", outputs), ("error", codes), ("requirement", [r["id"] for r in requirements])):
            if len(set(names)) != len(names):
                raise SpecificationError(f"duplicate {label}")
        for code in codes:
            if code in INPUT_ERRORS + ARITHMETIC_ERRORS:
                raise SpecificationError(f"error {code} is built in and cannot be redefined")
        for field in self.inputs + self.outputs:
            if field["type"] == "int" and field["min"] > field["max"]:
                raise SpecificationError(f"{field['name']}: min is greater than max")

        self.error_rules, self.output_rules, self.assertions = [], {}, []
        profile_rules = []
        for requirement in requirements:
            rule, name = requirement["rule"], requirement["id"]
            if "profile" in rule:
                profile_rules.append(rule["profile"])
            elif "error" in rule:
                if rule["error"] not in codes:
                    raise SpecificationError(f"{name}: error {rule['error']} is not declared")
                self.error_rules.append((rule["error"], self._compile(name, rule["when"], {"input": inputs})))
            elif "output" in rule:
                if rule["output"] not in outputs or rule["output"] in self.output_rules:
                    raise SpecificationError(f"{name}: output {rule['output']} is undeclared or already defined")
                self.output_rules[rule["output"]] = self._compile(name, rule["value"], {"input": inputs})
            else:
                self.assertions.append((name, self._compile(name, rule["assert"], {"input": inputs, "output": outputs})))
        if profile_rules.count("input-validation") != 1 or profile_rules.count("checked-arithmetic") > 1:
            raise SpecificationError("input-validation must appear once, checked-arithmetic at most once")
        if set(self.output_rules) != set(outputs):
            raise SpecificationError("every output needs exactly one rule")
        if {code for code, _ in self.error_rules} != set(codes):
            raise SpecificationError("every declared error needs a rule")

    @staticmethod
    def _compile(requirement, text, fields):
        try:
            check(text, fields)
            return Expression(text)
        except ProfileError as error:
            raise SpecificationError(f"{requirement}: {error}") from None
