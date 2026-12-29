"""Checks that the Gherkin files still describe the real requirements and cases.

Steps are never interpreted. Only tags and example tables are read, and every
table cell is compared with fixtures.json and oracle.json. In a table, `absent`
means the field is not there, a blank cell means the column does not apply, and
quoted text means the value is text that would otherwise look like something else.

Usage: check_scenarios.py CAPABILITY_DIRECTORY ...
"""

import json
import re
import sys
from pathlib import Path

from gherkin.parser import Parser


def cell(document, field):
    if document is None:
        return ""
    if field not in document:
        return "absent"
    value = document[field]
    looks_typed = isinstance(value, str) and re.fullmatch(r"-?[0-9.]+|true|false|null|absent|", value)
    return value if isinstance(value, str) and not looks_typed else json.dumps(value)


def problems(directory):
    directory = Path(directory)
    load = lambda name: json.loads((directory / name).read_text(encoding="utf-8"))
    specification, fixtures, oracle = load("spec.json"), load("fixtures.json"), load("oracle.json")
    cases = {case["id"]: case for case in fixtures["cases"]}
    requirements = {r["id"] for r in specification["requirements"]}
    feature = Parser().parse((directory / "scenarios.feature").read_text(encoding="utf-8"))["feature"]

    found, described = [], set()
    if {t["name"] for t in feature["tags"]} != {f"@capability:{specification['id']}", f"@version:{specification['version']}"}:
        found.append("the feature is tagged for a different capability or version")
    for child in feature["children"]:
        scenario = child.get("scenario")
        if not scenario:
            found.append("only scenarios are supported")
            continue
        name, tags = scenario["name"], {t["name"][1:] for t in scenario["tags"]}
        described |= tags
        if not tags or tags - requirements:
            found.append(f"{name}: tags must be requirements of this specification")
        if not scenario["examples"]:
            found.append(f"{name}: needs an example table with a case column")
        for table in scenario["examples"]:
            columns = [c["value"] for c in table["tableHeader"]["cells"]]
            for row in table["tableBody"]:
                values = dict(zip(columns, (c["value"] for c in row["cells"])))
                case = cases.get(values.pop("case", None))
                if case is None:
                    found.append(f"{name}: a row does not name a case in the fixtures")
                    continue
                if not tags & set(case["requirements"]):
                    found.append(f"{name}: {case['id']} covers none of the tagged requirements")
                outcome = oracle["expected"][case["id"]]["outcome"]
                sources = {"input": case["input"], "output": outcome.get("output"), "error": outcome if outcome["kind"] == "error" else None}
                for column, shown in values.items():
                    source, _, field = column.partition(".")
                    if source not in sources or not field:
                        found.append(f"{name}: unknown column {column}")
                    elif (real := cell(sources[source], field)) != shown:
                        found.append(f"{name}: {case['id']} {column} is {real}, but the table says {shown}")
    for requirement in sorted(requirements - described):
        found.append(f"{requirement} has no scenario")
    return found


if __name__ == "__main__":
    failed = False
    for argument in sys.argv[1:]:
        for problem in problems(argument):
            failed = True
            print(f"{argument}: {problem}")
    sys.exit(1 if failed else 0)
