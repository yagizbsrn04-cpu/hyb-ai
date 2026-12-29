# Configuration

The server reads environment variables, or `.env` with Docker. Provider keys are entered in the Model Hub, not here.

| Variable | Default | Meaning |
| --- | --- | --- |
| `HYB_ENV` | `development` | `production` refuses to start without a proper secret key |
| `HYB_SECRET_KEY` | none in production | Encrypts provider keys. At least 32 characters |
| `HYB_DATABASE_URL` | local database | `postgresql+asyncpg://user:password@host:5432/name` |
| `HYB_DATA_DIR` | `./data` | File storage |
| `HYB_WEB_DIR` | none | Folder of the built web interface |
| `HYB_SETUP_TOKEN` | none | Required for the first account when set |
| `HYB_COOKIE_SECURE` | `false` | Set to `true` with HTTPS |
| `HYB_TRUSTED_PROXY` | `false` | Take the client address from the proxy. Only behind your own proxy |
| `HYB_ALLOWED_ORIGINS` | `[]` | JSON list of other sites that may call the API |
| `HYB_SESSION_DAYS` | `14` | Length of a session |
| `HYB_EMBEDDED_WORKER` | `false` | Run the worker inside the web process |
| `HYB_WORKER_CONCURRENCY` | `2` | Jobs at once per worker |
| `HYB_CODE_EXECUTION` | `auto` | `off` disables running code even where the sandbox works |
| `HYB_LOG_LEVEL` | `INFO` | |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | none | Sends traces there. Needs `pip install "hyb-ai[otel]"` |

**Limits for files:** `HYB_MAX_UPLOAD_MB` (200), `HYB_MAX_DOCUMENT_MB` (50), `HYB_MAX_DOCUMENT_PAGES` (1500), `HYB_MAX_AUDIO_MINUTES` (180), `HYB_MAX_VIDEO_MINUTES` (180), `HYB_VIDEO_MAX_FRAMES` (48), `HYB_VIDEO_FRAME_INTERVAL_S` (10), `HYB_USER_STORAGE_MB` (5000).

**Limits for tasks.** Users can choose less, never more: `HYB_MAX_TASK_STEPS` (12), `HYB_MAX_AGENT_ITERATIONS` (12), `HYB_MAX_PARALLEL_STEPS` (4), `HYB_MAX_TASK_SECONDS` (1800), `HYB_MAX_TASK_TOKENS` (400000), `HYB_MAX_TASK_COST` (5, in the currency of the prices you enter), `HYB_MAX_ACTIVE_TASKS_PER_USER` (5).

**Requests:** `HYB_RATE_LIMIT_PER_MINUTE` (600 per user), `HYB_AUTH_RATE_LIMIT_PER_MINUTE` (10 per address and per account).

**Retention:** `HYB_RETENTION_DAYS_TASK_EVENTS` (90), `HYB_RETENTION_DAYS_AUDIT` (365).

The full list is in [`backend/hyb/config.py`](../backend/hyb/config.py).
