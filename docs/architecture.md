# Architecture

HYB AI is a modular monolith: one Python package that runs as a web process and as a worker process, with PostgreSQL as the only other service.

```mermaid
flowchart LR
  browser[Browser or desktop app] -->|HTTPS, SSE| api[Web process]
  api --> db[(PostgreSQL + pgvector)]
  api --> files[(File storage)]
  worker[Worker process] -->|claims jobs| db
  worker --> files
  worker --> box[Isolated subprocesses]
  api --> providers[Model providers]
  worker --> providers
  worker --> search[Search service and web]
```

## Modules in `backend/hyb`

| Module | Responsibility |
| --- | --- |
| `api/` | Routes, input validation, sign-in, CSRF, rate limits |
| `chat.py` | One conversation turn: memory, retrieval, images, streaming |
| `agents/` | `definitions` (roles, tools, result schemas), `runner` (one agent), `engine` (tasks and workflows) |
| `tools/` | `registry` (permissions, validation, timeouts, audit), `builtin`, `web` |
| `providers/` | `base` (neutral format), one adapter per API family, `router` (selection, retry, fallback, usage, budget) |
| `processing/` | `sniff` (file validation), `pipeline`, `media`, `isolated` (parsers in a separate process) |
| `rag.py`, `sources.py` | Chunking, hybrid search; numbered evidence and citation checks |
| `isolate.py` | The sandbox |
| `jobs.py`, `worker.py` | Durable queue, leases, retries, cleanup |
| `models.py`, `migrations/` | Schema |

The web interface in `web/` is a Next.js static export. The web process serves it, so interface and API share one origin and one cookie. The desktop app in `desktop/` opens that same interface in its own window.

## How a task runs

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> planning: worker claims the job
  planning --> running: steps are saved
  running --> reviewing: all steps have ended
  reviewing --> running: reviewer sends steps back, once
  reviewing --> writing
  writing --> succeeded
  planning --> failed
  running --> failed: a limit is reached or no step worked
  running --> cancelled
```

1. The **orchestrator** judges the objective and picks specialists. For a simple objective it creates one step.
2. Otherwise the **planner** proposes steps. The engine rejects plans with cycles, unknown agents or too many steps, and allows one repair.
3. Steps whose dependencies are done run at the same time, up to the limit. Each specialist works in a bounded loop of model and tool calls and must hand in a result that matches its schema.
4. The **quality reviewer** checks the results and may send steps back once.
5. The orchestrator writes the answer. Citations that match no evidence are removed.

A workflow skips planning and review: its saved steps run through the same engine. Agents never start other agents, so recursion is impossible.

Every step and event is stored. If a worker dies, its lease expires after 60 seconds, another worker claims the job, and finished steps are kept.

## Decisions and trade-offs

- **No Redis.** The queue (`FOR UPDATE SKIP LOCKED`), rate limits and live events use PostgreSQL. This removes a service and makes "create the task and queue it" one transaction. The cost is polling every 0.5 seconds. Redis would pay off at far higher load.
- **Two search methods.** Keyword search needs no model and handles names and numbers well. Vector search finds rephrasings. Reciprocal rank fusion merges them without tuning.
- **No agent framework.** The engine is about 500 lines with explicit states, which keeps limits, cancellation and recovery visible.
- **Fallback only before the first word.** After that, a second model would continue another model's sentence.
- **Result schemas through a tool call.** `submit_result` works the same with every provider that supports tools.
- **One origin.** No CORS, no tokens in the browser's storage, and a strict content security policy.
