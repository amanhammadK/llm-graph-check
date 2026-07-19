import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { run } from "./workflow.js";

export const server = new Server(
  { name: "langchain-workflow-blueprint", version: "1.0.0" },
  { capabilities: { tools: {} } }
);

server.setRequestHandler("list_tools", async () => ({
  tools: [
    {
      name: "run_research",
      description: "Run a research-and-draft workflow (LangChain-style steps)",
      inputSchema: { type: "object", properties: {          question: { type: "string", description: "Research question" },
          depth: { type: "number", description: "Number of research rounds" },
      }, required: ["question"] },
    },
  ],
}));

server.setRequestHandler("call_tool", async (request) => {
  const { name, arguments: args } = request.params;
  if (name === "run_research") {
    const result = await run(args);
    return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
  }
  throw new Error("Unknown tool");
});
