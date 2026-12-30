#!/bin/sh
set -eu
cd "$(dirname "$0")"
python=${PYTHON:-.venv/bin/python}
[ $# -gt 0 ] || set -- python
mkdir -p out
result=0
"$python" -B conformance/check_scenarios.py specification/capabilities/*/1.0.0
for dir in specification/capabilities/*/1.0.0; do
  name=$(basename "$(dirname "$dir")")
  for language in "$@"; do
    "$python" -B conformance/verify.py test "$dir" "implementations/$language/implementation.json" --operator local-preview --isolation none --seed preview-v0 --count 150 --junit "out/$language-$name.xml" || { code=$?; [ "$result" -ne 0 ] || result=$code; }
  done
done
exit "$result"
