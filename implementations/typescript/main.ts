// Reads one protabyte.invoke/v0.1 request on standard input and writes one outcome.
import { readFileSync } from "node:fs";
import { capabilities, isInputs, read, type Outcome } from "./capabilities.ts";
import { JsonError, parseJson } from "./json.ts";

function evaluate(data: Uint8Array): Outcome {
  const request = parseJson(data);
  const given = request instanceof Map ? request.get("input") : undefined;
  if (!(request instanceof Map) || !(given instanceof Map)) throw new JsonError("the request needs an input object");
  const id = request.get("capability");
  const known = typeof id === "string" ? capabilities.get(id) : undefined;
  if (!known || request.get("version") !== known.version) return { kind: "unsupported" };
  const input = read(known.fields, given);
  return isInputs(input) ? known.decide(input) : input;
}

try {
  // Every number in an outcome is within 2^53 - 1, so Number is exact here.
  const text = JSON.stringify(evaluate(readFileSync(0)), (_, value) => (typeof value === "bigint" ? Number(value) : value));
  process.stdout.write(text + "\n");
} catch (error) {
  if (!(error instanceof JsonError)) throw error;
  process.stderr.write(`invalid: ${error.message}\n`);
  process.exitCode = 2;
}
