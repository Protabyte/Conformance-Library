"""Command line. The same commands exist in the C# implementation.

  validate SPEC    exit 0 if valid, 2 if not
  digest SPEC      print the canonical SHA-256
  export SPEC      print the JSON interchange form
  evaluate SPEC    SPEC must be JSON. Read one request on standard input, write one outcome
  canonicalize     read JSON on standard input, print its canonical form
  profile CASES    evaluate the engine semantics cases, one result per line
  identify         print runtime and dependency identities
"""

import importlib.metadata
import json
import platform
import sys
from hashlib import sha256
from pathlib import Path

from . import tree
from .evaluator import SpecificationDefect, evaluate
from .expressions import Expression, ProfileError
from .model import Specification, SpecificationError


def main(arguments):
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    match arguments:
        case ["validate", path]:
            Specification(path)
        case ["digest", path]:
            print(Specification(path).digest)
        case ["export", path]:
            print(json.dumps(Specification(path).document, ensure_ascii=False, indent=2))
        case ["evaluate", path]:
            if not path.endswith(".json"):
                raise tree.DataError("only the exported JSON is evaluated: use export first")
            specification = Specification(path)
            request = tree.parse_json(tree.decode(sys.stdin.buffer.read()))
            if not isinstance(request, dict) or not isinstance(request.get("input"), dict):
                raise tree.DataError("the request needs an input object")
            if (request.get("capability"), request.get("version")) != (specification.id, specification.version):
                print(tree.canonical({"kind": "unsupported"}))
                return 0
            print(tree.canonical(evaluate(specification, request["input"])))
        case ["canonicalize"]:
            print(tree.canonical(tree.parse_json(tree.decode(sys.stdin.buffer.read()))))
        case ["profile", path]:
            for case in json.loads(Path(path).read_text(encoding="utf-8"))["cases"]:
                try:
                    kind, value = Expression(case["expression"]).evaluate({"input": case["input"]})
                except ProfileError:
                    kind, value = "error", "fault"
                print(json.dumps({"id": case["id"], "result": {kind: value}}))
        case ["identify"]:
            print(json.dumps({"runtime": f"Python {platform.python_version()}", "dependencies": [_identity(n) for n in ("cel-expr-python", "jsonschema", "PyYAML")]}))
        case _:
            print(__doc__, file=sys.stderr)
            return 64
    return 0


def _identity(name):
    distribution = importlib.metadata.distribution(name)
    # RECORD lists the hash of every installed file. Bytecode lines vary by machine.
    record = "\n".join(sorted(line for line in distribution.read_text("RECORD").splitlines() if ".pyc" not in line and "/bin/" not in line))
    return {"name": name, "version": distribution.version, "sha256": sha256(record.encode()).hexdigest()}


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (SpecificationError, tree.DataError) as error:
        print(f"invalid: {error}", file=sys.stderr)
        sys.exit(2)
    except SpecificationDefect as error:
        print(f"specification defect: {error}", file=sys.stderr)
        sys.exit(3)
