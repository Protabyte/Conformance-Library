# Protabyte Conformance

**v0 · Experimental source previews** · Python, C#, Go, TypeScript and Rust · Apache-2.0

What happens one second after a deadline? The [worker example](specification/capabilities/worker-progress/1.0.0/scenarios.feature) expects an unfinished worker to be on track at 5,000 seconds and overdue at 5,001. Follow WRK-C04 and WRK-C05 from that table to the [inputs](specification/capabilities/worker-progress/1.0.0/fixtures.json) and [expected answers](specification/capabilities/worker-progress/1.0.0/oracle.json).

The verifier observes a local program, compares its answers with recorded expectations and checks properties derived from the requirements. It can report differences and produce JUnit XML. This is an experimental profile of the [Protabyte specification](https://github.com/Protabyte/Specification-for-Autonomous-Systems).

## Inspect an example without installing dependencies

Run from the repository root with Python 3.10 or later.

```sh
example=specification/capabilities/worker-progress/1.0.0
python3 conformance/verify.py statements "$example"
python3 conformance/verify.py export "$example" > worker-cases.json
```

The first command shows requirements and inputs. The export includes requests with exact answers for use in another language. Keep expected answers outside the implementation being tested.

## Compare the reference implementation

Use a clean checkout and a Python environment with wheels available for the pinned packages. Tested with CPython 3.14 on macOS arm64. The following downloads the dependencies once and retains the archives for integrity checks.

```sh
python3 -m venv .venv
.venv/bin/python -m pip download --only-binary :all: --require-hashes -r requirements.lock -d .wheels
.venv/bin/python -m pip install --no-index --find-links=.wheels --require-hashes -r requirements.lock
sh check.sh
```

The script compares Gherkin tags and example tables with case data. It runs the [Python reference](implementations/python) on three synthetic capabilities, including sales-line normalization and investment eligibility. It writes local reports under `out/`. The examples illustrate software behavior and carry no business authority.

## Compare other languages

The same verifier and cases judge every [implementation](implementations). Build one, then name it: `sh check.sh go`.

## How to read the result

- **no-difference** means the selected comparisons matched. **difference** means an observed answer disagreed. **incomplete** means some checks could not run.
- This walkthrough uses `test` with isolation disabled. Only run trusted programs. Keep receipts local because they may contain full inputs and outputs.
- The specification, all implementations and the expected answers share authorship, so agreement between languages is not independent evidence. Four independent reviews of the prototype this preview comes from all ended in Fail. Those reviews identified gaps in case coverage and evidence binding. A match cannot certify a system or establish production readiness.
- The [profile](specification/PROFILE.md) and schema are pinned together. The historical schema title retains its draft label to preserve the recorded digests. The [statement checks](conformance/properties) and [verifier](conformance/protabyte_conformance) are separate from the sample evaluator.
