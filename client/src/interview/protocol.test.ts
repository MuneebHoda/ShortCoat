import { describe, expect, it } from "vitest";

import examples from "../../tests/fixtures/interview_protocol.json";
import {
  parseCaption,
  parseControlAck,
  parseControlRequest,
  parseError,
  parseStartFailure,
  parseStartRequest,
  parseStartResponse,
  parseStatus,
  parseTypedInput,
  parseWireJSON,
} from "./protocol";

const parsers: Record<string, (value: unknown) => unknown> = {
  status: parseStatus,
  startRequest: parseStartRequest,
  start: parseStartResponse,
  control: parseControlRequest,
  ack: parseControlAck,
  typed: parseTypedInput,
  error: parseError,
  failure: parseStartFailure,
  caption: parseCaption,
};

describe("shared Python / TypeScript wire examples", () => {
  for (const item of examples.cases) {
    it(item.name, () => {
      const parse = () => parsers[item.kind](item.value);
      if (item.valid) expect(parse()).toEqual(item.value);
      else expect(parse).toThrow("Interview message is invalid.");
    });
  }
});

it.each([
  '{"schemaVersion":1,"schemaVersion":1}',
  '{"schemaVersion":1,"nested":{"value":1,"value":2}}',
  '{"schemaVersion":NaN}',
  '{"schemaVersion":Infinity}',
  '{"synthetic-private-content":',
])("rejects malformed JSON without reflecting it", (raw) => {
  expect(() => parseWireJSON(raw)).toThrow("Interview message is invalid.");
});

it("handles escaped strings and independent nested keys", () => {
  const value = {
    first: { value: 'quoted \\"name\\" {value} : tail' },
    second: { value: 2 },
  };
  expect(parseWireJSON(JSON.stringify(value))).toEqual(value);
});

it("bounds UTF-8 bytes before parsing", () => {
  expect(() => parseWireJSON('"é"', 3)).toThrow(
    "Interview message is invalid.",
  );
});
