import { research, draft, review } from "./activities/index.js";

export async function run(args: any): Promise<any> {
  const ctx = await research(args.question, Number(args.depth) || 2);
  const answer = await draft(args.question, ctx);
  const improvements = await review(answer);
  return { configured: configured(), question: args.question, answer, improvements };
}
