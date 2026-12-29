# Observable checks

One file for each capability version. Each check says what must hold between an input and the outcome that was observed, for one requirement. The verifier applies them to every observation, from cases with an answer, fixed inputs and inputs drawn at random.

- They are written from the requirement **statements**, by hand. They do not read the rules in `spec.json`, and they never produce an expected answer.
- They use whole numbers only, so they cannot share a rounding mistake with an implementation.
- A check returns `True` if it applied and held, `False` if it was broken, and `None` if the input does not exercise that requirement. A requirement that no labelled case exercises is `unverified`, whatever the label says. A check that would accept every other answer to a case as well does not count for that case.
- They are a judge in their own right, so they need a review like the expected answers do. Their author is the author of the specification, the cases and the evaluators. A review of them is recorded in `reviews.json` as `statement-checks`. They are part of the approved digest, and `conformance/required-material.json` records which ones belong to a capability: without them, or with others, the result is `unverified`.

They belong to this verifier and not to the specification format. A capability without such a file can still be checked against its cases, and the receipt then says that no inputs were drawn at random.
