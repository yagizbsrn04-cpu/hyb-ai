# HYB AI

HYB AI is a self-hosted AI workspace. You bring your own model provider or a local model. HYB AI adds chat with your files, analysis of images, audio, video and datasets, and tasks that several specialised agents plan and carry out together.

![The Command Center](docs/screenshots/command-center.png)

**Status: 0.1.1, an early version.** All features below run and are covered by automated tests, which use a scripted stand-in for the model provider. With a real provider, **only chat with Google Gemini has been tried so far**. Read [Status and limits](docs/status.md) before you rely on it.

## What it does

| Area | Included |
| --- | --- |
| Chat | Streaming answers, stop, regenerate, attachments, folders, search, export, checked citations |
| Tasks | Planning, parallel agents, live timeline, review with one round of corrections, cancel, retry of missing steps, limits on time, tokens and estimated cost |
| Files | PDF (with OCR), Word, Excel, PowerPoint, text, CSV, JSON, images, audio, video, ZIP archives of code |
| Search | Keyword search always; meaning-based search when you add an embedding model; citations with page or time |
| Agents | Ten built-in agents, your own instructions, tool restrictions, custom agents |
| Workflows | Saved steps with inputs, conditions and dependencies |
| Providers | OpenAI, Anthropic, Google Gemini, Hugging Face, Ollama, other OpenAI-compatible servers; Brave, Tavily or SearXNG for web search |
| Interface | English and Turkish, light and dark, desktop and phone, optional desktop app |

## Install

You need [Docker](https://docs.docker.com/get-docker/) with Compose, about 4 GB of free memory and 5 GB of disk space.

```sh
git clone <repository-url> hyb-ai
cd hyb-ai
./scripts/setup.sh          # creates .env with fresh secrets and prints your setup token
docker compose up -d --build
```

Open <http://localhost:8000>, create the first account with the setup token, and add a provider and a model in the **Model Hub**.

Other ways to install, HTTPS, the desktop app and upgrades: [Installation](docs/installation.md).

## Documentation

- For users: [Installation](docs/installation.md), [User guide](docs/user-guide.md), [Configuration](docs/configuration.md), [Troubleshooting](docs/troubleshooting.md)
- For developers: [Architecture](docs/architecture.md), [Development](docs/development.md), [Database](docs/database.md), [API](docs/api.md), [Evaluation](docs/evaluation.md)
- [Security model](docs/security.md), [Status and limits](docs/status.md), [Roadmap](docs/roadmap.md), [Release checklist](docs/release-checklist.md)

## Privacy

HYB AI sends no telemetry. Your data stays on your server, except for what you have it send: text and images go to the model providers you configure, and search terms go to your search service.

## License

[Apache License 2.0](LICENSE). Third-party components keep their own licenses: [docs/third-party-licenses.md](docs/third-party-licenses.md).
