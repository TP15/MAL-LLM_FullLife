import { describe, expect, it } from "vitest";
import { draftOf, valuesToSave } from "./serverSettings";
import type { ServerSetting } from "./types";

const field = (key: string, kind: ServerSetting["kind"], value: unknown): ServerSetting => ({
  key,
  group: "g",
  label: key,
  help: "",
  kind,
  nullable: value === null,
  choices: null,
  minimum: null,
  maximum: null,
  value,
  start_value: value,
  overridden: false,
});

describe("server settings form (D-072)", () => {
  const fields = [field("max_retries", "int", 3), field("record_prompts", "bool", true), field("eval_concurrency", "json", {}), field("temperature", "float", null)];
  const initial = draftOf(fields);

  it("shows values as form values", () => {
    expect(initial).toEqual({ max_retries: "3", record_prompts: true, eval_concurrency: "{}", temperature: "" });
  });

  it("sends only changed values and parses JSON", () => {
    const draft = { ...initial, max_retries: "5", eval_concurrency: '{"gemini": 2}' };
    expect(valuesToSave(fields, draft, initial)).toEqual({ values: { max_retries: "5", eval_concurrency: { gemini: 2 } }, invalid: [] });
  });

  it("reports JSON that does not parse", () => {
    const draft = { ...initial, eval_concurrency: "{gemini" };
    expect(valuesToSave(fields, draft, initial)).toEqual({ values: {}, invalid: ["eval_concurrency"] });
  });
});
