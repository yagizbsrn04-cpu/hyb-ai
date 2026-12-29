# Contributing

Thank you for helping. Small fixes can go straight to a pull request. For larger changes, open an issue first so that we agree on the direction.

1. Set up your machine with [docs/development.md](docs/development.md).
2. Make one change per pull request, with a test that fails without it.
3. Run the checks listed there. CI runs the same ones.
4. Update the documents, and `docs/status.md` if limits change.

House rules:

- No buttons without a function, no invented numbers, no scripted answers inside `backend/hyb`.
- Text in the interface goes into every dictionary in `web/src/messages`.
- Queries for user data filter by owner. A new route with an id belongs in `test_users_cannot_reach_each_other`.
- Anything that reads untrusted files runs through `isolate.py`.
- Say in the pull request what you tested and what you could not.

Contributions are accepted under the [Apache License 2.0](LICENSE).
