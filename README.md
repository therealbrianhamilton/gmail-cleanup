# Gmail Cleanup

A Gmail cleanup utility that you run yourself, on your own mailbox.

> **Beta. Use at your own risk.** It moves mail to Trash in bulk. Read every count and sample
> before you type `yes`, and check your saved files before emptying Trash.

- **Save attachments and messages** to local storage, or to Dropbox by saving into your synced
  Dropbox folder. They are sorted into a folder per year, then per date and subject.
- **Delete by attachment:** find threads with attachments, keep copies of the ones you choose,
  then trash them.
- **Delete by label, category or date range:** sweep old clutter without keeping copies.

The script never deletes permanently: you have 30 days to restore anything from Gmail Trash.

Related docs: [SPEC](SPEC.md), [Architecture](docs/ARCHITECTURE.md), [CHANGELOG](CHANGELOG.md)

## Contents

- [What you need](#what-you-need)
- [Set up](#set-up)
- [Keep what matters, then trash it](#keep-what-matters-then-trash-it)
- [Sweep old clutter](#sweep-old-clutter)
- [Helping someone else](#helping-someone-else)
- [If something goes wrong](#if-something-goes-wrong)
- [Development](#development)
- [License](#license)

## What you need

- [Python](https://www.python.org/downloads/) 3.11 or later. Nothing else to install.
- A Gmail account with [2-Step Verification](https://myaccount.google.com/security) on.
- An [app password](https://myaccount.google.com/apppasswords). It gives full access to your
  mail, so type it only into the script's hidden prompt and delete it when you are done.

## Set up

Download this repository, open a terminal in its folder, and copy the settings file.

```bash
cp config.example.toml config.toml
```

Edit `config.toml` to choose where saved mail goes and which sweeps to run. `config.toml` and
`data/` stay on your computer and are never committed.

## Keep what matters, then trash it

1. List candidates. Any Gmail search works; `--before` and `--after` are optional.

```bash
python gmail_backup.py --find "has:attachment larger:5M" --before 2025-01-01
```

2. Open `data/review.csv` in a spreadsheet. Put `n` in the `move` column for threads you do not
   want a copy of. Blank means keep a copy. **Delete the row of any thread that should stay in
   Gmail.** Save it as CSV.
3. Save copies. This only reads your mail.

```bash
python gmail_backup.py
```

4. Look at the saved files, then trash. **Rows marked `n` are trashed without a copy.**

```bash
python gmail_backup.py --trash
```

A kept thread is trashed only if every message and attachment matches a saved file. It asks for
`yes`, and asks again about starred or recent mail. To start a new review, rename or delete
`data/review.csv`.

## Sweep old clutter

A sweep moves search matches to Trash **without a backup**. Starred mail and mail with
attachments are skipped. It shows the count and sample subjects, then waits for `yes`.

```bash
python gmail_backup.py --sweep "category:promotions" --before 2025-01-01
```

To run every sweep in `config.toml` with one sign-in:

```bash
python gmail_backup.py --sweep-all
```

Read the samples first. Account notices and confirmations often have no attachment; exclude
senders you care about, for example `"category:updates -from:mybank.com"`.

## Helping someone else

Run it on their computer, or have them run it, and let them type their own app password. Never
ask anyone to send you one. Saved mail can hold ID numbers and financial records, so keep the
destination folder private.

## If something goes wrong

| Message or problem | What to do |
|---|---|
| Sign-in fails | Use an app password, not your normal password. Some work or school accounts do not allow them. |
| All Mail cannot be found | In Gmail settings, under Labels, turn on "Show in IMAP" for All Mail. |
| Windows says `cp` is unknown | Use `copy config.example.toml config.toml`. |
| Some threads failed to save | Run the backup again; it only adds what is missing. See `data/export-log.json`. |

## Development

```bash
python -m unittest discover -s tests -t . && ruff check .
```

`ruff` is the only extra tool (`pip install ruff`).

## License

[MIT](LICENSE). No warranty: read the counts and samples before you type `yes`.
