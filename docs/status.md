# Status and limits

Version 0.1.1. Backend, desktop and load results are from 0.1.0 on 29 December 2026; the web interface was tested again on 31 December 2026 on Ubuntu 24.04 with Python 3.13, Node 22 and PostgreSQL 16.

## What was tested

| Check | Result |
| --- | --- |
| Backend tests (`pytest`) | 100 passed |
| Web unit and component tests (`vitest`) | 16 passed |
| Browser journeys against the real server (`playwright`, Chromium) | 12 passed |
| Desktop tests (`cargo test`) | 2 passed |
| Type checks and linters (mypy, ruff, tsc, eslint) | No findings |
| Automated accessibility check, 10 pages, 1280 and 375 pixels wide | No WCAG A or AA findings by axe-core |
| Known vulnerabilities (`pip-audit`, `npm audit`) | 1: CVE-2026-137940 in Pillow. Needs TIFF input and ImageMath, neither of which HYB AI uses. No fix was available. |
| Production install without Docker, from the lock file, unprivileged user, separate worker | Setup token, upload, running code and password reset worked |
| Linux desktop package (.deb) | Built, installed, connected to a server, reconnected after a restart |

## What was not tested

- **Most real AI providers.** Chat with Google Gemini worked on a user's machine: an ordinary answer, and a question about a PDF with a correct page citation. Tasks, agents, images and speech have not been tried with a real model. The adapters follow the documented APIs and are tested against recorded wire formats and a scripted server. No request to OpenAI, Anthropic, Hugging Face or Ollama was made. Answer quality has not been measured.
- **Real search services.** Only the SearXNG format was exercised, by the scripted server. Opening public web pages was not tested; blocking internal addresses was.
- **Docker, beyond one machine.** The image of 0.1.0 was built and started on one Windows computer with Docker Desktop. The CI workflow builds and starts the stack.
- **CI.** The workflows have not run yet.
- **Backup and restore scripts.** Not run, because they need the containers.
- **The Windows installer on Windows.** It was built on Linux and its archive checked. The app itself was run on Linux against a real server: ten checks passed. Neither was run on Windows.
- **macOS installer, AppImage.** Configured in CI, not built. The .rpm was built but not installed. No installer is signed, so Windows and macOS will show a warning.

## What is partly there

- **Built-in speech recognition** is basic: English only and error-prone. Add a speech model for real use. Speaker names and exact times depend on that model.
- **Object detection** has no dedicated model. A vision model describes objects without coordinates.
- **Tables** are extracted from Word, Excel and PowerPoint. In PDFs their text is read, but not their structure.
- **Error messages** that come from the server in detail are in English. The interface and common errors are translated.
- **The workflow editor** is a structured list, not a canvas.
- **Task history as memory** gives the planner short notes on similar tasks. It is off by default.

## Not included

Fine-tuning, team sharing of files or tasks, single sign-on, automatic deletion of old conversations, result reranking, document classification, a visual canvas, and image or video generation.

## Security limits

- **Prompt injection cannot be ruled out.** Text in a file or website can influence a model. HYB AI limits the damage: see [Security model](security.md).
- Separation between users is enforced in the application and tested on every route with an id. PostgreSQL row-level security is not used.
- Running generated code needs the optional sandbox setup when you use Docker.
- No independent security review has been done.
- This version is not certified for regulated data.

## Performance limits

Measured on 2 CPU cores, with server, database and scripted provider on the same machine:

| Users at once | Answers | Errors | First word, median / 95% | Whole answer, median / 95% |
| --- | --- | --- | --- | --- |
| 20 | 100 | 0 | 0.58 s / 0.77 s | 0.78 s / 0.97 s |
| 60 | 180 | 0 | 1.19 s / 2.40 s | 1.67 s / 3.07 s |

These times show HYB AI's own overhead under load. A real model adds its own time.

- Meaning-based search compares the query with every permitted passage. Above roughly a few hundred thousand passages per user this will become slow, because there is no vector index: each embedding model has a different size. This limit is an estimate, not a measurement.
- Long videos take time: at most 48 frames are examined by default.
