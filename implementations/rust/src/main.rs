//! Reads one protabyte.invoke/v0.1 request on standard input and writes one outcome.
mod capabilities;
mod json;

use capabilities::{read, Answer, Outcome, CAPABILITIES};
use json::Value;
use std::io::{Read, Write};
use std::process::ExitCode;

fn evaluate(data: &[u8]) -> Option<Outcome> {
    let Value::Object(request) = json::parse(data)? else { return None };
    let Value::Object(given) = request.get("input")? else { return None };
    let is = |name: &str, expected: &str| matches!(request.get(name), Some(Value::Text(text)) if text == expected);
    let Some(known) = CAPABILITIES.iter().find(|each| is("capability", each.id) && is("version", each.version)) else {
        return Some(Outcome::Unsupported);
    };
    Some(match read(known.fields, given) {
        Ok(inputs) => (known.decide)(&inputs),
        Err(problem) => problem,
    })
}

fn quoted(text: &str) -> String {
    let mut out = String::from('"');
    for c in text.chars() {
        match c {
            '"' | '\\' => out.extend(['\\', c]),
            c if c < ' ' => out += &format!("\\u{:04x}", c as u32),
            c => out.push(c),
        }
    }
    out + "\""
}

fn written(outcome: &Outcome) -> String {
    match outcome {
        Outcome::Unsupported => r#"{"kind":"unsupported"}"#.into(),
        Outcome::Error { code, field: None } => format!(r#"{{"kind":"error","code":"{code}"}}"#),
        Outcome::Error { code, field: Some(field) } => {
            format!(r#"{{"kind":"error","code":"{code}","field":{}}}"#, quoted(field))
        }
        Outcome::Output(fields) => {
            let members: Vec<String> = fields
                .iter()
                .map(|(name, value)| match value {
                    Answer::Text(text) => format!(r#""{name}":"{text}""#),
                    Answer::Bool(value) => format!(r#""{name}":{value}"#),
                    Answer::Number(number) => format!(r#""{name}":{number}"#),
                    Answer::Null => format!(r#""{name}":null"#),
                })
                .collect();
            format!(r#"{{"kind":"output","output":{{{}}}}}"#, members.join(","))
        }
    }
}

fn main() -> ExitCode {
    let mut data = Vec::new();
    let outcome = std::io::stdin().read_to_end(&mut data).ok().and_then(|_| evaluate(&data));
    let Some(outcome) = outcome else {
        eprintln!("invalid: the request cannot be read, or has no input object");
        return ExitCode::from(2);
    };
    match writeln!(std::io::stdout(), "{}", written(&outcome)) {
        Ok(()) => ExitCode::SUCCESS,
        Err(_) => ExitCode::from(3),
    }
}
