"""Command line. Start it with conformance/verify.py.

  run CAPABILITY IMPLEMENTATION [options]
      Verify, and optionally write a receipt. The first line names the verdict, the second what was seen.
      Exit code: 0 pass, 1 fail, 2 inconclusive, 3 unverified. No verdict at all: 64 for a wrong command,
      65 for anything else.
      --receipt FILE       write the receipt
      --test-result FILE   write the standard in-toto test-result form as well
      --junit FILE         write every single comparison as a JUnit XML report
      --reviews FILE       who reviewed the expected answers, instead of reviews.json beside spec.json
      --operator NAME      who runs this. The receipt names them as observer, verifier and issuer
      --evidence DIR       add a set of cases that is kept elsewhere, such as held-out ones. Can be repeated.
                           The receipt then holds the observed answers to them, so keep it with them.
      --approved SHA256    the digest that someone else approved (see `material`)
      --isolation HOW      macos-sandbox, container:IMAGE or none. With none, a pass is not possible.
      --seed TEXT          explore the inputs of an earlier run again. New ones are drawn otherwise.
      --count N            how many inputs to explore. With fewer than 150 a pass is not possible.
      --only CASE ...      run only these cases. The result is then never a pass.
  test CAPABILITY IMPLEMENTATION [the same options]
      The same run for daily work: did anything differ? Exit code: 0 no difference, 1 a difference,
      2 something was not seen. This is not a verdict.
  check RECEIPT CAPABILITY IMPLEMENTATION [--reproduce] [--approved SHA256] [--evidence DIR] [--reviews FILE]
      Say what the receipt is worth now. Without --reproduce that is never more than unverified,
      whatever the receipt says, because nothing in a file shows that a run took place. With it, the same
      run is done again, with the same inputs. For others, start a run of your own.
  material CAPABILITY [--record [--suite VERSION] | --list] [--evidence DIR]
      Print one digest over the specification and its meaning, all cases and answers, the statement
      checks, the verifier and the Python that runs it. Whoever approves them keeps it, and gives it to
      `run` and `check`. With --evidence it covers those sets too, and the same ones have to be given there.
      --list prints what it covers. --record notes in conformance/required-material.json what belongs
      to the capability, so that something that goes missing is noticed.
  review-sheet CAPABILITY
      Print every expected answer with its statement, its derivation and its digest, for a person who
      reviews them, and what their record in reviews.json has to look like. It writes nothing.
  export CAPABILITY
      Print every request that has one exact answer, as JSON for native tests in any language.
  statements CAPABILITY
      Print what an implementer or reviewer may see: fields, statements and case inputs,
      without the executable rules and without any expected result.
  baseline DIR [--capability DIR]
      Pin the digests of spec.json, fixtures.json and oracle.json in DIR/baseline.json,
      and make every case required. --capability says where spec.json is if not in DIR.
"""

import argparse
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import documents, evaluation, generated, identity, receipt, regression
from .capability import Capability, verifier_files, write_baseline, write_record
from .observer import Implementation
from .receipt import local
from .reviews import CHECKS, TEXTS

EXIT = {"pass": 0, "fail": 1, "inconclusive": 2, "unverified": 3}
TEST_EXIT = {"no-difference": 0, "difference": 1, "incomplete": 2}
RUNS = Path(__file__).resolve().parents[2] / "out" / "runs.jsonl"


class Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse would exit with 2, and that means inconclusive here
        self.print_usage(sys.stderr)
        self.exit(64, f"no verdict, the command is wrong: {message}\n")


def count_run(subject, approval):
    """Note this run, and say how many there were with the same program, material and verifier (CORE-EVD-10)."""
    try:
        RUNS.parent.mkdir(exist_ok=True)
        with open(RUNS, "a+", encoding="utf-8") as log:
            log.write(json.dumps({"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "subject": subject, "approval": approval}) + "\n")
            log.seek(0)
            total = sum(line.get("subject") == subject and line.get("approval") == approval for line in map(json.loads, log))
    except (OSError, ValueError):
        return {"total": 1, "reported": 1, "selection": "Runs could not be counted here, so there may have been others."}
    return {"total": total, "reported": 1, "selection": "This is one run of those that this copy of the verifier counted for the same program, material and verifier. The count is kept in a local file that its owner can change."}


def review_sheet(capability):
    module, _ = generated.load_properties(capability)
    names = evaluation.reviewable(capability, module)
    statements = {r["id"]: r["statement"] for r in capability.specification["requirements"]}
    print(f"# Review sheet for {capability.name()}\n")
    print("Work out each answer from the statements and PROFILE.md before you look at the one below. Someone who wrote the answers cannot review them.\n")
    for clause, statement in statements.items():
        print(f"- **{clause}** {statement}")
    for key in capability.required:
        case, answer = capability.cases[key], capability.expected[key]
        print(f"\n## {key}: {case['title']}\n\nExercises {', '.join(case['requirements'])}\n\nInput: `{json.dumps(case['input'], ensure_ascii=False)}`\n\nExpected: `{json.dumps(answer['outcome'], ensure_ascii=False)}`\n\nReasoning: {answer['derivation']}\n\nDigest: `sha256:{names[key][0]}`")
    print("\n## Two more parts\n\nThe request texts are built by `conformance/protabyte_conformance/reading.py`. The statement checks are in `conformance/properties/`.\n")
    for key in (TEXTS, CHECKS):
        if key in names:
            print(f"- {key}: `sha256:{names[key][0]}`")
    example = {"format": "ps/reviews/0.1", "reviews": [{"case": key, "digest": f"sha256:{names[key][0]}", "by": "YOUR NAME", "on": "YYYY-MM-DD", "reviewerKind": "human"} for key in list(names)[:1]]}
    print(f"\n## Your record\n\nWrite one entry for each part that you agree with into `reviews.json` beside `spec.json`, or into a file of your own that you pass with `--reviews`:\n\n```json\n{json.dumps(example, indent=2)}\n```")


def report(statement, implementation, options):
    predicate, own = statement["predicate"], local(statement)
    comparison, verdict = own["comparison"], predicate["rollup"]["verdict"]
    show = lambda counts: ", ".join(f"{number} {kind}" for kind, number in counts.items()) or "none"
    say = lambda line: print(documents.one_line(line))
    against = f"{implementation.manifest['id']} against {predicate['specification']['id']} {predicate['specification']['version']}"
    seen = {"no-difference": "no difference was seen", "difference": "something differed", "incomplete": "not everything was seen"}[comparison["result"]]
    if options.command == "test":
        say(f"{comparison['result']}: {against}")
    else:
        reasons = {row.get("reason") for row in predicate["results"] if row["verdict"] == verdict} - {None}
        why = f" ({'; '.join(sorted(reasons))})" if verdict != "pass" and reasons else ""
        say(f"{verdict}: {against}{why}")
        say(f"  comparison: {seen}")
    say(f"  acceptance, the same in every run: {comparison['acceptance']}")
    titles = {"cases": "cases", "texts": "request texts", "fixed": "fixed inputs", "repeated": "repeated requests"}
    for part, title in titles.items():
        say(f"    {title}: {show(comparison['counts'][part])}")
    seed = own["observations"]["exploration"] and own["observations"]["exploration"]["seed"]
    say(f"  exploration{f', seed {seed}' if seed else ''}: {comparison['exploration']}")
    say(f"    inputs drawn at random: {show(comparison['counts']['exploration'])}")
    if options.command == "run":
        uncovered = predicate["limitations"]["uncoveredClauses"]
        if uncovered and not own["problems"]:
            say(f"  not exercised: {', '.join(uncovered)}")
    if not options.quiet:
        for problem in own["problems"]:
            say(f"  problem: {problem}")
        shown = [finding for finding in comparison["findings"] if finding["kind"] != "not-run"]  # the numbers above say already what was not run
        for each in comparison["counterexamples"][:3]:
            say(f"  counterexample, breaks {', '.join(each['breaks'])}: {documents.shown(each['input'])}")
        for finding in shown:
            say(f"  {finding['where']}: {finding['kind']}{': ' + finding['detail'] if finding['detail'] else ''}")
        more = sum(number for counts in comparison["counts"].values() for kind, number in counts.items() if kind not in ("matched", "not-run")) - len(shown)
        if more > 0:
            say(f"  and {more} more")


def write(path, content):
    """All of it or nothing, so that a fault never leaves half a file that looks like a receipt."""
    data = content.encode("utf-8")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(data)


def main():
    parser = Parser(prog="protabyte_conformance", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "test"):
        command = commands.add_parser(name)
        command.add_argument("capability")
        command.add_argument("implementation")
        command.add_argument("--evidence", action="append", default=[])
        command.add_argument("--reviews")
        command.add_argument("--operator", default=receipt.UNNAMED)
        command.add_argument("--receipt")
        command.add_argument("--test-result")
        command.add_argument("--junit")
        command.add_argument("--approved")
        command.add_argument("--isolation")
        command.add_argument("--seed")
        command.add_argument("--count", type=int, default=evaluation.REQUIRED_INPUTS)
        command.add_argument("--only", nargs="+")
        command.add_argument("--quiet", action="store_true", help="counts only, no findings")
    command = commands.add_parser("check")
    command.add_argument("receipt")
    command.add_argument("capability")
    command.add_argument("implementation")
    command.add_argument("--evidence", action="append", default=[])
    command.add_argument("--reviews")
    command.add_argument("--approved")
    command.add_argument("--reproduce", action="store_true")
    for name in ("statements", "export", "review-sheet"):
        commands.add_parser(name).add_argument("capability")
    command = commands.add_parser("material")
    command.add_argument("capability")
    command.add_argument("--evidence", action="append", default=[])
    which = command.add_mutually_exclusive_group()
    which.add_argument("--record", action="store_true")
    command.add_argument("--suite")
    which.add_argument("--list", action="store_true")
    command = commands.add_parser("baseline")
    command.add_argument("directory")
    command.add_argument("--capability")
    options = parser.parse_args()

    if options.command == "baseline":
        write_baseline(options.directory, options.capability)
        return 0
    if options.command == "statements":
        directory = Path(options.capability)
        specification = documents.load(directory / "spec.json")
        for part in ("inputs", "outputs", "errors"):
            print(f"{part}:")
            for item in specification.get(part, []):
                print("  " + json.dumps(item, ensure_ascii=False))
        for title, items in (("requirements", [(r["id"], r["statement"]) for r in specification["requirements"]]),
                             ("case inputs", [(c["id"], json.dumps(c["input"], ensure_ascii=False)) for c in documents.load(directory / "fixtures.json")["cases"]])):
            print(f"{title}:")
            for name, text in items:
                print(f"  {name}  {text}")
        return 0
    if options.command == "material":
        if options.suite and not options.record:
            parser.error("--suite is the version to record, so it needs --record")
        capability = Capability(options.capability, options.evidence)
        if options.record:
            write_record(capability, options.suite)
        print(json.dumps({"approval": capability.approval(), "material": capability.material(), **capability.suite(), "verifier": verifier_files(), "runtime": identity.runtime()}, indent=2) if options.list else capability.approval())
        return 0
    if options.command == "export":
        print(json.dumps(regression.export(Capability(options.capability)), indent=1, ensure_ascii=False))
        return 0
    if options.command == "review-sheet":
        review_sheet(Capability(options.capability))
        return 0

    capability = Capability(options.capability, options.evidence, options.reviews)
    implementation = Implementation(options.implementation)
    if options.command == "check":
        found = receipt.examine(documents.load(options.receipt), capability, implementation, options.approved, options.reproduce)
        say = {True: "yes", False: "no", None: "not tried"}
        print(f"{found['verdict']}")
        for question in ("comparison", "consistent", "current", "authentic", "approved", "reproduced"):
            answer = found[question] if question == "comparison" and found[question] else "not repeated" if question == "comparison" else say.get(found[question], found[question])
            print(f"  {question + ':':12} {answer}")
        for reason in found["reasons"]:
            print(f"  {documents.one_line(reason)}")
        return EXIT[found["verdict"]]

    if options.count < 0:
        parser.error("--count cannot be negative")
    try:
        only = options.only and capability.named(options.only)
    except LookupError as error:
        parser.error(str(error))
    statement = receipt.run(capability, implementation, only, options.seed, options.count, options.isolation, options.approved, operator=options.operator, count_run=count_run)
    # Written before anything is said, so that a verdict on the screen is never left without its receipt.
    if options.receipt:
        write(options.receipt, receipt.text(statement) + "\n")
    if options.junit:
        own = local(statement)
        rows = evaluation.judge(capability, generated.load_properties(capability)[0], own["observations"], own["problems"], False, every=True)["comparison"]["every"]
        write(options.junit, regression.junit(capability.name(), statement, rows))
    if options.test_result:
        standard = receipt.as_test_result(statement)
        if standard is None:
            print("no test-result written: that form has no way to say inconclusive or unverified", file=sys.stderr)
        else:
            write(options.test_result, json.dumps(standard, indent=2) + "\n")
    report(statement, implementation, options)
    if options.command == "test":
        return TEST_EXIT[local(statement)["comparison"]["result"]]
    return EXIT[statement["predicate"]["rollup"]["verdict"]]


def start():
    try:
        return main()
    except Exception as error:  # Python would exit with 1, and that means fail here
        print(documents.one_line(f"cannot verify, no verdict: {type(error).__name__}: {error}"), file=sys.stderr)
        return 65


if __name__ == "__main__":  # python -m protabyte_conformance: begin again without what this start may have picked up
    launcher = importlib.util.spec_from_file_location("verify", Path(__file__).resolve().parents[1] / "verify.py")
    module = importlib.util.module_from_spec(launcher)
    launcher.loader.exec_module(module)
    module.restart()
