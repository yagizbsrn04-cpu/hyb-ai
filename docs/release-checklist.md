# Release checklist

- [ ] CI is green on `main`, including the container job
- [ ] At least one chat, one embedding and one speech model tried with a real provider; results added to `evaluation.md`
- [ ] A backup was restored on a second machine
- [ ] Upgrade from the previous version tried with real data
- [ ] Version changed in `backend/pyproject.toml`, `backend/hyb/__init__.py`, `web/package.json`, `desktop/package.json`, `desktop/src-tauri/Cargo.toml`, `desktop/src-tauri/tauri.conf.json` and `docker-compose.yml`
- [ ] `CHANGELOG.md`, `docs/status.md` and `docs/third-party-licenses.md` describe this version
- [ ] `pip-audit`, `npm audit` and `cargo audit` reviewed
- [ ] No secrets in the history (`git log -p | grep -iE 'sk-|BEGIN .*KEY'`)
- [ ] Repository URL filled in where the documents say `<repository-url>`
- [ ] Private vulnerability reporting switched on in the repository settings
- [ ] Tag pushed; each installer installed, connected and removed once; draft release published
