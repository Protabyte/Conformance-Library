"""Runs a verification, writes it down as an evidence statement, and examines such a statement.

The content is an evidence statement in the form ps/evidence/0.1 of the Specification draft, carried by an unsigned
in-toto Statement. What the draft has no place for is under extensions.LOCAL.

Four questions are kept apart, because an answer to one says nothing about the others:

  consistent   do the results follow from the observations in the receipt?
  current      does the receipt describe the files and the machine that are here now?
  authentic    who wrote it? Not established: nothing here is signed.
  reproduced   does the same run, done again here, give the same observations?
"""

import json
import platform
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from . import VERSION, documents, evaluation, generated, identity, reading
from .capability import PACKAGE, strangers, verifier_files
from .evaluation import judge, material_problems
from .isolation import IMAGE_NAME, TIMEOUT_SECONDS, Stage
from .observer import ask, ask_all, observe, request

STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
# A placeholder in a reserved domain. It must be replaced before anything is published.
PREDICATE_TYPE = "https://protabyte.example/attestation/conformance/v0.4"
EVIDENCE_FORMAT = "ps/evidence/0.1"
TEST_RESULT_TYPE = "https://in-toto.io/attestation/test-result/v0.1"
BINDING = "command: protabyte.invoke/v0.1"
ROLES = Path(__file__).resolve().parents[1] / "roles.json"
UNNAMED = "not declared"
ALONE = {"total": 1, "reported": 1, "selection": "One run, made without the command line, which would have counted it."}


def _limitations(capability, module, observations, approved, execution, results, implementation):
    """What this receipt does not show. Worked out from the facts, so that leaving one out is noticed."""
    said = [
        "It holds for the listed cases, request texts and inputs. Other inputs were not tried, and a rare mistake can be missed.",
        "It assumes a program that is not trying to deceive. The isolation guards against accidents, and was not certified against an attacker.",
        "This receipt is not signed. It is a local record: whoever holds the file could have written all of it, including the observations.",
        "extensions.LOCAL.implementation.reported comes from the implementation itself.",
        "An answer for a version that does not exist counts as wrong. The profile does not say so: it is a rule of this verifier.",
        "The verifier runs on the Python that it names, and trusts it and the operating system.",
        "Whether spec.yaml and spec.json say the same is checked by the tests of this project and not by the verifier, which reads only spec.json.",
    ]
    missing = [name for name, about in evaluation.reviewable(capability, module).items() if capability.reviews.missing(name, *about)] if results else []
    if missing:
        said.append(f"{len(missing)} parts of the material have no valid review by anyone but their author, so no verdict can rest on them.")
    if capability.reviews.records and all(record.get("reviewerKind") != "human" for record in capability.reviews.records):
        said.append("No review names a human reviewer.")
    if not module or not observations["exploration"]:
        said.append("No inputs were drawn at random.")
    else:
        said.append("The exploration depends on its seed. Finding nothing shows nothing more, and is not counted as a part of any result.")
    if observations["repeated"] is None:
        said.append("Whether an answer depends on earlier requests was not tried, because every request had a container of its own.")
    if approved is None:
        said.append("Nobody outside the run named the approved material, so a joint change to cases, answers, checks and the record of what is required would go unnoticed.")
    if execution["mechanism"] == "none":
        said.append("The implementation could have read the expected answers while it ran.")
    elif execution["answersReachable"]:
        said.append("Nothing showed that the implementation could not read the expected answers while it ran.")
    if not implementation.manifest["dependencyLocks"]:
        said.append("The manifest names no lock file, so nothing says whether any of its files belongs to a library.")
    return {
        "uncoveredClauses": [row["clause"] for row in results if not evaluation.is_covered(row)],
        "unverifiableClauses": [], "characterizationOnlyClauses": [], "absenceCheckedAt": [], "other": said,
    }


def _independence(capability, implementation, operator):
    """Who did what, as they say themselves. Nothing here can check it."""
    roles = documents.members(documents.load(ROLES), ROLES.name, ("format", "specifier", "verifierAuthor", "modelLineage"))
    for each in roles["modelLineage"]:
        documents.members(each, f"modelLineage in {ROLES.name}", ("role", "family", "provider", "sharedContextWith"))
    authors = sorted({each.oracle["author"] for each in capability.sets})
    not_separated = lambda statement: {"separated": "no", "statement": statement}
    return {
        "parties": {
            "specifier": roles["specifier"], "implementer": implementation.manifest.get("implementer", UNNAMED), "oracleAuthor": "; ".join(authors),
            "reviewer": "; ".join(capability.reviews.reviewers()) or "nobody", "observer": operator, "verifier": operator,
        },
        "authorship": not_separated("Specification, expected answers, statement checks and this verifier have one author."),
        "information": not_separated("Every case and answer in the capability's folder can be read by anyone who has the repository. Cases marked heldOut were added by the operator, who has to say who saw them."),
        "derivation": {"separated": "yes", "statement": "The authors state that every expected answer was worked out from the statements and none from a program."},
        "method": {"separated": "partly", "statement": "Answers were worked out by hand. The statement checks test properties of an answer, in whole numbers, and are code by the same author."},
        "organization": {"separated": "not-declared", "statement": ""},
        "modelLineage": roles["modelLineage"],
    }


def _assemble(capability, implementation, stage, given):
    """The whole statement. Only what is in `given` is taken as it is: observations, issuedAt, approved, operator and runs. The rest is measured or worked out."""
    module, properties_digest = generated.load_properties(capability)
    reported, files, execution = implementation.identify(stage), stage.files, stage.facts()
    observations, approved = given["observations"], given["approved"]
    problems = material_problems(capability, module) + implementation.problems(reported, execution["mechanism"])
    if stage.specification != capability.identity()["sha256"]:
        problems.append("the implementation was given another specification than the one that was judged")
    if approved is not None and approved != capability.approval():
        problems.append("the verification material is not the approved one")
    if identity.changed_since_start(PACKAGE):
        problems.append("a source file of the verifier was changed after it was started")
    made, own, beside = observations["exploration"], verifier_files(), strangers()
    judged = judge(capability, module, observations, problems, execution["answersReachable"], beside=beside)
    about, subject = capability.identity(), documents.digest(files)
    environment = {"os": platform.system(), "osRelease": platform.release(), "architecture": platform.machine(), "verifierRuntime": f"Python {platform.python_version()}"}
    return {
        "_type": STATEMENT_TYPE,
        "subject": [{"name": implementation.manifest["id"], "digest": {"sha256": subject}}],
        "predicateType": PREDICATE_TYPE,
        "predicate": {
            "format": EVIDENCE_FORMAT,
            "id": f"{implementation.manifest['id']}/{implementation.manifest['version']}/{about['id']}/{about['version']}/{subject[:12]}/{given['issuedAt']}",
            "issuedAt": given["issuedAt"],
            "issuer": given["operator"],
            "subject": {"name": implementation.manifest["id"], "version": implementation.manifest["version"], "digest": f"sha256:{subject}", "configuration": "The command in the manifest, with the small environment in extensions.LOCAL.execution."},
            "binding": BINDING,
            "specification": {"id": about["id"], "version": about["version"], "digest": f"sha256:{documents.file_digest(capability.specification_path)}"},
            "suite": {"id": f"{about['id']}.suite", "version": capability.suite_version(), "digest": f"sha256:{capability.material()}"},
            "verifier": {"id": "protabyte-conformance", "version": VERSION, "digest": f"sha256:{documents.digest({'files': own, 'runtime': identity.runtime()})}"},
            "results": judged["results"],
            "rollup": judged["rollup"],
            "applicability": {
                "configuration": "Exactly the files and programs named in extensions.LOCAL.",
                "environment": " ".join((environment["os"], environment["osRelease"], environment["architecture"])),
                "inputDomain": "The cases, request texts and inputs that were tried. Nothing is asserted about others.",
            },
            "limitations": _limitations(capability, module, observations, approved, execution, [] if problems else judged["results"], implementation),
            "independence": _independence(capability, implementation, given["operator"]),
            "recheckability": {"level": "R2", "access": "All observations are in this statement, and the material is in the repository that holds the suite. Whoever has both can repeat the judgement, and with the program also the run (R3): check --reproduce."},
            "runs": given["runs"],
            "extensions": {"LOCAL": {
                "comparison": judged["comparison"],
                "problems": problems,
                "suite": capability.suite(),
                "sets": [each.identity() for each in capability.sets],
                "reviews": {"files": capability.reviews.digests(), "reviewers": capability.reviews.reviewers()},
                "approval": {"sha256": capability.approval(), "approved": approved},
                "implementation": {
                    "files": files,
                    "dependencyLocks": implementation.locks(),
                    "packages": implementation.measured(execution["mechanism"]),
                    "reported": reported,
                },
                "verifierFiles": own,
                "verifierRuntime": identity.runtime(),
                "besideTheVerifier": beside,
                "statementChecks": properties_digest,
                "execution": execution,
                "environment": environment,
                "observations": observations,
                "exploredInputsSha256": generated.digest(generated.inputs(module, capability.specification, made["seed"], made["count"])) if made else None,
            }},
        },
    }


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local(statement):
    return statement["predicate"]["extensions"]["LOCAL"]


def run(capability, implementation, only=None, seed=None, count=None, isolation=None, approved=None, timeout=TIMEOUT_SECONDS, operator=UNNAMED, count_run=None):
    """Observe, judge and build the receipt. Cases outside `only` stay unobserved, and then so does everything else.

    count_run: given the subject and the material, says how many runs there were with this one.
    """
    module, _ = generated.load_properties(capability)
    seed = secrets.token_hex(8) if seed is None else str(seed)
    count = evaluation.REQUIRED_INPUTS if count is None else count
    protected = capability.folders()
    with Stage(implementation, capability.specification_path, protected, isolation) as stage:
        remembers = stage.mechanism != "container"  # there, nothing that a program writes outlives its request
        observations = {"cases": {}, "texts": {}, "fixed": None, "repeated": {} if remembers else None, "exploration": None}
        blocked = material_problems(capability, module) or implementation.problems(implementation.identify(stage), stage.mechanism) or (approved is not None and approved != capability.approval())
        if not blocked and only is not None:
            observations["cases"] = observe(stage, capability, [c for c in capability.required if c in only], timeout)
        elif not blocked:
            with ThreadPoolExecutor(max_workers=1) as beside:
                again = beside.submit(_one_after_the_other, capability, implementation, isolation, timeout) if remembers else None
                observations["cases"] = observe(stage, capability, capability.required, timeout)
                requests = reading.requests(capability)
                observations["texts"] = dict(zip(requests, ask_all(stage, [words for words, _, _ in requests.values()], timeout)))
                if capability.fixed_inputs:
                    observations["fixed"] = ask_all(stage, [request(capability, data) for _, data in capability.fixed_inputs], timeout)
                observations["repeated"] = again.result() if again else None
                if module and count:
                    data = generated.inputs(module, capability.specification, seed, count)
                    observations["exploration"] = {"seed": seed, "count": count, "answers": ask_all(stage, [request(capability, each) for each in data], timeout)}
        runs = count_run(documents.digest(stage.files), capability.approval()) if count_run else ALONE
        return _assemble(capability, implementation, stage, {"observations": observations, "issuedAt": _now(), "approved": approved, "operator": operator, "runs": runs})


def _one_after_the_other(capability, implementation, isolation, timeout):
    """Every case again, in one folder that the program may write to, so that an answer it remembered from another request shows."""
    with Stage(implementation, capability.specification_path, capability.folders(), isolation, keeps=True) as stage:
        return {key: ask(stage, request(capability, capability.cases[key]["input"]), timeout) for key in capability.required}


def _unreadable_observations(capability, observations):
    """Why this part of a receipt cannot be judged at all, or None."""
    def observation(value):
        return isinstance(value, dict) and isinstance(value.get("ended"), str) and re.fullmatch(r"exit \d{1,3}|signal \d{1,2}|timed out|not started", value["ended"]) and (
            value.keys() == {"ended"} if value["ended"] != "exit 0" else value.keys() == {"ended", "outcome"} or (value.keys() == {"ended", "unreadable"} and isinstance(value["unreadable"], str)))

    if not isinstance(observations, dict) or observations.keys() != set(evaluation.PARTS):
        return f"observations must hold {', '.join(evaluation.PARTS)}"
    for part, known in (("cases", capability.required), ("texts", reading.requests(capability)), ("repeated", capability.required)):
        if part == "repeated" and observations[part] is None:
            continue
        if not isinstance(observations[part], dict) or not all(observation(value) for value in observations[part].values()):
            return f"observations.{part} is not a list of observations"
        if set(observations[part]) - set(known):
            return f"observations.{part} names something that does not exist: {sorted(set(observations[part]) - set(known))[0]}"
    fixed, made = observations["fixed"], observations["exploration"]
    if (fixed is not None or made is not None) and generated.load_properties(capability)[0] is None:
        return "observations cannot be judged, because there are no statement checks for this specification"
    if fixed is not None and not (isinstance(fixed, list) and len(fixed) == len(capability.fixed_inputs) and all(observation(value) for value in fixed)):
        return "observations.fixed does not hold one observation for each input"
    if made is not None:
        if not isinstance(made, dict) or made.keys() != {"seed", "count", "answers"} or not isinstance(made["seed"], str) or type(made["count"]) is not int or not isinstance(made["answers"], list):
            return "observations.exploration must hold seed, count and answers"
        if not 0 < made["count"] == len(made["answers"]) or not all(observation(value) for value in made["answers"]):
            return "observations.exploration does not hold one observation for each input"
    return None


def _unreadable_runs(runs):
    return not isinstance(runs, dict) or runs.keys() != {"total", "reported", "selection"} or type(runs["total"]) is not int or runs["total"] < 1 or runs["reported"] != 1 or type(runs["reported"]) is not int or not isinstance(runs["selection"], str)


_ABSENT = object()  # so that a member with the value null is not taken for one that is not there
# Whatever is worked out from other parts of the receipt can only differ if the receipt was edited.
DERIVED = ("predicate.results", "predicate.rollup", "predicate.limitations", "predicate.recheckability", "predicate.applicability.inputDomain", "predicate.extensions.LOCAL.comparison", "predicate.extensions.LOCAL.problems")


def _differences(then, now, name=""):
    if isinstance(then, dict) and isinstance(now, dict):
        return [found for key in sorted(then.keys() | now.keys()) for found in _differences(then.get(key, _ABSENT), now.get(key, _ABSENT), f"{name}.{key}" if name else str(key))]
    # Compared as text, so that 1, 1.0 and true are different here too.
    return [] if repr(then) == repr(now) else [name]


def examine(receipt, capability, implementation, approved=None, reproduce=False):
    """What a receipt is worth here and now: {"verdict", "comparison", "consistent", "current", "authentic", "approved", "reproduced", "reasons"}.

    The verdict is anything else than unverified only if the same run, done again, gives the same observations. The run is
    repeated with the inputs of the receipt and no others, so that one receipt always leads to one answer.
    Whether the material is the approved one is answered from `approved`, which comes from whoever asks, and never from the receipt.
    """
    result = {"verdict": evaluation.UNVERIFIED, "comparison": None, "consistent": False, "current": False, "authentic": "not established", "approved": "not established", "reproduced": None, "reasons": []}

    def refuse(reason):
        result["reasons"].append(documents.one_line(reason))
        return result

    if not isinstance(receipt, dict) or receipt.keys() != {"_type", "subject", "predicateType", "predicate"} or not isinstance(receipt["predicate"], dict):
        return refuse("this is not a receipt")
    if receipt["predicateType"] != PREDICATE_TYPE:
        return refuse(f"this receipt has another format: {receipt['predicateType']}. Receipts in earlier formats belong to earlier versions of the verifier, whose results do not count any more")
    predicate = receipt["predicate"]
    own = predicate.get("extensions", {}).get("LOCAL") if isinstance(predicate.get("extensions"), dict) else None
    if not isinstance(own, dict):
        return refuse("this is not a receipt of this verifier")
    issued, operator = predicate.get("issuedAt"), predicate.get("issuer")
    if not isinstance(issued, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", issued) or issued > _now():
        return refuse("issuedAt is not a moment in the past")
    if not isinstance(operator, str) or _unreadable_runs(predicate.get("runs")):
        return refuse("issuer or runs cannot be read")
    pinned = own["approval"].get("approved") if isinstance(own.get("approval"), dict) else None
    if approved is not None and approved != capability.approval():
        result["approved"] = False
        return refuse("the material or the verifier here is not the approved one")
    if approved is not None:
        result["approved"] = True
    unreadable = _unreadable_observations(capability, own.get("observations"))
    if unreadable:
        return refuse(unreadable)

    execution = own.get("execution")
    mechanism = execution.get("mechanism") if isinstance(execution, dict) else None
    images = [name[6:] for name in (execution.get("programs") or {}) if name.startswith("image ")] if mechanism == "container" else []
    mechanism = f"container:{images[0]}" if images else mechanism if mechanism in ("macos-sandbox", "none") else None
    if mechanism is None or (images and not re.fullmatch(IMAGE_NAME, images[0])):
        return refuse("execution.mechanism is not one of the known ones")
    given = {"observations": own["observations"], "issuedAt": issued, "approved": pinned, "operator": operator, "runs": predicate["runs"]}
    with Stage(implementation, capability.specification_path, capability.folders(), mechanism) as stage:
        rebuilt = _assemble(capability, implementation, stage, given)
    changed = _differences(receipt, rebuilt)
    edited = [name for name in changed if name.startswith(DERIVED)]
    outdated = [name for name in changed if name not in edited]
    result["current"] = not outdated
    short = lambda names: ", ".join(name.removeprefix("predicate.").removeprefix("extensions.LOCAL.") for name in names)
    if outdated:
        result["reasons"] += [documents.one_line("changed since, or edited: " + short(outdated)), "so its results cannot be worked out again from these files"]
        return result
    result["consistent"] = not edited
    if edited:
        return refuse("the results do not follow from the observations: " + short(edited))

    verdict, comparison = predicate["rollup"]["verdict"], own["comparison"]["result"]
    if not reproduce:
        # The same for every verdict: a made-up fail harms someone else's work as a made-up pass helps its author's.
        return refuse(f"it says {verdict} ({comparison}), but nothing shows that this run took place. Repeat it with --reproduce")
    observed = own["observations"]
    made = observed["exploration"]
    only = None if made or observed["texts"] else list(observed["cases"])
    again = local(run(capability, implementation, only, made["seed"] if made else None, made["count"] if made else 0, mechanism, pinned))
    differing = _differences(observed, again["observations"], "observations")
    result["reproduced"] = not differing
    if differing:
        return refuse(f"running it again gave other observations in {len(differing)} places, first in {differing[0]}")
    result["verdict"], result["comparison"] = verdict, comparison
    return result


def as_test_result(receipt):
    """The standard in-toto test-result form of a receipt that was just made, or None when that form cannot express the verdict."""
    predicate, own = receipt["predicate"], local(receipt)
    result = {"pass": "PASSED", "fail": "FAILED"}.get(predicate["rollup"]["verdict"])
    if result is None:
        return None
    bad = {case["case"] for row in predicate["results"] for case in row["cases"] if case["verdict"] != "pass"}
    plain = lambda reference: {"name": reference["id"], "digest": {"sha256": reference["digest"].removeprefix("sha256:")}}
    return {
        "_type": STATEMENT_TYPE,
        "subject": receipt["subject"],
        "predicateType": TEST_RESULT_TYPE,
        "predicate": {
            "result": result,
            "configuration": [plain(predicate[name]) for name in ("specification", "suite", "verifier")],
            "passedTests": [case for case in own["observations"]["cases"] if case not in bad],
            "warnedTests": [],
            "failedTests": sorted(bad),
        },
    }


def text(value, indent=0):
    """JSON with one item on a line, unless the item is short. Keeps a receipt readable."""
    short = json.dumps(value, ensure_ascii=False)
    if not isinstance(value, (dict, list)) or len(short) + indent <= 150:
        return short
    pad = "\n" + " " * (indent + 2)
    items = [f"{json.dumps(k, ensure_ascii=False)}: {text(v, indent + 2)}" for k, v in value.items()] if isinstance(value, dict) else [text(v, indent + 2) for v in value]
    left, right = "{}" if isinstance(value, dict) else "[]"
    return left + pad + ("," + pad).join(items) + "\n" + " " * indent + right
