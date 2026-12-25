# apple-agent-tools: rules for agents

Small command-line tools that help coding agents build Apple apps. `README.md` says what each does.

- One file per tool in `bin/`, standard library only, Python 3.11+. `duo/` holds the simulator helpers' source.
- **Lint rules:** each needs an id, a severity, a one-line why and a fix that names the replacement API. A new
  rule needs a test that catches the fault and one near miss that passes. An error must be right almost every
  time; otherwise make it advice. Update the counts in `README.md`.
- **Never commit Apple's pages.** `hig` and `apple-docs` write outside the repo.
- Test with `python3 -m pytest -q` on a Mac.
- Nothing personal belongs here: no app names, home paths or device ids. Private notes go in `AGENTS.local.md`.
- GitHub gets a snapshot when a `v*` tag is pushed to Gitea; merging publishes nothing. Commit subjects and PR
  titles use Conventional Commits, because the public commit lists them.
