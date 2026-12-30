use crate::json::{Members, Value};
use std::collections::BTreeMap;

const LARGEST: i64 = 9_007_199_254_740_991; // 2^53 - 1

pub enum Answer {
    Text(&'static str),
    Bool(bool),
    Number(i64),
    Null,
}

pub enum Outcome {
    Output(Vec<(&'static str, Answer)>),
    Error { code: &'static str, field: Option<String> },
    Unsupported,
}

enum Allowed {
    Whole(i64, i64),
    Texts(&'static [&'static str]),
}
use Allowed::{Texts, Whole};

pub struct Field {
    name: &'static str,
    allowed: Allowed,
    optional: bool,
    nullable: bool,
}

const fn required(name: &'static str, allowed: Allowed) -> Field {
    Field { name, allowed, optional: false, nullable: false }
}

/// Null and absent stay different: a null field has an entry without a number, an absent one has no entry.
#[derive(Default)]
pub struct Inputs {
    numbers: BTreeMap<&'static str, Option<i64>>,
    texts: BTreeMap<&'static str, String>,
}

impl Inputs {
    /// Only for fields that can be neither absent nor null.
    fn number(&self, name: &str) -> i64 {
        self.numbers[name].expect("a required number")
    }
}

pub struct Capability {
    pub id: &'static str,
    pub version: &'static str,
    pub fields: &'static [Field],
    pub decide: fn(&Inputs) -> Outcome,
}

pub static CAPABILITIES: [Capability; 3] = [
    Capability {
        id: "synthetic.worker-progress",
        version: "1.0.0",
        fields: &[
            required("now_s", Whole(0, 100_000_000_000)),
            required("started_at_s", Whole(0, 100_000_000_000)),
            required("deadline_s", Whole(0, 100_000_000_000)),
            Field { name: "last_progress_at_s", allowed: Whole(0, 100_000_000_000), optional: true, nullable: true },
            required("completed_units", Whole(0, 1_000_000_000)),
            required("total_units", Whole(1, 1_000_000_000)),
            required("stall_after_s", Whole(1, 2_592_000)),
            required("reported_state", Texts(&["running", "paused"])),
        ],
        decide: worker_progress,
    },
    Capability {
        id: "synthetic.sales-line-normalization",
        version: "1.0.0",
        fields: &[
            Field { name: "units", allowed: Whole(0, LARGEST), optional: true, nullable: true },
            required("unit_price_cents", Whole(0, LARGEST)),
            Field { name: "discount_cents", allowed: Whole(0, LARGEST), optional: true, nullable: false },
        ],
        decide: sales_line,
    },
    Capability {
        id: "synthetic.investment-eligibility",
        version: "1.0.0",
        fields: &[
            required("cost_cents", Whole(1, 100_000_000_000)),
            required("monthly_return_cents", Whole(-100_000_000_000, 100_000_000_000)),
            required("budget_cents", Whole(0, 100_000_000_000)),
            required("max_payback_months", Whole(1, 600)),
        ],
        decide: investment,
    },
];

/// Checks a request's input in the order of the profile. The error is the first problem.
pub fn read(fields: &'static [Field], given: &Members) -> Result<Inputs, Outcome> {
    let problem = |code, field: &str| Err(Outcome::Error { code, field: Some(field.to_string()) });
    // Members are sorted by the bytes of UTF-8, which is the order of code points.
    if let Some(name) = given.keys().find(|name| fields.iter().all(|field| field.name != name.as_str())) {
        return problem("unknown_field", name);
    }
    let mut inputs = Inputs::default();
    for field in fields {
        match (given.get(field.name), &field.allowed) {
            (None, _) if field.optional => {}
            (None, _) => return problem("missing_field", field.name),
            (Some(Value::Null), _) if field.nullable => {
                inputs.numbers.insert(field.name, None);
            }
            (Some(Value::Null), _) => return problem("null_not_allowed", field.name),
            (Some(Value::Text(text)), Texts(texts)) => {
                if !texts.contains(&text.as_str()) {
                    return problem("value_not_allowed", field.name);
                }
                inputs.texts.insert(field.name, text.clone());
            }
            (Some(Value::Whole(number)), Whole(min, max)) if (min..=max).contains(&number) => {
                inputs.numbers.insert(field.name, Some(*number));
            }
            (Some(Value::Whole(_) | Value::HugeWhole), Whole(..)) => return problem("out_of_range", field.name),
            _ => return problem("wrong_type", field.name),
        }
    }
    Ok(inputs)
}

fn refuse(code: &'static str) -> Outcome {
    Outcome::Error { code, field: None }
}

fn worker_progress(input: &Inputs) -> Outcome {
    let (now, started, deadline) = (input.number("now_s"), input.number("started_at_s"), input.number("deadline_s"));
    let (completed, total) = (input.number("completed_units"), input.number("total_units"));
    let progress = input.numbers.get("last_progress_at_s").copied();

    if completed > total {
        return refuse("completed_exceeds_total"); // WRK-002
    }
    if now < started || deadline < started || progress.flatten().is_some_and(|at| at < started || at > now) {
        return refuse("observation_out_of_order"); // WRK-003
    }
    // WRK-006
    let status = if completed == total {
        "completed"
    } else if now > deadline {
        "overdue"
    } else if input.texts["reported_state"] == "paused" {
        "paused"
    } else {
        match progress {
            None => "unknown",
            Some(at) if now - at.unwrap_or(started) > input.number("stall_after_s") => "stalled",
            Some(_) => "on_track",
        }
    };
    Outcome::Output(vec![
        ("status", Answer::Text(status)),
        ("percent_complete", Answer::Number(completed * 100 / total)), // WRK-004
        ("seconds_to_deadline", Answer::Number(deadline - now)),       // WRK-005
    ])
}

fn sales_line(input: &Inputs) -> Outcome {
    let output = |status, gross, net| {
        Outcome::Output(vec![("units_status", Answer::Text(status)), ("gross_cents", gross), ("net_cents", net)])
    };
    // LINE-002, LINE-003
    let units = match input.numbers.get("units") {
        None => return output("not_supplied", Answer::Null, Answer::Null),
        Some(None) => return output("withheld", Answer::Null, Answer::Null),
        Some(Some(units)) => *units,
    };
    let Some(gross) = units.checked_mul(input.number("unit_price_cents")).filter(|gross| *gross <= LARGEST) else {
        return refuse("numeric_overflow"); // LINE-006
    };
    let discount = input.numbers.get("discount_cents").copied().flatten().unwrap_or(0);
    if discount > gross {
        return refuse("discount_exceeds_gross"); // LINE-004
    }
    output(if units == 0 { "zero" } else { "counted" }, Answer::Number(gross), Answer::Number(gross - discount))
}

fn investment(input: &Inputs) -> Outcome {
    let (cost, monthly) = (input.number("cost_cents"), input.number("monthly_return_cents"));
    let payback = (monthly > 0).then(|| (cost + monthly - 1) / monthly); // INV-002
    // INV-004
    let reason = if cost > input.number("budget_cents") {
        "over_budget"
    } else {
        match payback {
            None => "no_positive_return",
            Some(months) if months > input.number("max_payback_months") => "payback_too_long",
            Some(_) => "eligible",
        }
    };
    Outcome::Output(vec![
        ("eligible", Answer::Bool(reason == "eligible")),
        ("payback_months", payback.map_or(Answer::Null, Answer::Number)),
        ("reason", Answer::Text(reason)),
    ])
}
