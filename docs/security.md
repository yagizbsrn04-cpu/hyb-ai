# Security model

## What is protected, and from whom

| Threat | Defence | What remains |
| --- | --- | --- |
| Someone signs in as you | Argon2id password hashes, random session tokens stored only as hashes, HttpOnly SameSite cookies, limits on sign-in attempts | No second factor yet |
| Cross-site requests | A custom header is required for every change; no cross-origin access by default | |
| Script injection | Content security policy with script hashes, no raw HTML in answers, no remote images | Inline styles are allowed |
| Another user reads your data | Every query filters by owner; tests call every route with an id as the wrong user | Enforced in the application, not by database row-level security |
| A stolen database copy | API keys are encrypted with a key that is not in the database | Files and conversations are not encrypted. Use disk encryption. |
| A harmful upload | Content must match the extension; checks for archive bombs, paths, macros, size and length; parsers run in a separate process without network | Parser bugs, inside the sandbox |
| Requests to internal services | Web tools check the resolved address, connect to exactly that address, and check redirects again. Only administrators may add providers on private addresses. | A provider name that later resolves to a private address |
| Generated code | See "Sandbox" | |
| Generated SQL | One `SELECT` in an in-memory DuckDB that holds only that file, without file or network access | |
| Instructions hidden in files or websites | See "Prompt injection" | Cannot be ruled out |
| Runaway cost | Limits on steps, turns, time, tokens and estimated cost | One call can overshoot. Cost limits need the prices you enter. |

An administrator of the server can read everything on it. HYB AI does not protect you from its operator.

## Prompt injection

A model can be misled by text it reads. Marking content as untrusted helps but is not a barrier, so HYB AI relies on what an agent is able to do:

- Web access and running code are off until you allow them, task by task.
- An agent can open only addresses that you wrote or that a search returned. It cannot invent an address that carries your data.
- Each agent has its own short list of tools, and your changes can only shorten it.
- No tool sends messages, changes files outside the task, or deletes anything.
- An agent sees only the files and collections of its task. You can close a collection to agents.
- Agents cannot write to long-term memory.

One path remains: with web access allowed, a misled agent could put private text into a **search query**. Do not combine web access with files you would not show to your search service.

## Sandbox

Generated code runs in bubblewrap with no network, no view of the host's files, no capabilities, an unprivileged user, and limits on time, memory, processes and file size. If the sandbox cannot start, running code is off; there is no weaker fallback. Tests try to read host files, open connections, exhaust memory, loop forever and fork endlessly.

File parsers and ffmpeg use the same sandbox when it is available. Otherwise they run as separate processes with limits.

**In Docker**, the default profiles block the namespaces that bubblewrap needs, so running code is off. `docker-compose.sandbox.yml` turns it on by lifting the seccomp and AppArmor profiles of the containers. Decide which matters more to you. On a dedicated virtual machine the trade is usually fine.

## What you must do

- Keep `HYB_SECRET_KEY` secret and backed up apart from the database. Changing it makes saved API keys unreadable.
- Use HTTPS as soon as anyone reaches the server over a network ([Installation](installation.md#https)).
- Leave registration closed unless you trust everyone who can reach the server.

## Data kept

Conversations, files, tasks and memories stay until you delete them. Deleting a file removes its text, search index and stored copy at once; deleting your account removes everything you own. Task events are kept for 90 days and audit entries for 365 (configurable). Usage records contain no prompts or answers. Logs contain no content, and passwords and keys are filtered out. Backups you made keep deleted data.

To report a vulnerability, see [SECURITY.md](../SECURITY.md).
