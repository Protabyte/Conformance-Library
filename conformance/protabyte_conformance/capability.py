"""The verification material for one capability version, and whether it is intact."""

import functools
import json
import re
from pathlib import Path

from . import documents, generated, identity
from .reviews import Reviews

# Kept with the verifier and not with the cases, so that the cases cannot say by themselves which of them are needed.
PACKAGE = Path(__file__).resolve().parent
RECORD = PACKAGE.parent / "required-material.json"
RECORD_FORMAT = "protabyte.required-material/v0.2"
FIELD = ("name", "type", "description")
FIELD_OPTIONS = ("min", "max", "enum", "optional", "nullable")


def verifier_files():
    """Every file that decides a verdict: this package, how it is started, the checks written from the statements, and the record of what is required."""
    return identity.files((generated.PROPERTIES, PACKAGE), (PACKAGE.parent / "verify.py", PACKAGE.parent / "roles.json", RECORD))


def strangers():
    """What is loaded beside the verifier and could change what it says. See identity.py."""
    return identity.strangers([PACKAGE / name for name in identity.only_source(PACKAGE)] + [PACKAGE.parent / "verify.py"])


class CaseSet:
    """fixtures.json, oracle.json and baseline.json from one folder.

    origin: "capability" for the original cases, "additional" for cases kept beside
    them, "operator" for cases that whoever runs the verifier adds, such as held-out ones.
    """

    def __init__(self, directory, name, origin):
        self.directory, self.name, self.origin = Path(directory).resolve(), name, origin
        self.fixtures = self._read("fixtures.json", ("format", "id", "capability", "cases"))
        self.oracle = self._read("oracle.json", ("format", "id", "capability", "fixtures", "method", "author", "expected"))
        self.baseline = self._read("baseline.json", ("format", "capability", "digests", "requiredCases", "review"))
        for case in self.fixtures["cases"]:
            documents.members(case, f"a case in {name}", ("id", "title", "requirements", "input"))
        for case_id, answer in self.oracle["expected"].items():
            documents.members(answer, f"the answer for {case_id}", ("outcome", "derivation"), ("added",))
            documents.members(answer["outcome"], f"the outcome for {case_id}", ("kind",), ("output", "code", "field"))
        documents.members(self.baseline["digests"], f"digests in the baseline of {name}", ("specification", "fixtures", "oracle"))
        documents.members(self.baseline["review"], f"review in the baseline of {name}", ("status",), ("reviewer",))

    def _read(self, file, required):
        if file == "baseline.json" and not (self.directory / file).is_file():
            raise ValueError(f"{self.directory} has no baseline.json, which says which of its cases are required. Write one with: verify.py baseline {self.directory} --capability CAPABILITY")
        document = documents.members(documents.load(self.directory / file), f"{file} of {self.name}", required)
        documents.members(document["capability"], f"capability in {file} of {self.name}", ("id", "version"))
        return document

    def key(self, case_id):
        return case_id if self.origin == "capability" else f"{self.name}:{case_id}"

    def digests(self):
        return {"fixtures": documents.digest_any(self.fixtures), "oracle": documents.digest(self.oracle)}

    def identity(self):
        return {
            "name": self.name, "origin": self.origin, "required": len(self.baseline["requiredCases"]),
            "files": {name: documents.file_digest(self.directory / name) for name in ("fixtures.json", "oracle.json", "baseline.json")},
            "method": self.oracle["method"], "author": self.oracle["author"],
        }

    def problems(self, specification, requirements):
        """Reasons this set cannot support any verdict. Empty when it is intact."""
        found, cases, required = [], [case["id"] for case in self.fixtures["cases"]], self.baseline["requiredCases"]
        capability = {"id": specification["id"], "version": specification["version"]}
        for name, document in (("fixtures", self.fixtures), ("oracle", self.oracle), ("baseline", self.baseline)):
            if document["capability"] != capability:
                found.append(f"{name} was written for {document['capability']['id']} {document['capability']['version']}")
        for name, actual in {"specification": documents.digest(specification), **self.digests()}.items():
            if self.baseline["digests"][name] != actual:
                found.append(f"{name} does not match the digest in the baseline")
        if len(set(cases)) != len(cases):
            found.append("a case ID is used twice")
        if self.oracle["fixtures"] != self.fixtures["id"]:
            found.append("the oracle was written for other fixtures")
        for case in self.fixtures["cases"]:
            if not case["requirements"] or set(case["requirements"]) - set(requirements):
                found.append(f"{case['id']} is not linked to a requirement in this specification")
        found += [f"{case_id} is in the fixtures but is not required" for case_id in cases if case_id not in required]
        found += [f"{case_id} is required but is not in the fixtures" for case_id in required if case_id not in cases]
        found += [f"{case_id} has an expected answer but is not in the fixtures" for case_id in self.oracle["expected"] if case_id not in cases]
        if len(set(required)) != len(required):
            found.append("a required case is listed twice")
        return found if self.origin == "capability" else [f"{self.name}: {problem}" for problem in found]


class Capability:
    """spec.json with its cases, the sets in additional/, the fixed inputs, and any sets the operator adds.

    A set only ever adds cases. It never takes the place of the capability's own.
    """

    def __init__(self, directory, evidence=(), reviews=None):
        self.directory = Path(directory).resolve()
        self.specification_path = self.directory / "spec.json"
        self.specification = self._readable(documents.load(self.specification_path))
        self.requirements = [r["id"] for r in self.specification["requirements"]]
        self.sets = [CaseSet(self.directory, "original", "capability")]
        self.sets += [CaseSet(folder, folder.name, "additional") for folder in sorted((self.directory / "additional").glob("*")) if folder.is_dir()]
        evidence = [evidence] if isinstance(evidence, (str, Path)) else evidence or ()
        self.sets += [CaseSet(folder, f"operator-{number}", "operator") for number, folder in enumerate(evidence, 1)]
        self.cases, self.expected, self.required = {}, {}, []
        for each in self.sets:
            self.cases.update({each.key(case["id"]): case for case in each.fixtures["cases"]})
            self.expected.update({each.key(case_id): answer for case_id, answer in each.oracle["expected"].items()})
            self.required += [each.key(case_id) for case_id in each.baseline["requiredCases"]]
        self.fixed_inputs = self._fixed_inputs()
        if reviews is not None and not Path(reviews).is_file():
            raise documents.DocumentError(f"there is no file {reviews} with reviews")
        self.reviews = Reviews([Path(reviews) if reviews else self.directory / "reviews.json", *(each.directory / "reviews.json" for each in self.sets if each.origin == "operator")])

    @staticmethod
    def _readable(specification):
        documents.members(specification, "spec.json", ("format", "id", "version", "title", "summary", "inputs", "outputs", "errors", "requirements"))
        for part in ("inputs", "outputs"):
            for field in specification[part]:
                documents.members(field, f"a field in {part}", FIELD, FIELD_OPTIONS)
            documents.no_repeats([field["name"] for field in specification[part]], f"the name in {part}")
        for error in specification["errors"]:
            documents.members(error, "an error", ("code", "description"))
        for requirement in specification["requirements"]:
            documents.members(requirement, "a requirement", ("id", "statement", "rule"))
            documents.members(requirement["rule"], f"the rule of {requirement['id']}", (), ("profile", "error", "when", "output", "value", "assert"))
        documents.no_repeats([requirement["id"] for requirement in specification["requirements"]], "the requirement")
        return specification

    def _fixed_inputs(self):
        """[(ID, input)] from fixed-inputs.json: the same in every run, without expected answers, judged by the statement checks."""
        path = self.directory / "fixed-inputs.json"
        self.fixed_inputs_are_for = self.name()
        if not path.is_file():
            return []
        document = documents.members(documents.load(path), path.name, ("format", "capability", "method", "author", "inputs"))
        written_for = documents.members(document["capability"], f"capability in {path.name}", ("id", "version"))
        self.fixed_inputs_are_for = f"{written_for['id']} {written_for['version']}"
        for each in document["inputs"]:  # what is inside `input` is not checked, because refusing undeclared names is one of the things that it tests
            documents.members(each, "a fixed input", ("id", "why", "input"))
        documents.no_repeats([each["id"] for each in document["inputs"]], "the fixed input")
        return [(each["id"], each["input"]) for each in document["inputs"]]

    def problems(self):
        found = [problem for each in self.sets for problem in each.problems(self.specification, self.requirements)]
        if self.fixed_inputs_are_for != self.name():
            found.append(f"fixed-inputs.json was written for {self.fixed_inputs_are_for}")
        return found or self._not_as_recorded()

    def name(self):
        return f"{self.specification['id']} {self.specification['version']}"

    def files(self):
        """{name: digest of the stored bytes} for everything that says what this capability means and how it is judged.

        Every file in its folder, so that none can be left out by forgetting to list it, and the two documents outside
        it that its statements rely on. Not the reviews: they are about these files, and name them by digest.
        """
        files = {path.relative_to(self.directory).as_posix(): path for path in sorted(self.directory.rglob("*"))
                 if path.is_file() and path != self.directory / "reviews.json" and not any(part.startswith(".") for part in path.relative_to(self.directory).parts)}
        shared = self.directory.parents[2]
        for name in ("PROFILE.md", "schema/specification.schema.json"):
            files[f"specification/{name}"] = shared / name
        return {name: documents.file_digest(path) if path.is_file() else None for name, path in files.items()}

    def suite(self):
        """The list behind the material digest. Nothing that the verifier itself brings along is in it, except the checks for this capability."""
        return {"capability": {"id": self.specification["id"], "version": self.specification["version"]}, "files": self.files(), "statementChecks": generated.load_properties(self)[1],
                "addedByOperator": [{"name": each.name, "files": each.identity()["files"]} for each in self.sets if each.origin == "operator"]}

    def material(self):
        """One digest over the specification, its meaning, all its cases and answers, the statement checks, and the sets that the operator added."""
        return documents.digest(self.suite())

    def approval(self):
        """The digest that somebody outside the author's reach approves and keeps: the material, the verifier that applies it, and the Python that runs it."""
        return documents.digest({"material": self.material(), "verifier": verifier_files(), "runtime": identity.runtime()})

    def contents(self):
        """What has to be there for this capability, and which text of spec.yaml its spec.json was made from. A set that an operator adds is not a part of this."""
        return {"material": documents.digest({**self.suite(), "addedByOperator": []}), "sets": [each.name for each in self.sets if each.origin != "operator"], "fixedInputs": len(self.fixed_inputs),
                "statementChecks": generated.load_properties(self)[1], "specJsonIsDerivedFrom": {"spec.yaml": self.files().get("spec.yaml")}}

    def _not_as_recorded(self):
        """A whole set, the fixed inputs or the statement checks can go missing without leaving a trace in the files that remain."""
        recorded = {name: value for name, value in _record()["capabilities"].get(self.name(), {}).items() if name != "suiteVersion"} or None
        if recorded is None:
            return [f"{RECORD.name} does not say what belongs to {self.name()}"]
        now = self.contents()
        absent = [name.removeprefix("specification/") for name, digest in self.files().items() if digest is None]
        if absent:
            return [f"{absent[0]}, which says what the specification means, is not here"]
        if recorded["statementChecks"] and not now["statementChecks"]:
            return ["the statement checks are recorded as required, but they are not here"]
        if now["statementChecks"] != recorded["statementChecks"]:
            return ["the statement checks are not the recorded ones"]
        missing = [f"the set {name} is recorded as required, but it is not here" for name in recorded["sets"] if name not in now["sets"]]
        if missing:
            return missing
        if now["fixedInputs"] != recorded["fixedInputs"]:
            return [f"{recorded['fixedInputs']} fixed inputs are recorded as required, and {now['fixedInputs']} are here"]
        if now["specJsonIsDerivedFrom"] != recorded["specJsonIsDerivedFrom"]:
            return ["spec.json was made from another text of spec.yaml than the one that is here"]
        return ["the material is not the recorded one"] if now["material"] != recorded["material"] else []

    def suite_version(self):
        """The version under which this material was recorded. An input that is added later belongs to a later one."""
        return _record()["capabilities"].get(self.name(), {}).get("suiteVersion", "not-recorded")

    def folders(self):
        """Where the expected answers are. The subject must not be able to read these."""
        return [each.directory for each in self.sets]

    def identity(self):
        return {"id": self.specification["id"], "version": self.specification["version"], "sha256": documents.digest(self.specification)}

    def set_of(self, key):
        return next(each for each in self.sets if (each.name if each.origin != "capability" else "") == key.rpartition(":")[0])

    def named(self, names):
        """The keys of these cases. The name of the set can be left out, and then every case with that ID is meant."""
        unknown = [name for name in names if not any(name in (key, key.rpartition(":")[2]) for key in self.required)]
        if unknown:
            raise LookupError(f"no such case: {', '.join(unknown)}")
        return [key for key in self.required if key in names or key.rpartition(":")[2] in names]

    @functools.cached_property
    def _texts(self):
        files = self.files()
        return {name: files[name] for name in ("spec.json", "specification/PROFILE.md")}

    def case_digest(self, key):
        """What a reviewer of one answer approves: the case, the answer, and the texts that it was worked out from."""
        return documents.digest_any({"texts": self._texts, "case": self.cases[key], "answer": self.expected[key]})


def _record():
    if not RECORD.is_file():
        return {"format": RECORD_FORMAT, "capabilities": {}}
    record = documents.members(documents.load(RECORD), RECORD.name, ("format", "capabilities"))
    if record["format"] != RECORD_FORMAT:
        raise documents.DocumentError(f"{RECORD.name} has another format: {record['format']}")
    for name, about in record["capabilities"].items():
        documents.members(about, f"{name} in {RECORD.name}", ("suiteVersion", "material", "sets", "fixedInputs", "statementChecks", "specJsonIsDerivedFrom"))
        documents.members(about["specJsonIsDerivedFrom"], f"specJsonIsDerivedFrom of {name} in {RECORD.name}", ("spec.yaml",))
    return record


def write_record(capability, suite=None):
    """Note what belongs to this capability now. Like a baseline, this says what is there and not that it is right.

    suite: a new version for changed material. The old version keeps its meaning, so it cannot be used again.
    """
    record, now = _record(), capability.contents()
    before = record["capabilities"].get(capability.name(), {})
    version = suite or before.get("suiteVersion", "1.0.0")
    if not re.fullmatch(r"(0|[1-9][0-9]*)([.](0|[1-9][0-9]*)){2}", version):
        raise ValueError(f"{version} is not a version such as 1.2.0")
    if before and before["material"] != now["material"] and version == before["suiteVersion"]:
        raise ValueError(f"the material of {capability.name()} has changed since version {version} of its suite was recorded. Give the changed suite a new version with --suite, and have it reviewed")
    record["capabilities"][capability.name()] = {"suiteVersion": version, **now}
    RECORD.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def write_baseline(directory, specification_directory=None):
    """Pin the current material. A person decides whether it is right; this only records what it is."""
    directory = Path(directory)
    specification = documents.load(Path(specification_directory or directory) / "spec.json")
    fixtures, oracle = documents.load(directory / "fixtures.json"), documents.load(directory / "oracle.json")
    baseline = {
        "format": "protabyte.baseline/v0.1",
        "capability": {"id": specification["id"], "version": specification["version"]},
        "digests": {
            "specification": documents.digest(specification),
            "fixtures": documents.digest_any(fixtures),
            "oracle": documents.digest(oracle),
        },
        "requiredCases": [case["id"] for case in fixtures["cases"]],
        "review": {"status": "not-reviewed", "reviewer": None},
    }
    (directory / "baseline.json").write_text(json.dumps(baseline, indent=2) + "\n", encoding="utf-8")
