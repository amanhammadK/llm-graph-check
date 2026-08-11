# langchain-workflow-blueprint

Research and drafting workflow with AI-powered iteration

## Quick Start

```bash
npm install
cp .env.example .env
# Edit .env with your credentials
npm run dev
```

## Environment Variables

| Variable | Required |
|----------|----------|
| `OPENAI_API_KEY` | Required |

Copy `.env.example` to `.env` and fill in values.


## Tools

- **research** — Conduct iterative research on a topic
- **draft** — Generate draft from research
- **review** — Review and suggest improvements

## Docker

```bash
docker build -t langchain-workflow-blueprint .
docker run -p 8080:8080 --env-file .env langchain-workflow-blueprint
```

## Health Check

```bash
curl http://localhost:8080/health
```

## API

Connect via MCP protocol:
- **SSE endpoint:** `http://localhost:8080/sse`
- **Message endpoint:** `http://localhost:8080/message`

## License

MIT
