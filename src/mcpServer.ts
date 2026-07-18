import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { execute, getStatus } from "./workflow.js";
const server = new Server({ name: "langchain-workflow-blueprint", version: "1.0.0" }, { capabilities: { tools: { } } });
server.setRequestHandler("tools/list", async () => ({
  tools: [
    { name: "execute", description: "Execute workflow: LangChain workflow blueprint", inputSchema: { type: "object", properties: { input: { type: "object" }, params: { type: "object" } }, required: ["input"] } },
    { name: "status", description: "Get workflow execution status", inputSchema: { type: "object", properties: { executionId: { type: "string" } } } }
  ]
}));
server.setRequestHandler("tools/call", async (req) => {
  const { name, arguments: args } = req.params;
  if (name === "execute") return { content: [{ type: "text", text: JSON.stringify(await execute(args.input, args.params)) }] };
  if (name === "status") return { content: [{ type: "text", text: JSON.stringify(await getStatus(args.executionId)) }] };
  throw new Error("Unknown tool: " + name);
});
export { server };
