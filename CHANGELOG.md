# Changelog

Back to [SPEC.md](SPEC.md).

## 2026-12-29

- Removed the [SPEC](SPEC.md) note that `--find` had only run against a stand-in server. Why: it has now worked on a real mailbox.
- [README](README.md) now opens with what the tool does and a beta, use-at-your-own-risk notice. Why: it is public.
- Added the MIT [LICENSE](LICENSE). Why: the repository is public and others are meant to use it.
- Made the project shareable: added `--find` and a single review file (FIND-1 to FIND-4),
  replacing hand-built thread lists; added [config.example.toml](config.example.toml), with each
  user's `config.toml` left out of git; rewrote [SPEC.md](SPEC.md) and [README.md](README.md);
  added CI and repo files. Why: so other people can use it.
- Added `--sweep` and `--sweep-all` (SWEEP-1 to SWEEP-6), including splitting a batch Gmail
  refuses. Why: to clear old clutter by search and date.
- Added `--trash` (TRASH-1 to TRASH-6), with progress output. Why: to remove mail once copies are
  verified.
- Added the IMAP export (EXPORT-1 to EXPORT-7). Why: to keep exact copies without a connector.
