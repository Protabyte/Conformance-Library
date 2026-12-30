//! A strict reader: equal names, broken text and deep nesting are refused, as the profile asks.
use std::collections::BTreeMap;

pub type Members = BTreeMap<String, Value>;

pub enum Value {
    Null,
    Bool,
    Text(String),
    Whole(i64),
    /// A whole number outside 64 bits. It is outside every declared range too.
    HugeWhole,
    /// Written with a fraction or an exponent.
    NotWhole,
    List,
    Object(Members),
}

const MAX_DEPTH: usize = 64;

pub fn parse(data: &[u8]) -> Option<Value> {
    let mut reader = Reader { text: std::str::from_utf8(data).ok()?, depth: 0 };
    let value = reader.value()?;
    reader.text.is_empty().then_some(value)
}

struct Reader<'a> {
    text: &'a str,
    depth: usize,
}

impl Reader<'_> {
    fn take(&mut self, token: &str) -> bool {
        match self.text.strip_prefix(token) {
            Some(rest) => {
                self.text = rest;
                true
            }
            None => false,
        }
    }

    fn need(&mut self, token: &str) -> Option<()> {
        self.take(token).then_some(())
    }

    fn space(&mut self) {
        self.text = self.text.trim_start_matches([' ', '\t', '\n', '\r']);
    }

    fn value(&mut self) -> Option<Value> {
        self.space();
        let value = if self.take("null") {
            Value::Null
        } else if self.take("true") || self.take("false") {
            Value::Bool
        } else if self.take("\"") {
            Value::Text(self.string()?)
        } else if self.take("[") {
            self.nested(Self::list)?
        } else if self.take("{") {
            self.nested(Self::object)?
        } else {
            self.number()?
        };
        self.space();
        Some(value)
    }

    fn nested(&mut self, read: fn(&mut Self) -> Option<Value>) -> Option<Value> {
        self.depth += 1;
        if self.depth > MAX_DEPTH {
            return None;
        }
        self.space();
        let value = read(self)?;
        self.depth -= 1;
        Some(value)
    }

    fn list(&mut self) -> Option<Value> {
        if self.take("]") {
            return Some(Value::List);
        }
        loop {
            self.value()?;
            if self.take("]") {
                return Some(Value::List);
            }
            self.need(",")?;
        }
    }

    fn object(&mut self) -> Option<Value> {
        let mut members = Members::new();
        if self.take("}") {
            return Some(Value::Object(members));
        }
        loop {
            self.space();
            self.need("\"")?;
            let name = self.string()?;
            self.space();
            self.need(":")?;
            let value = self.value()?;
            if members.insert(name, value).is_some() {
                return None;
            }
            if self.take("}") {
                return Some(Value::Object(members));
            }
            self.need(",")?;
        }
    }

    fn string(&mut self) -> Option<String> {
        let mut out = String::new();
        loop {
            let c = self.text.chars().next()?;
            self.text = &self.text[c.len_utf8()..];
            match c {
                '"' => return Some(out),
                '\\' => out.push(self.escape()?),
                c if c < ' ' => return None,
                c => out.push(c),
            }
        }
    }

    fn escape(&mut self) -> Option<char> {
        let c = self.text.chars().next()?;
        self.text = &self.text[c.len_utf8()..];
        Some(match c {
            '"' | '\\' | '/' => c,
            'b' => '\u{8}',
            'f' => '\u{c}',
            'n' => '\n',
            'r' => '\r',
            't' => '\t',
            'u' => {
                let first = self.hex()?;
                if (0xd800..0xdc00).contains(&first) {
                    self.need("\\u")?;
                    char::decode_utf16([first, self.hex()?]).next()?.ok()?
                } else {
                    char::from_u32(first.into())?
                }
            }
            _ => return None,
        })
    }

    fn hex(&mut self) -> Option<u16> {
        let digits = self.text.get(..4)?;
        if !digits.bytes().all(|b| b.is_ascii_hexdigit()) {
            return None;
        }
        self.text = &self.text[4..];
        u16::from_str_radix(digits, 16).ok()
    }

    fn digits(&mut self) -> Option<&str> {
        let end = self.text.find(|c: char| !c.is_ascii_digit()).unwrap_or(self.text.len());
        let (digits, rest) = self.text.split_at(end);
        self.text = rest;
        (!digits.is_empty()).then_some(digits)
    }

    fn number(&mut self) -> Option<Value> {
        let sign = if self.take("-") { "-" } else { "" };
        let digits = self.digits()?;
        if digits.len() > 1 && digits.starts_with('0') {
            return None;
        }
        let whole = format!("{sign}{digits}").parse().map_or(Value::HugeWhole, Value::Whole);
        let mut plain = true;
        if self.take(".") {
            self.digits()?;
            plain = false;
        }
        if self.take("e") || self.take("E") {
            let _ = self.take("+") || self.take("-");
            self.digits()?;
            plain = false;
        }
        Some(if plain { whole } else { Value::NotWhole })
    }
}
