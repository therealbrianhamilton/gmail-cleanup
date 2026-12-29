# Rules for working in this repo

- [SPEC.md](SPEC.md) is the source of truth. Change it first, then tests, then code.
- Read [ARCHITECTURE.md](docs/ARCHITECTURE.md) before changing code, and [DESIGN.md](DESIGN.md) before user-facing work.
- Keep [README.md](README.md) and [CHANGELOG.md](CHANGELOG.md) current in the same change.
- Never commit `config.toml`, `data/`, saved mail, addresses or passwords.
- Never delete mail permanently. Every move to Trash needs a typed `yes`.
- Run `python -m unittest discover -s tests -t .` and `ruff check .` before every commit.
