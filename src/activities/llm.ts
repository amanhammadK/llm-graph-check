export async function llm(prompt: string, systemPrompt: string): Promise<string> {
  return `AI response: ${prompt.substring(0, 50)}...`;
}

export function configured(): boolean {
  return !!process.env.OPENAI_API_KEY;
}
