# Protabyte specification profile v0.1

This page defines what a specification means. An implementation does not need CEL, or even the specification file: it only has to behave as described here.

## Invocation

An implementation is a command. It reads one JSON request on standard input, writes one JSON outcome on standard output, and exits with code 0. It must not depend on earlier requests. Space around the JSON, such as a final line break, has no meaning. `protocol` names this version of the exchange, and in v0.1 an implementation may ignore it.

Request:

```json
{ "protocol": "protabyte.invoke/v0.1", "capability": "synthetic.sales-line-normalization", "version": "1.0.0", "input": { "units": 3, "unit_price_cents": 500 } }
```

Outcomes:

```json
{ "kind": "output", "output": { "units_status": "counted", "gross_cents": 1500, "net_cents": 1500 } }
{ "kind": "error", "code": "missing_field", "field": "unit_price_cents" }
{ "kind": "error", "code": "discount_exceeds_gross" }
{ "kind": "unsupported" }
```

- An output contains every declared output field and nothing else. A field with no value is `null`, never left out.
- `field` appears on input errors only.
- `unsupported` means the implementation does not offer that capability version. It counts as missing evidence, not as a failure.
- Exiting with any other code means no outcome was produced. That is also missing evidence.
- A request that cannot be read under the [reading rules](#reading-json), or has no `input` object, has no outcome. The implementation must exit with a non-zero code.

## Reading JSON

These rules apply to requests and to `spec.json`, so that every language sees the same document. The first three also apply to `spec.yaml`.

- The text is UTF-8 without a byte order mark. Invalid bytes are refused, never replaced.
- A repeated name in one object is refused, even if both values are equal or one is written with escapes.
- Lists and objects may be nested up to 64 deep, counting the outermost one.
- An escape for half of a surrogate pair, such as `"\ud800"`, is refused.
- An integer may have any number of digits. In a request it is then judged against the declared range, so it gives `out_of_range` and not a crash.

**Canonical form** is RFC 8785, limited to what documents may contain: ASCII names, sorted by code point; integers within ±9007199254740991; no space between tokens; text kept exactly, without Unicode normalization. `canonical-cases.json` holds hand-written examples, including what must be refused.

## Types

| Type | Allowed values | Must declare |
|---|---|---|
| `bool` | `true`, `false` | |
| `int` | Whole numbers written without a fraction or exponent | `min` and `max`, each within ±9007199254740991 (2^53 − 1) |
| `string` | One of a fixed list, compared exactly, case-sensitive, with no Unicode normalization | `enum` |

Field names are compared exactly, including case. `Units` is not `units`.

Values are never converted. `"5"`, `5.0`, `5.5` and `true` are not integers, and `1` is not a boolean. `1200.0` is refused too, because some JSON libraries cannot tell it from `1200` and others can. `-0` is the integer 0.

Money is in integer cents. There are no decimals, floating-point numbers, dates, lists or nested objects in this version.

## Absent and null

These are different facts and are never merged.

- **Absent**: the field is not in the input. Allowed only if the field is `optional`.
- **Null**: the field is present with the value `null`. Allowed only if the field is `nullable`.
- **Zero** is an ordinary value. It is neither of the above.

## Order of evaluation

The first problem found is the one reported.

1. **Undeclared fields.** If the input has fields the specification does not declare, report `unknown_field` for the first one in Unicode code point order, so `Z` comes before `a`.
2. **Declared inputs, in declared order.** For each field, check in this order: absent (`missing_field`), null (`null_not_allowed`), type (`wrong_type`), then range (`out_of_range`) or allowed values (`value_not_allowed`). A whole number of any size has the right type, so one that is too large is `out_of_range`.
3. **Error rules, in the order the requirements are listed.** The first one that applies gives the outcome.
4. **Outputs.**
5. **Assertions.** These must hold for every output. If one does not, the specification contradicts itself and no outcome is produced.

The built-in error codes, besides the ones a specification declares:

| Code | When | Has `field` |
|---|---|---|
| `unknown_field` | Step 1 | Yes |
| `missing_field`, `null_not_allowed`, `wrong_type`, `out_of_range`, `value_not_allowed` | Step 2 | Yes |
| `numeric_overflow`, `division_by_zero` | Steps 3 and 4 | No |

## Arithmetic

- Integer arithmetic is signed 64-bit. If a step leaves that range, the outcome is `numeric_overflow`.
- If an output would fall outside its declared `min` and `max`, the outcome is also `numeric_overflow`. An implementation that uses larger integers internally therefore gives the same answer, as long as no intermediate step overflows while the final result fits.
- Division truncates toward zero, and a remainder has the sign of the dividend. Dividing by zero gives `division_by_zero`.
- Nothing wraps, rounds or clamps.

## Expressions

Rules are written in a small subset of [CEL](https://github.com/cel-expr/cel-spec). Only these are allowed:

- `input.<field>`, and in assertions also `output.<field>`, for declared fields
- `has(input.<field>)`, true when the field is present, even if it is null
- whole-number literals up to 9007199254740991, quoted text without backslashes or quotes inside, `true`, `false`, `null`
- `+ - * / %`, `== != < <= > >=`, `&& || !`, `? :` and parentheses

Everything else is refused when the specification loads: other functions, macros, lists, maps, indexing, decimals, unsigned numbers and `in`.

Rules worth remembering:

- Values of different types are unequal: `null == 0` is false, and so is `true == 1`.
- Ordering different types, or reading an absent field, is an error.
- `a || b` is true if either side is true, even if the other side is an error. `a && b` is false if either side is false. This is why `has(input.x) && input.x > 0` is safe.
- `c ? a : b` evaluates only the chosen side.

`profile-cases.json` holds hand-derived examples of these rules. Both reference engines are tested against it.

## Specification files

- `spec.yaml` is for authors, and `spec.json` is the same document for exchange. They must have the same digest.
- YAML values that mean different things to different readers are refused, and must be quoted: `1.0`, `yes`, `off`, `~`, `010`. Anchors, aliases, tags and duplicate keys are refused.
- The digest is the SHA-256 of the [canonical form](#reading-json). It covers the whole document, including the wording of each requirement.
- A capability is identified by `id` and `version`, and a requirement by its ID, such as `LINE-003`. An ID is never reused for a different meaning. Any change in behavior needs a new version.

## Requirement rules

| Rule | Meaning |
|---|---|
| `profile: input-validation` | Steps 1 and 2 above. Every specification has exactly one. |
| `profile: checked-arithmetic` | The arithmetic section above, for capabilities where overflow is reachable. |
| `error: CODE`, `when: EXPR` | Reject with `CODE` if the expression is true. |
| `output: FIELD`, `value: EXPR` | Defines one output. Every output has exactly one. |
| `assert: EXPR` | Must be true of every input and its output. |

The `statement` is what a person reviews. The expression has to mean the same thing, and only an oracle derived from the statement can show whether it does.
