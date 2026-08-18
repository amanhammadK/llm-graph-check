import { llm, configured } from "./llm.js";

export async function research(question: string, depth = 2): Promise<string> {
  let ctx = "";
  for (let i = 0; i < depth; i++) {
    const more = await llm(`Research round ${i + 1}. Question: ${question}. Existing notes:\n${ctx}\nFind new specifics.`, "You are a research analyst.");
    ctx += `\n${more}`;
  }
  return ctx;
}

export async function draft(question: string, research: string): Promise<string> {
  return llm(`Write a clear answer to: ${question}\n\nBased on research:\n${research}`, "You are a technical writer.");
}

export async function review(draftText: string): Promise<string[]> {
  if (!configured()) return ["Review skipped (no LLM key)."];
  const out = await llm(`List concrete improvements for this draft:\n${draftText}`, "You are a strict editor.");
  return out.split("\n").map((s) => s.trim()).filter(Boolean);
}
