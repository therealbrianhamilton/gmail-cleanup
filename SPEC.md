# Gmail Cleanup: Specification

Related docs: [README](README.md), [Architecture](docs/ARCHITECTURE.md), [CHANGELOG](CHANGELOG.md), [Design](DESIGN.md)

## Contents

- [Purpose](#purpose)
- [Goals and non-goals](#goals-and-non-goals)
- [Actors](#actors)
- [Core flows](#core-flows)
- [Requirements](#requirements)
- [Non-functional requirements](#non-functional-requirements)
- [Known gaps and open questions](#known-gaps-and-open-questions)

## Purpose

Free up Gmail storage: save the mail worth keeping to a local folder, then move it and old
clutter to Gmail Trash. It is a script each person runs on their own computer, on their own
mailbox.

## Goals and non-goals

Goals:

- List the threads matching a Gmail search so the user can choose what to keep.
- Save exact copies of kept threads and their attachments before trashing them.
- Clear old clutter by Gmail search and date.

Non-goals:

- No permanent deletion (Trash only, recoverable for 30 days).
- No server, web app, OAuth client or third-party service.
- No sending, drafting or replying to email.
- No collecting or storing anyone's password.

## Actors

- **User**: runs the script, types their own app password, reviews lists and approves every move to Trash.

## Core flows

1. **Find, review, back up, trash.** `--find` writes a review file; the user marks what not to
   keep; running with no option backs up the rest; `--trash` moves both sets to Trash.
2. **Sweep.** `--sweep` or `--sweep-all` moves matching old mail to Trash without a backup.

## Requirements

Settings are in the user's own copy of [config.example.toml](config.example.toml). Tests are in
[tests/test_gmail_backup.py](tests/test_gmail_backup.py) and
[tests/test_spec_docs.py](tests/test_spec_docs.py).

### Find and review

`python gmail_backup.py --find "has:attachment larger:5M"` writes the review file.

| ID | Requirement | Verified by |
|---|---|---|
| FIND-1 | Finding must only read, and write one row per matching thread: move, thread, date, sender and subject. | `test_find_writes_one_row_per_thread` |
| FIND-2 | An existing review file must never be overwritten. | `test_find_never_overwrites_a_review` |
| FIND-3 | In the move column, blank or `y` means keep a copy and `n` means do not. Any other value must stop the run before signing in. | `test_review_marks_split_the_threads`, `test_unknown_mark_stops_the_run` |
| FIND-4 | Email text must never be able to run as a spreadsheet formula. | `test_email_text_cannot_become_a_formula` |

### Local export

| ID | Requirement | Verified by |
|---|---|---|
| EXPORT-1 | Exporting must only read: the mailbox is opened read-only and fetching does not mark mail read. | `test_reads_without_changing_anything` |
| EXPORT-2 | The app password must be typed at a hidden prompt and never written to disk or output. | `test_password_is_never_written` |
| EXPORT-3 | Every message of a kept thread must be saved as the exact bytes Gmail returns (`.eml`), plus a readable `email.txt`. | `test_saves_exact_message_text_and_attachment` |
| EXPORT-4 | Every attachment must be saved, except Outlook signature images. | `test_saves_exact_message_text_and_attachment` |
| EXPORT-5 | A thread saves to `year/date subject`; two different threads must never share a folder. | `test_two_threads_never_share_a_folder` |
| EXPORT-6 | A different file is never overwritten, and running again must add no duplicates. | `test_rerun_adds_nothing_and_never_overwrites` |
| EXPORT-7 | Each written file must be hash-checked. A missing or failed thread is logged, the run continues, and the exit code is non-zero. | `test_missing_thread_is_reported_and_the_run_continues` |

### Trash after backup

`--trash` moves the reviewed threads to Gmail Trash: those backed up, and those marked `n`.

| ID | Requirement | Verified by |
|---|---|---|
| TRASH-1 | A thread marked to keep must be trashed only if every message and attachment now in Gmail is byte-identical to a saved file. Otherwise it stays and is reported. | `test_unverified_backup_is_never_trashed` |
| TRASH-2 | Nothing is trashed until the counts are shown and `yes` is typed. | `test_nothing_is_trashed_without_yes` |
| TRASH-3 | Trash means moving to Gmail Trash. The script never expunges or deletes permanently. | `test_trash_moves_verified_and_unwanted_threads` |
| TRASH-4 | Threads that are starred or newer than the age limit are counted separately and trashed only after a second `yes`. | `test_protected_threads_need_a_second_yes` |
| TRASH-5 | Each run logs every thread's result. | `test_trash_moves_verified_and_unwanted_threads` |
| TRASH-6 | Checking and moving must show progress, and moving starts with an acknowledgment. | `test_checking_and_moving_show_progress` |

### Sweep by search and date

| ID | Requirement | Verified by |
|---|---|---|
| SWEEP-1 | A sweep must need both a search and a `--before` date; `--after` narrows the range. | `test_sweep_needs_a_before_date` |
| SWEEP-2 | Starred mail and mail with attachments must never be swept. | `test_sweep_query_protects_starred_and_attachments` |
| SWEEP-3 | The count and sample subjects must be shown, and nothing is moved until `yes` is typed. | `test_sweep_shows_samples_and_needs_yes` |
| SWEEP-4 | Matches are moved to Trash in batches with progress, and the run is logged. | `test_sweep_trashes_in_batches_and_logs` |
| SWEEP-5 | `--sweep-all` must run every saved sweep after one sign-in, asking for a separate `yes` for each. | `test_sweep_all_asks_for_each_saved_sweep` |
| SWEEP-6 | A batch Gmail refuses must be retried in halves. A single refused message stops the run, shows Gmail's reason and logs the count from completed batches. | `test_refused_batch_is_split`, `test_refusal_stops_with_the_reason_and_is_logged` |

## Non-functional requirements

| ID | Requirement | Verified by |
|---|---|---|
| SEC-1 | Settings, review files, logs and saved mail must not be committed: `config.toml` and `data/` are gitignored. CI also scans for secrets. | `test_private_files_are_ignored` |
| SEC-2 | Mail goes only between Gmail (over TLS) and this computer. | Code review (only `imaplib` opens a connection) |

- **Dependencies:** Python 3.11 or later, standard library only.
- **Cost:** free.
- **Accessibility:** a text command line with typed answers and no color-only signals.

## Known gaps and open questions

- Only Gmail: the script relies on Gmail's IMAP extensions.
- Accounts without app passwords (some work or school accounts) cannot use it.
- Swept mail is not backed up.
- `--find` has been tested against a stand-in server only.
