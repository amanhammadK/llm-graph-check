import { OpenAIStream, StreamingTextResponse } from 'ai';
import Configuration from 'openai';
import OpenAIApi from 'openai';

export const runtime = 'edge';

export async function POST(req: Request) {
  const { messages } = await req.json();
  const openai = new OpenAIApi({ apiKey: process.env.OPENAI_API_KEY });
  const response = await openai.chat.completions.create({
    model: 'gpt-4',
    stream: true,
    messages,
  });
  const stream = OpenAIStream(response);
  return new StreamingTextResponse(stream);
}