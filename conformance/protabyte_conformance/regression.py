"""The same comparisons as ordinary tests, for use while working on an implementation.

    import sys; sys.path.insert(0, "path/to/conformance")
    from protabyte_conformance.regression import tests_for

    class SalesLine(tests_for("specification/capabilities/sales-line-normalization/1.0.0", "implementation.json")):
        pass

`python -m unittest` and pytest both find such a class, with one test for each case and request text. A test fails if
something differs or was not answered. All of them are the same in every run except test_exploration, which draws new
inputs unless it is given a seed: tests_for(..., seed="7"). That is a comparison and not a verdict: it says nothing about who reviewed
the expected answers. For other languages and tools there are a JUnit report (`verify.py test --junit FILE`) and the
cases as plain data (`verify.py export`).
"""

import base64
import json
import re
import unittest
import xml.etree.ElementTree as xml

from . import evaluation, generated, reading, receipt
from .capability import Capability
from .observer import Implementation, request


def compare(capability, implementation, **options):
    """(statement, every single comparison) of one run."""
    statement = receipt.run(capability, implementation, **options)
    own = receipt.local(statement)
    judged = evaluation.judge(capability, generated.load_properties(capability)[0], own["observations"], own["problems"], False, every=True)
    return statement, judged["comparison"]["every"]


def tests_for(capability, implementation, **options):
    capability = capability if isinstance(capability, Capability) else Capability(capability)
    implementation = implementation if isinstance(implementation, Implementation) else Implementation(implementation)

    class Tests(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            statement, rows = compare(capability, implementation, **options)
            cls.problems = receipt.local(statement)["problems"]
            cls.nothing_is_kept = receipt.local(statement)["observations"]["repeated"] is None
            cls.rows = {(row["part"], row["where"]): row for row in rows}

        def one(self, row, where):
            self.assertIsNotNone(row, f"{where} was not tried")
            self.assertEqual(row["kind"], evaluation.MATCHED, f"{where}: {row['detail'] or 'no answer'}")

        def test_material_and_dependencies_are_intact(self):
            self.assertEqual(self.problems, [])

    def single(part, where):
        return lambda self: self.one(self.rows.get((part, where)), where)

    def several(part):
        def test(self):
            rows = [row for (kind, _), row in self.rows.items() if kind == part]
            if part == "repeated" and self.nothing_is_kept:
                self.skipTest("this kind of isolation keeps nothing between two requests, so there is nothing to try")
            self.assertTrue(rows, "nothing was tried")
            tried = [row for row in rows if part != "exploration" or row["kind"] != "not-run"]
            for row in tried:
                with self.subTest(row["where"]):
                    self.one(row, row["where"])
            if len(tried) < len(rows):
                self.skipTest(f"{len(rows) - len(tried)} of the inputs that a verdict needs were not explored. The other tests are about fixed material and do not depend on this")
        return test

    for part, names in (("cases", capability.required), ("texts", reading.requests(capability))):
        for name in names:
            test = single(part, name)
            test.__doc__ = f"{name}: {capability.cases[name]['title']}" if part == "cases" else name
            setattr(Tests, f"test_{part}_" + re.sub(r"\W+", "_", name), test)
    if capability.fixed_inputs:
        Tests.test_fixed_inputs = several("fixed")
    if generated.load_properties(capability)[0]:
        Tests.test_exploration = several("exploration")
    Tests.test_repeated_requests = several("repeated")
    return Tests


def junit(name, statement, rows):
    """A JUnit XML report, which most test tools and build servers can show. What was not answered is an error and not a failure."""
    suites = xml.Element("testsuites")
    kinds = [evaluation.KINDS[row["kind"]][0] for row in rows]
    failed, unanswered = kinds.count(evaluation.FAIL), len(kinds) - kinds.count(evaluation.FAIL) - kinds.count(evaluation.PASS)
    suite = xml.SubElement(suites, "testsuite", name=name, tests=str(len(rows)), failures=str(failed), errors=str(unanswered))
    properties = xml.SubElement(suite, "properties")
    for key, value in (("verdict", statement["predicate"]["rollup"]["verdict"]), *((name, receipt.local(statement)["comparison"][which]) for name, which in (("comparison", "result"), ("acceptance", "acceptance"), ("exploration", "exploration"))), *(("problem", problem) for problem in receipt.local(statement)["problems"])):
        xml.SubElement(properties, "property", name=key, value=value)
    for row, kind in zip(rows, kinds):
        case = xml.SubElement(suite, "testcase", classname=f"{name}.{row['part']}", name=row["where"])
        if kind != evaluation.PASS:
            xml.SubElement(case, "failure" if kind == evaluation.FAIL else "error", type=row["kind"], message=row["detail"] or row["kind"])
    return xml.tostring(suites, encoding="unicode", xml_declaration=True) + "\n"


def export(capability):
    """Every request that has one exact answer, as data for a test in any language: send `request`, compare the outcome as JSON values."""
    module, _ = generated.load_properties(capability)
    cases = [{"id": key, "about": capability.cases[key]["title"], "request": request(capability, capability.cases[key]["input"]).decode("utf-8"), "expected": capability.expected[key]["outcome"]} for key in capability.required]
    for name, (words, expected, _) in reading.requests(capability).items():
        try:
            written = {"request": words.decode("utf-8")}
            json.dumps(written, ensure_ascii=False).encode("utf-8")
        except UnicodeDecodeError:
            written = {"requestBase64": base64.b64encode(words).decode("ascii")}
        either = {"orRefused": True} if expected == reading.NOT_ANSWERED else {}
        cases.append({"id": f"text: {name}", "about": name, **written, "expected": reading.UNSUPPORTED if either else expected, **either})
    for name, data in capability.fixed_inputs:
        refused = generated.input_error(capability.specification["inputs"], data)
        if refused:
            cases.append({"id": name, "about": "an input that the profile refuses", "request": request(capability, data).decode("utf-8"), "expected": refused})
    return {
        "format": "protabyte.exported-cases/v0.1", "capability": {"id": capability.specification["id"], "version": capability.specification["version"]},
        "material": f"sha256:{capability.material()}",
        "note": "expected null means: no outcome, and a non-zero exit code or the error that the native interface uses for a request that cannot be read. orRefused means that this is right as well. Passing all of these is not a verdict.",
        "statementChecks": bool(module), "cases": cases,
    }
