# Architecture

Related docs: [SPEC](../SPEC.md), [README](../README.md)

One script, [gmail_backup.py](../gmail_backup.py), using only the Python standard library.

| Part | Job |
|---|---|
| `Mailbox` | The few IMAP calls, on Gmail's All Mail folder; read-only until a confirmed move |
| `find`, `read_review` | Write the review file and read the user's marks |
| `export`, `save_thread` | Save `.eml`, attachments and `email.txt`, hash-checked |
| `trash` | Check the saved copies against Gmail, then move threads after `yes` |
| `sweep` | Move search matches in batches after `yes` |
| `main` | Settings, sign-in and dispatch; connection and prompts are passed in so tests can replace them |

Data flow: Gmail search, then `data/review.csv`, then the destination folder, then Gmail Trash.
Logs are JSON files in `data/`.
