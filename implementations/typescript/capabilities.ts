import type { Members } from "./json.ts";

const largest = 9007199254740991n; // 2^53 - 1

type Output = Record<string, string | boolean | bigint | null>;
export type Outcome =
  | { kind: "output"; output: Output }
  | { kind: "error"; code: string; field?: string }
  | { kind: "unsupported" };

// A field without allowed texts is a whole number from min to max.
type Field = { name: string; min?: bigint; max?: bigint; texts?: string[]; optional?: true; nullable?: true };

// Null and absent stay different: an absent field has no entry.
class Inputs {
  readonly numbers = new Map<string, bigint | null>();
  readonly texts = new Map<string, string>();
  number(name: string): bigint {
    return this.numbers.get(name)!;
  }
}

type Capability = { version: string; fields: Field[]; decide: (input: Inputs) => Outcome };

const refuse = (code: string): Outcome => ({ kind: "error", code });
const answer = (output: Output): Outcome => ({ kind: "output", output });

export const capabilities = new Map<string, Capability>([
  ["synthetic.worker-progress", {
    version: "1.0.0",
    fields: [
      { name: "now_s", min: 0n, max: 100000000000n },
      { name: "started_at_s", min: 0n, max: 100000000000n },
      { name: "deadline_s", min: 0n, max: 100000000000n },
      { name: "last_progress_at_s", min: 0n, max: 100000000000n, optional: true, nullable: true },
      { name: "completed_units", min: 0n, max: 1000000000n },
      { name: "total_units", min: 1n, max: 1000000000n },
      { name: "stall_after_s", min: 1n, max: 2592000n },
      { name: "reported_state", texts: ["running", "paused"] },
    ],
    decide: workerProgress,
  }],
  ["synthetic.sales-line-normalization", {
    version: "1.0.0",
    fields: [
      { name: "units", min: 0n, max: largest, optional: true, nullable: true },
      { name: "unit_price_cents", min: 0n, max: largest },
      { name: "discount_cents", min: 0n, max: largest, optional: true },
    ],
    decide: salesLine,
  }],
  ["synthetic.investment-eligibility", {
    version: "1.0.0",
    fields: [
      { name: "cost_cents", min: 1n, max: 100000000000n },
      { name: "monthly_return_cents", min: -100000000000n, max: 100000000000n },
      { name: "budget_cents", min: 0n, max: 100000000000n },
      { name: "max_payback_months", min: 1n, max: 600n },
    ],
    decide: investment,
  }],
]);

function byCodePoint(a: string, b: string): number {
  const left = [...a], right = [...b];
  for (let i = 0; i < left.length && i < right.length; i++) {
    const difference = left[i]!.codePointAt(0)! - right[i]!.codePointAt(0)!;
    if (difference !== 0) return difference;
  }
  return left.length - right.length;
}

/** Checks a request's input in the order of the profile. Returns the first problem as an outcome. */
export function read(fields: Field[], given: Members): Inputs | Outcome {
  const problem = (code: string, field: string): Outcome => ({ kind: "error", code, field });
  const input = new Inputs();
  const unknown = [...given.keys()].filter((name) => !fields.some((field) => field.name === name)).sort(byCodePoint);
  if (unknown.length > 0) return problem("unknown_field", unknown[0]!);
  for (const field of fields) {
    const value = given.get(field.name);
    if (value === undefined) {
      if (!field.optional) return problem("missing_field", field.name);
    } else if (value === null) {
      if (!field.nullable) return problem("null_not_allowed", field.name);
      input.numbers.set(field.name, null);
    } else if (field.texts) {
      if (typeof value !== "string") return problem("wrong_type", field.name);
      if (!field.texts.includes(value)) return problem("value_not_allowed", field.name);
      input.texts.set(field.name, value);
    } else {
      if (typeof value !== "bigint") return problem("wrong_type", field.name);
      if (value < field.min! || value > field.max!) return problem("out_of_range", field.name);
      input.numbers.set(field.name, value);
    }
  }
  return input;
}

export const isInputs = (value: Inputs | Outcome): value is Inputs => value instanceof Inputs;

function workerProgress(input: Inputs): Outcome {
  const now = input.number("now_s"), started = input.number("started_at_s"), deadline = input.number("deadline_s");
  const completed = input.number("completed_units"), total = input.number("total_units");
  const progress = input.numbers.get("last_progress_at_s");

  if (completed > total) return refuse("completed_exceeds_total"); // WRK-002
  if (now < started || deadline < started || (progress != null && (progress < started || progress > now))) {
    return refuse("observation_out_of_order"); // WRK-003
  }
  const status = completed === total ? "completed" // WRK-006
    : now > deadline ? "overdue"
    : input.texts.get("reported_state") === "paused" ? "paused"
    : progress === undefined ? "unknown"
    : now - (progress ?? started) > input.number("stall_after_s") ? "stalled"
    : "on_track";
  return answer({
    status,
    percent_complete: (completed * 100n) / total, // WRK-004
    seconds_to_deadline: deadline - now, // WRK-005
  });
}

function salesLine(input: Inputs): Outcome {
  const units = input.numbers.get("units");
  if (units == null) { // LINE-002, LINE-003
    return answer({ units_status: units === null ? "withheld" : "not_supplied", gross_cents: null, net_cents: null });
  }
  const gross = units * input.number("unit_price_cents");
  const discount = input.numbers.get("discount_cents") ?? 0n;
  if (gross > largest) return refuse("numeric_overflow"); // LINE-006
  if (discount > gross) return refuse("discount_exceeds_gross"); // LINE-004
  return answer({ units_status: units === 0n ? "zero" : "counted", gross_cents: gross, net_cents: gross - discount });
}

function investment(input: Inputs): Outcome {
  const cost = input.number("cost_cents"), monthly = input.number("monthly_return_cents");
  const payback = monthly > 0n ? (cost + monthly - 1n) / monthly : null; // INV-002
  const reason = cost > input.number("budget_cents") ? "over_budget" // INV-004
    : payback === null ? "no_positive_return"
    : payback > input.number("max_payback_months") ? "payback_too_long"
    : "eligible";
  return answer({ eligible: reason === "eligible", payback_months: payback, reason });
}
