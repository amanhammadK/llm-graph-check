# LangChain Workflow Blueprint

[![License: Commercial](https://img.shields.io/badge/License-Commercial-red.svg)](LICENSE)
[![Node.js 18+](https://img.shields.io/badge/Node.js-18+-green.svg)](https://nodejs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.3+-blue.svg)](https://www.typescriptlang.org/)
[![MCP Compatible](https://img.shields.io/badge/MCP-Compatible-green.svg)](https://modelcontextprotocol.io/)

A LangChain-style research → draft → review pipeline implemented as plain async steps. Runs without the LangChain dependency while maintaining the same composable workflow shape. Exposed as an MCP server for AI-assisted research workflows.

## Features

- **Topic Decomposition** — Automatically breaks research questions into sub-questions with key term extraction
- **Source Credibility Scoring** — Evaluates sources based on domain authority, citations, technical depth, and content quality
- **Iterative Research** — Configurable depth (1–3 rounds) with accumulating context for comprehensive coverage
- **Synthesis Engine** — Combines findings from multiple sources with conflict detection
- **Citation Tracking** — Automatic bibliography generation with credibility scores
- **Draft Generation** — LLM-powered technical writing from synthesized research
- **Review Pipeline** — AI-powered editorial review with improvement suggestions
- **MCP Server** — Seamless integration with AI assistants and research tools

## Architecture

```
langchain-workflow-blueprint/
├── src/
│   ├── core.ts            # Topic decomposition, source scoring, synthesis
│   ├── workflow.ts        # Pipeline orchestration (research → draft → review)
│   ├── activities/
│   │   ├── index.ts       # Activity implementations (research, draft, review)
│   │   └── llm.ts         # LLM integration
│   ├── llm.ts             # OpenAI API client
│   ├── mcpServer.ts       # MCP tool definitions and routing
│   └── index.ts           # Express server with SSE transport
├── app/                   # Web interface (if applicable)
├── tests/
├── Dockerfile
└── tsconfig.json
```

### Workflow Pipeline

```
┌──────────────┐    ┌──────────────┐    ┌──────────────┐
│   Research   │ →  │    Draft     │ →  │    Review    │
│   (Multi-    │    │   (LLM)     │    │   (LLM)     │
│    Round)    │    │              │    │              │
└──────────────┘    └──────────────┘    └──────────────┘
       ↑                    ↑                    │
       └────────────────────┴────────────────────┘
                    Iterative Refinement
```

## Installation

### Prerequisites

- Node.js 18+
- npm

### Setup

```bash
# Clone the repository
git clone <repository-url>
cd langchain-workflow-blueprint

# Install dependencies
npm install

# Copy environment configuration
cp .env.example .env
# Edit .env with your credentials
```

### Docker

```bash
docker build -t langchain-workflow-blueprint .
docker run -p 8080:8080 --env-file .env langchain-workflow-blueprint
```

## Usage

### Start the Server

```bash
npm run dev
# or
npm start
```

The server starts on port `8080` by default.

### Health Check

```bash
curl http://localhost:8080/health
```

### MCP Integration

Connect via SSE:

- **SSE Endpoint:** `http://localhost:8080/sse`
- **Message Endpoint:** `http://localhost:8080/message`

## API

### MCP Tools

#### `run_research`

Runs a complete research-and-draft workflow with configurable depth.

**Parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `question` | string | Yes | Research question or topic |
| `depth` | number | No | Research rounds: 1 (shallow), 2 (default), 3 (deep) |

**Response:**

```json
{
  "status": "completed",
  "question": "What are the best practices for microservices architecture?",
  "answer": "Microservices architecture best practices include...",
  "improvements": [
    "Add specific examples of service mesh implementations",
    "Include case studies from production environments"
  ],
  "configured": true
}
```

## Research Depth Configuration

| Depth | Max Sub-Questions | Sources per Question | Max Synthesis Length |
|-------|-------------------|---------------------|---------------------|
| 1 (Shallow) | 3 | 2 | 500 chars |
| 2 (Default) | 5 | 3 | 1000 chars |
| 3 (Deep) | 8 | 4 | 2000 chars |

## Source Credibility Scoring

### Domain Authority Tiers

| Tier | Domains | Score Modifier |
|------|---------|----------------|
| High | arxiv.org, nature.com, ieee.org, .gov, .edu | +30 |
| Medium | wikipedia.org, medium.com, dev.to | +15 |
| Low | reddit.com, quora.com | -20 |

### Quality Factors

| Factor | Effect |
|--------|--------|
| 5+ citations | +15 |
| Technical terminology | +10 |
| Comprehensive content (5000+ chars) | +5 |
| Heavy hedging language | -5 |
| Very short content (<200 chars) | -10 |

## Topic Decomposition

The system automatically generates sub-questions based on key terms:

```
Input: "What are the best practices for microservices architecture?"

Generated Sub-Questions:
1. What is the definition and scope of microservices?
2. How does microservices relate to architecture?
3. What are the current developments in microservices architecture?
4. What are the challenges and limitations of microservices?
5. What are best practices for microservices?
```

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `PORT` | No | `8080` | Server port |
| `OPENAI_API_KEY` | Yes | — | OpenAI API key for research and drafting |
| `OPENAI_BASE_URL` | No | `https://api.openai.com/v1` | OpenAI API base URL |
| `OPENAI_MODEL` | No | `gpt-4o-mini` | OpenAI model for generation |

## Testing

```bash
npm test
```

## License

MIT License. See [LICENSE](LICENSE) for details.
