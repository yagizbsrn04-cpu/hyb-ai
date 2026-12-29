# Troubleshooting

Start with `docker compose ps` and `docker compose logs app worker --tail 100`. Error messages in the interface carry a request id that you can find in the logs.

| What you see | Cause and solution |
| --- | --- |
| "The HYB AI server cannot be reached" | The app container is stopped or still starting. Check its logs. |
| `HYB_SECRET_KEY must be set` | Run `./scripts/setup.sh`, or set the variable. |
| Files stay "Queued" | The worker is not running: `docker compose up -d worker`. |
| "No suitable model is set up" | No enabled model has the ability that is needed. Tasks need **Use tools**; images need **See images**. |
| "The provider rejected the API key" | Enter the key again and press **Test connection**. Check that the account has credit. |
| "The provider refused the request (400)" mentioning temperature | The model does not accept this setting. Leave **Temperature** empty. |
| Ollama is unreachable from Docker | Use `http://host.docker.internal:11434/v1` and start Ollama with `OLLAMA_HOST=0.0.0.0`. |
| A local model never finishes a task | It may not support tools well, or its context window in Ollama is small. Try a larger model, and set the real context window in the Model Hub. |
| "The stored credential cannot be decrypted" | `HYB_SECRET_KEY` has changed. Restore the old value or enter the keys again. |
| Running code is unavailable | See [Sandbox](security.md#sandbox). On Ubuntu 24.04 without Docker, AppArmor may block it; bubblewrap needs unprivileged user namespaces. |
| Transcripts are poor | The built-in recogniser is basic and English only. Add a speech-to-text model. |
| Search misses rephrased questions | Add an embedding model, then process the files again. |
| Answers arrive all at once behind a proxy | Turn off response buffering in the proxy. |
| The desktop app refuses an address | Public addresses need `https://`. |
| Forgotten password | There is no email reset. An administrator with access to the server can set a new hash: see below. |

Set a new password on the server:

```sh
docker compose exec app python -c "
import asyncio, getpass
from sqlalchemy import update
from hyb.db import session
from hyb.models import User
from hyb.security import hash_password
async def main():
    async with session() as db:
        r = await db.execute(update(User).where(User.email == input('Email: ').lower()).values(password_hash=hash_password(getpass.getpass('New password: '))))
        await db.commit(); print('Changed' if r.rowcount else 'No such account')
asyncio.run(main())"
```
