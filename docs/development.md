# Development

## Run from source

```sh
docker compose -f docker-compose.dev.yml up -d          # PostgreSQL with development and test databases
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.lock
.venv/bin/pip install -e "backend[dev,local-speech,otel]"

cd backend
export HYB_EMBEDDED_WORKER=true
../.venv/bin/alembic upgrade head
../.venv/bin/uvicorn hyb.main:app --reload               # http://localhost:8000/api/docs

cd ../web && npm ci && npm run dev                       # http://localhost:3000
```

System packages: `ffmpeg tesseract-ocr tesseract-ocr-tur espeak-ng bubblewrap`.

To work without a paid provider, run `python -m devtools.fake_provider` in `backend/` and add it in the Model Hub as an OpenAI-compatible server at `http://127.0.0.1:9099/v1` with the model `scripted-chat`. It follows fixed rules and is not an AI model. The application itself contains no scripted answers.

## Test

```sh
cd backend && ruff check . && mypy hyb && pytest
cd web && npm run typecheck && npm run lint && npm test
cd web && npx next build && npm run e2e                  # needs the hyb_e2e database
cd desktop/src-tauri && cargo test
```

Tests start a real worker, a real database and real tools. Only the model provider is replaced. `npm run e2e` starts its own server and empties `hyb_e2e`. Set `HYB_CHROMIUM` to use an installed browser, and `HYB_SCREENSHOTS=<folder>` to save screenshots.

## Common changes

- **A tool:** add a function with `@tool(...)` in `tools/builtin.py`, with a Pydantic argument model and a permission. List it in an agent in `agents/definitions.py`. Web and code tools need the user's permission for each task.
- **An agent:** add an `AgentDef` with its own result schema.
- **A provider:** subclass `Adapter`, register it in `MODEL_KINDS`, and add a wire-format test. Servers that copy the OpenAI API need no new adapter.
- **A table or column:** change `models.py`, run `alembic revision --autogenerate -m "..."`, and read the result.
- **A language:** copy `web/src/messages/en.ts`, translate it, and add one line in `web/src/lib/i18n.tsx`. Layout uses logical directions, so a right-to-left language needs only `dir: "rtl"`. A test compares keys and placeholders.
- **A dependency:** change `pyproject.toml`, then make the lock file again in a clean Python 3.13 environment on Linux: `pip install "./backend[local-speech]" && pip freeze | grep -v ^hyb-ai > backend/requirements.lock`.

## Windows app

`windows/` is an Electron app with its own installer. It can be built on Linux: `sudo apt install nsis && ./windows/build.sh`. The logic that finds and starts the server is in `src/server.js` and is tested without Electron.

## Desktop app for Linux and macOS

Install Rust and the [Tauri system packages](https://tauri.app/start/prerequisites/), then:

```sh
cd desktop && npm ci && npx tauri build --bundles deb       # or rpm, appimage, nsis, msi, dmg
```

The bundled setup page is the only page that can call the app's commands. Pages from the server cannot.
