// JSON.parse keeps the last of two equal names and rounds large numbers. The profile allows neither.
export type Value = null | boolean | string | bigint | typeof notWhole | Value[] | Members;
export type Members = Map<string, Value>;
export const notWhole: unique symbol = Symbol("a number with a fraction or exponent");

const maxDepth = 64;
const escapes: Record<string, string> = { '"': '"', "\\": "\\", "/": "/", b: "\b", f: "\f", n: "\n", r: "\r", t: "\t" };

export class JsonError extends Error {}

export function parseJson(data: Uint8Array): Value {
  let text: string;
  try {
    text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(data);
  } catch {
    throw new JsonError("not UTF-8");
  }
  let at = 0;
  let depth = 0;

  const fail = (): never => {
    throw new JsonError(`the request cannot be read at ${at}`);
  };
  const take = (token: string): boolean => {
    if (!text.startsWith(token, at)) return false;
    at += token.length;
    return true;
  };
  const match = (pattern: RegExp): string | undefined => {
    pattern.lastIndex = at;
    const found = pattern.exec(text)?.[0];
    at += found?.length ?? 0;
    return found;
  };
  const space = () => match(/[ \t\n\r]*/y);

  function string(): string {
    let out = "";
    for (;;) {
      out += match(/[^"\\\u0000-\u001f]*/y) ?? "";
      if (take('"')) break;
      if (!take("\\")) fail();
      if (take("u")) {
        out += String.fromCharCode(parseInt(match(/[0-9a-fA-F]{4}/y) ?? fail(), 16));
      } else {
        out += escapes[text[at++] ?? ""] ?? fail();
      }
    }
    return out.isWellFormed() ? out : fail();
  }

  function number(): Value {
    const found = match(/-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?/y) ?? fail();
    return /[.eE]/.test(found) ? notWhole : BigInt(found);
  }

  function list(): Value[] {
    const items: Value[] = [];
    space();
    if (take("]")) return items;
    do items.push(value());
    while (take(","));
    return take("]") ? items : fail();
  }

  function object(): Members {
    const members: Members = new Map();
    space();
    if (take("}")) return members;
    do {
      space();
      if (!take('"')) fail();
      const name = string();
      space();
      if (members.has(name) || !take(":")) fail();
      members.set(name, value());
    } while (take(","));
    return take("}") ? members : fail();
  }

  function nested<T>(read: () => T): T {
    if (++depth > maxDepth) fail();
    const result = read();
    depth--;
    return result;
  }

  function value(): Value {
    space();
    const result = take("null") ? null
      : take("true") ? true
      : take("false") ? false
      : take('"') ? string()
      : take("[") ? nested(list)
      : take("{") ? nested(object)
      : number();
    space();
    return result;
  }

  const result = value();
  return at === text.length ? result : fail();
}
