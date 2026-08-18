import { describe, it, expect } from "vitest";
import { run } from "../src/workflow.js";

describe("Langchain Workflow Blueprint", () => {
  it("should execute workflow", async () => {
    const r = await run({test: true});
    expect(r).toBeDefined();
    expect(r).toHaveProperty("configured");
    expect(r).toHaveProperty("question");
    expect(r).toHaveProperty("answer");
    expect(r).toHaveProperty("improvements");
  });
});
