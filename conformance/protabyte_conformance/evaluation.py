"""Turns recorded observations into results. It runs nothing and reads no clock, so anyone can repeat it.

Two questions are answered, and kept apart:

  comparison   Did anything that was seen differ from what was expected? This is what a developer needs while
               working, and what the native tests report. It is not a verdict.
               no-difference, difference, or incomplete if something was not seen.
               It has two parts. Acceptance is about fixed material and gives the same in every run. Exploration is
               about inputs drawn with a seed. What it finds blocks a pass, and finding nothing adds nothing to one.
  verdict      What may be said about conformance, by the rules of the Specification draft (PS-CORE, section 8).
               pass, fail, inconclusive or unverified. An expected answer that nobody other than its author has
               reviewed supports no verdict, so until then it is `unverified`, whatever the comparison says.

The same function judges a run and checks a receipt. A receipt whose results do not follow from its own
observations is refused.
"""

import hashlib

from . import documents, generated, reading
from .reviews import CHECKS, TEXTS

PASS, FAIL, INCONCLUSIVE, UNVERIFIED = "pass", "fail", "inconclusive", "unverified"
MATCHED = "matched"
# What one observation can show, with the verdict and reason of the draft. "The subject raised an error the case did not expect" is a fail.
KINDS = {
    MATCHED: (PASS, None),
    "wrong-answer": (FAIL, "value-differs"), "malformed-answer": (FAIL, "value-differs"), "crashed": (FAIL, "unexpected-error"),
    "timed-out": (INCONCLUSIVE, "cannot-decide"), "declined": (INCONCLUSIVE, "cannot-decide"),
    "not-started": (UNVERIFIED, "not-run"), "not-run": (UNVERIFIED, "not-run"),
}
SHOWN_FINDINGS, SHOWN_FIRST = 20, (FAIL, INCONCLUSIVE, UNVERIFIED)
LONGEST_DETAIL = 1000
# With statement checks, a pass needs an exploration of this many inputs that nobody could have prepared for.
REQUIRED_INPUTS = 150
# The rules that hold for every specification: how a request is read, and that it does not depend on earlier ones.
PROFILE = "PROFILE"
ACCEPTANCE, EXPLORATION = ("cases", "texts", "fixed", "repeated"), "exploration"
PARTS = (*ACCEPTANCE, EXPLORATION)
FIXED_INPUTS = "fixed-inputs"


def together(verdicts):
    """The result of several (CORE-VER-5). None of them decides by its share."""
    return next((each for each in (FAIL, UNVERIFIED, INCONCLUSIVE) if each in verdicts), PASS if verdicts else UNVERIFIED)


def _kind(specification, observation):
    """Why there is no answer to judge, or None if there is one."""
    if observation is None:
        return "not-run", None
    ended = observation["ended"]
    if ended != "exit 0":
        return {"timed out": "timed-out", "not started": "not-started"}.get(ended, "crashed"), ended
    if "unreadable" in observation:
        return "malformed-answer", observation["unreadable"]
    if observation["outcome"] == {"kind": "unsupported"}:
        return "declined", None
    problem = generated.malformed(specification, observation["outcome"])
    try:
        documents.canonical(observation["outcome"])
    except documents.DocumentError as error:
        problem = str(error)
    return ("malformed-answer", problem) if problem else (None, None)


def judge_case(specification, expected, observation):
    """(kind, detail) for one observation with one expected outcome."""
    kind, detail = _kind(specification, observation)
    if kind:
        return kind, detail
    wanted, actual = documents.canonical(expected), documents.canonical(observation["outcome"])
    return (MATCHED, None) if wanted == actual else ("wrong-answer", f"expected {wanted}, observed {actual}")


def judge_request(specification, expected, observation):
    """As judge_case, for an exact text. expected None means that the text must be refused with a non-zero exit code."""
    if expected == reading.NOT_ANSWERED:
        refused = observation is not None and observation["ended"].startswith("exit") and observation["ended"] != "exit 0"
        expected = None if refused else reading.UNSUPPORTED
    if expected == reading.UNSUPPORTED and observation and "outcome" in observation:
        return (MATCHED, None) if observation["outcome"] == expected else ("wrong-answer", "it answered for something it was not made for")
    if expected is not None or observation is None or observation["ended"] in ("timed out", "not started"):
        return judge_case(specification, expected, observation)
    if observation["ended"].startswith("exit") and observation["ended"] != "exit 0":
        return MATCHED, None
    if observation["ended"] == "exit 0":
        return "wrong-answer", "the text cannot be read under the profile, but it was accepted"
    return "crashed", observation["ended"]


def material_problems(capability, module):
    """Reasons the verification material cannot support a verdict, including answers that contradict the statements."""
    found = capability.problems()
    if module and module.SPECIFICATION != capability.identity()["sha256"]:
        found.append("the statement checks were written for another text of this specification")
    if capability.fixed_inputs and not module and not found:
        found.append("there are fixed inputs, but no statement checks to judge them")
    if not capability.required:
        found.append("no case is required, so nothing could be shown")
    if found:
        return found
    if not any(capability.expected.get(case_id, {}).get("outcome", {}).get("kind") == "output" for case_id in capability.sets[0].baseline["requiredCases"]):
        found.append("no original case has an output as its answer, and the request texts are made from one")
    for key in capability.required:
        if key not in capability.expected:
            found.append(f"{key} is required but has no expected answer")
            continue
        outcome = capability.expected[key]["outcome"]
        problem = generated.malformed(capability.specification, outcome)
        if problem:
            found.append(f"the expected answer for {key} is not an allowed outcome: {problem}")
        elif module:
            broken = [r for r, held in generated.check(module, capability.specification, capability.cases[key]["input"], outcome).items() if held is False]
            found += [f"the expected answer for {key} contradicts the statement of {r}" for r in broken]
    return found


def texts_digest(requests):
    """What a reviewer of the request texts approves: every text by digest, with what it must lead to."""
    return documents.digest({name: {"text": hashlib.sha256(words).hexdigest(), "expected": expected, "clause": clause} for name, (words, expected, clause) in requests.items()})


def reviewable(capability, module):
    """{name: (digest, author)} for everything that needs a review before a verdict can rest on it."""
    names = {key: (capability.case_digest(key), capability.set_of(key).oracle["author"]) for key in capability.required}
    author = capability.sets[0].oracle["author"]
    names[TEXTS] = texts_digest(reading.requests(capability)), author
    if module:
        names[CHECKS] = generated.load_properties(capability)[1], author
    return names


def is_covered(row):
    """Whether an answer that was worked out by hand exercises this clause. Inputs that only a check in code has judged are not enough."""
    return any(entry["case"] not in (FIXED_INPUTS, EXPLORATION) for entry in row["cases"])


class _Results:
    """Collects entries for each clause."""

    def __init__(self, clauses):
        self.clauses = {clause: [] for clause in clauses}

    def add(self, clauses, name, digest, observed, verdict, reason, held_out=False, differences=()):
        entry = {"case": name, "caseDigest": f"sha256:{digest}", "heldOut": held_out, "verdict": verdict, "oracleBasis": "independent"}
        if observed is not None:
            entry["observationDigest"] = f"sha256:{documents.digest_any(observed)}"
        if reason:
            entry["reason"] = reason
        if differences:
            entry["differences"] = list(differences)[:SHOWN_FINDINGS]
        for clause in clauses:
            self.clauses[clause].append(entry)

    def list(self, answers_reachable, beside=()):
        out = []
        for clause, entries in self.clauses.items():
            verdict = together({entry["verdict"] for entry in entries})
            reasons = sorted({entry["reason"] for entry in entries if entry["verdict"] == verdict and "reason" in entry})
            reason = ", ".join(reasons) or None
            if verdict != FAIL and not is_covered({"cases": entries}):
                verdict, reason = UNVERIFIED, "No case with an expected answer exercises this clause."
            elif verdict == PASS and answers_reachable:
                verdict, reason = UNVERIFIED, "The expected answers were within the reach of the subject. This is a rule of this verifier, and not of the draft."
            elif verdict == PASS and beside:
                verdict, reason = UNVERIFIED, f"The verifier shared its process with {', '.join(beside[:3])}{' and more' if beside[3:] else ''}, and any of it could change what it says. Start it with verify.py for a verdict. This is a rule of this verifier, and not of the draft."
            out.append({"clause": clause, "verdict": verdict, **({"reason": reason} if reason else {}), "assuranceKind": "exact", "hasIndependentOracle": bool(entries), "cases": entries})
        return out


def judge(capability, module, observations, problems, answers_reachable, every=False, beside=()):
    """{"results", "rollup", "comparison"} that follow from these observations.

    observations: {"cases": {key: observation}, "texts": {name: observation}, "fixed": [observation, ...] or None,
                   "repeated": {key: observation} or None, "exploration": {"seed", "count", "answers"} or None}
    None for "repeated" means that this kind of isolation keeps nothing between two requests, so there is nothing to try.
    beside: what was loaded in the process of the verifier and is not a part of it. Then there is no pass, and the comparison stays.
    every: also return each single comparison, as comparison["every"], for a test report.
    """
    specification = capability.specification
    findings, counts, results = [], {part: {} for part in PARTS}, _Results([*capability.requirements, PROFILE])
    rows_seen, counterexamples = [], []

    def compared(part, where, kind, detail=None):
        counts[part][kind] = counts[part].get(kind, 0) + 1
        rows_seen.append({"part": part, "where": where, "kind": kind, "detail": detail and documents.one_line(detail)[:LONGEST_DETAIL]})
        if kind != MATCHED:
            detail = None if detail is None else documents.one_line(detail)
            findings.append({"part": part, "where": where, "kind": kind, "detail": detail[:LONGEST_DETAIL] if detail else detail})

    def comparison():
        def result(parts):
            kinds = {finding["kind"] for finding in findings if finding["part"] in parts}
            return "difference" if any(KINDS[kind][0] == FAIL for kind in kinds) else "incomplete" if kinds or problems else "no-difference"

        findings.sort(key=lambda finding: SHOWN_FIRST.index(KINDS[finding["kind"]][0]))  # only the first ones are shown, so a difference must not hide behind what was not run
        return {"result": result(PARTS), "acceptance": result(ACCEPTANCE), "exploration": result((EXPLORATION,)), "counts": counts, "findings": findings[:SHOWN_FINDINGS],
                "findingsNotShown": max(0, len(findings) - SHOWN_FINDINGS), "counterexamples": counterexamples[:SHOWN_FINDINGS], **({"every": rows_seen} if every else {})}

    if problems:
        for key in capability.required:
            compared("cases", key, "not-run", "problems were found before anything was run")
        rows = results.list(False)
        for row in rows:
            row["reason"] = "source-digest-mismatch: the material or the dependencies are not what they should be, so nothing was run."
        return {"results": rows, "rollup": {"verdict": UNVERIFIED, "waivers": []}, "comparison": comparison()}

    reviews = {name: capability.reviews.missing(name, *about) for name, about in reviewable(capability, module).items()}

    def ruled(kinds, review):
        """(verdict, reason) for one entry. Without a review there is no basis for a verdict, whatever was seen (CORE-VER-2)."""
        if reviews[review]:
            return UNVERIFIED, reviews[review]
        verdict = together({KINDS[kind][0] for kind in kinds})
        return verdict, next((KINDS[kind][1] for kind in sorted(kinds) if KINDS[kind][0] == verdict), None)

    def statements(data, observation):
        """{requirement: held} for a readable answer, or nothing if there are no checks for this specification."""
        return generated.check(module, specification, data, observation["outcome"]) if module else {}

    for key in capability.required:
        case, observation = capability.cases[key], observations["cases"].get(key)
        kind, detail = judge_case(specification, capability.expected[key]["outcome"], observation)
        compared("cases", key, kind, detail)
        held = statements(case["input"], observation) if kind in (MATCHED, "wrong-answer") else {}
        if kind == MATCHED:
            # A label counts only if the check of that requirement ran, held, and would have refused another answer.
            exercised = [r for r in case["requirements"] if not module or (held.get(r) is True and generated.able_to_object(module, specification, case["input"], observation["outcome"], r))]
        else:
            exercised = [r for r in capability.requirements if r in case["requirements"] or held.get(r) is False]
        differences = [{"path": "", "expected": capability.expected[key]["outcome"], "observed": observation}] if KINDS[kind][0] == FAIL else ()
        results.add(exercised, key, capability.case_digest(key), observation, *ruled({kind}, key), capability.set_of(key).origin == "operator", differences)

    requests = reading.requests(capability)
    for name, (words, expected, clause) in requests.items():
        observation = observations["texts"].get(name)
        kind, detail = judge_request(specification, expected, observation)
        compared("texts", name, kind, detail)
        differences = [{"path": "", "expected": expected if expected is not None else "no outcome, and a non-zero exit code", "observed": observation}] if KINDS[kind][0] == FAIL else ()
        results.add([capability.requirements[0] if module is None else module.INPUT_CHECKS] if clause == reading.INPUT else [PROFILE], f"{TEXTS}: {name}",
                    documents.digest({"text": hashlib.sha256(words).hexdigest(), "expected": expected}), observation, *ruled({kind}, TEXTS), False, differences)

    def by_statement(part, title, names, inputs, answers):
        """Inputs without an expected answer. One entry for each clause that they exercise, over all of them. An exploration has an entry only where it stands in the way of a pass."""
        kinds, broken, able = {}, {}, set()
        for name, data, observation in zip(names, inputs, answers):
            (kind, detail), wrong = _kind(specification, observation), []
            if kind is None:
                held = statements(data, observation)
                wrong = sorted(r for r, holds in held.items() if holds is False)
                for r, holds in held.items():
                    if holds is False or (holds and r not in able and generated.able_to_object(module, specification, data, observation["outcome"], r)):
                        able.add(r)
                        kinds.setdefault(r, set()).add(MATCHED)
                for r in wrong:
                    kinds[r].add("wrong-answer")
                    broken.setdefault(r, []).append({"path": "", "expected": f"what the statement of {r} says about {title}, {name}", "observed": observation})
                kind = "wrong-answer" if wrong else MATCHED
                detail = f"breaks {', '.join(wrong)}: {documents.canonical(observation['outcome'])}, for {documents.shown(data)}" if wrong else None
            else:  # no answer that a statement could be compared with
                kinds.setdefault(PROFILE, set()).add(kind)
                if KINDS[kind][0] == FAIL:
                    broken.setdefault(PROFILE, []).append({"path": "", "expected": "one outcome, as the profile describes it", "observed": observation})
            compared(part, name, kind, detail)
            if part == EXPLORATION and KINDS[kind][0] == FAIL:
                counterexamples.append({"input": data, "observation": observation, "breaks": wrong or [PROFILE]})
        digest = documents.digest_any({"inputs": inputs, "statementChecks": generated.load_properties(capability)[1]})
        for r, seen in kinds.items():
            if part == EXPLORATION and seen == {MATCHED}:
                continue
            results.add([r], title, digest, answers, *ruled(seen, CHECKS), False, broken.get(r, ()))

    def untried(part, title, names, why, clauses):
        counts[part]["not-run"] = counts[part].get("not-run", 0) + len(names)
        findings.append({"part": part, "where": title, "kind": "not-run", "detail": why})
        rows_seen.extend({"part": part, "where": name, "kind": "not-run", "detail": why} for name in names)
        results.add(clauses, title, documents.digest([]), None, UNVERIFIED, "not-run")

    if capability.fixed_inputs:
        names, inputs = zip(*capability.fixed_inputs)
        if observations["fixed"] is None:
            untried("fixed", FIXED_INPUTS, names, f"none of the {len(names)} fixed inputs was tried", results.clauses)
        else:
            by_statement("fixed", FIXED_INPUTS, names, list(inputs), observations["fixed"])
    if observations["repeated"] is not None:
        kinds, differences = set(), []
        for key in capability.required:
            observation = observations["repeated"].get(key)
            kind, detail = judge_case(specification, capability.expected[key]["outcome"], observation)
            kinds.add(kind)
            compared("repeated", key, kind, detail)
            if KINDS[kind][0] == FAIL:
                differences.append({"path": "", "expected": capability.expected[key]["outcome"], "observed": observation})
        results.add([PROFILE], "repeated-requests", documents.digest([capability.case_digest(key) for key in capability.required]), observations["repeated"], *ruled(kinds, TEXTS), False, differences)

    made = observations[EXPLORATION]
    done = made["count"] if made else 0
    if made:
        by_statement(EXPLORATION, EXPLORATION, [f"input {number}" for number in range(done)], generated.inputs(module, specification, made["seed"], done), made["answers"])
    if module and done < REQUIRED_INPUTS:
        untried(EXPLORATION, EXPLORATION, [f"input {number}" for number in range(done, REQUIRED_INPUTS)], f"{REQUIRED_INPUTS - done} of the {REQUIRED_INPUTS} inputs that have to be explored before a pass were not tried", [PROFILE])

    rows = results.list(answers_reachable, beside)
    return {"results": rows, "rollup": {"verdict": together({row["verdict"] for row in rows}), "waivers": []}, "comparison": comparison()}
