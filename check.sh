#!/bin/sh
set -eu
cd "$(dirname "$0")"
python=${PYTHON:-.venv/bin/python}
mkdir -p out
"$python" -B conformance/check_scenarios.py specification/capabilities/*/1.0.0
for dir in specification/capabilities/*/1.0.0; do
  name=$(basename "$(dirname "$dir")")
  "$python" -B conformance/verify.py test "$dir" implementations/python/implementation.json --operator local-preview --isolation none --seed preview-v0 --count 150 --junit "out/$name.xml"
done
