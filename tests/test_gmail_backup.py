import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from email.message import EmailMessage
from pathlib import Path

import gmail_backup


def message(subject="Offer: letter", body="Hello", attachments=(("offer.pdf", b"PDF-1"),)):
    mail = EmailMessage()
    mail["Subject"] = subject
    mail["From"] = "a@example.com"
    mail["To"] = "b@example.com"
    mail["Date"] = "Tue, 07 Jan 2014 10:05:00 -0500"
    mail.set_content(body)
    for name, data in attachments:
        mail.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    return mail.as_bytes()


class FakeImap:
    """Stands in for imaplib.IMAP4_SSL: threads maps a hex thread ID to raw messages."""

    def __init__(self, threads):
        self.threads = {str(int(tid, 16)): raws for tid, raws in threads.items()}
        self.calls, self.current, self.starred, self.trashed = [], [], set(), []

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\All \\HasNoChildren) "/" "[Gmail]/All Mail"']

    def select(self, mailbox, readonly=False):
        self.calls.append(("select", mailbox, readonly))
        return "OK", [b"1"]

    def uid(self, command, *args):
        self.calls.append((command, *args))
        if command == "SEARCH":
            self.current, self.thread = self.threads.get(args[-1], []), args[-1]
            return "OK", [" ".join(str(i + 1) for i in range(len(self.current))).encode()]
        if command == "STORE":
            self.trashed.append(format(int(self.thread), "x"))
            return "OK", []
        if args[-1] == "(FLAGS INTERNALDATE)":
            flags = rb"\Flagged" if self.thread in self.starred else b""
            return "OK", [b'1 (UID 1 FLAGS (%s) INTERNALDATE "07-Jan-2014 10:05:00 +0000")' % flags]
        raw = self.current[int(args[0]) - 1]
        return "OK", [(b"1 (UID 1 BODY[] {%d}" % len(raw), raw), b")"]


class Workspace(unittest.TestCase):
    """Shared temp folder and export helper; holds no tests of its own."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dest = self.root / "backup"

    def run_export(self, threads, ids=None):
        self.imap = FakeImap(threads)
        log = self.root / "log.json"
        with redirect_stdout(io.StringIO()):
            code = gmail_backup.export(
                gmail_backup.Mailbox(self.imap), ids or list(threads), self.dest, log)
        return code, json.loads(log.read_text(encoding="utf-8"))

    def files(self):
        return sorted(p.relative_to(self.dest).as_posix() for p in self.dest.rglob("*") if p.is_file())

class ExportTest(Workspace):
    def test_reads_without_changing_anything(self):
        self.run_export({"a1": [message()]})
        self.assertIn(("select", '"[Gmail]/All Mail"', True), self.imap.calls)
        self.assertEqual([c for c in self.imap.calls if c[0] == "FETCH"], [("FETCH", b"1", "(BODY.PEEK[])")])

    def test_saves_exact_message_text_and_attachment(self):
        raw = message(attachments=(("offer.pdf", b"PDF-1"), ("image001.png", b"logo")))
        code, _ = self.run_export({"a1": [raw]})
        folder = "2014/2014-01-07 Offer letter"
        self.assertEqual(code, 0)
        self.assertEqual(self.files(), [f"{folder}/email.txt", f"{folder}/message-01.eml", f"{folder}/offer.pdf"])
        self.assertEqual((self.dest / folder / "message-01.eml").read_bytes(), raw)
        self.assertEqual((self.dest / folder / "offer.pdf").read_bytes(), b"PDF-1")
        self.assertIn("Hello", (self.dest / folder / "email.txt").read_text(encoding="utf-8"))

    def test_two_threads_never_share_a_folder(self):
        self.run_export({"a1": [message()], "b2": [message()]})
        self.assertEqual(len(list((self.dest / "2014").iterdir())), 2)

    def test_rerun_adds_nothing_and_never_overwrites(self):
        threads = {"a1": [message(), message(attachments=(("offer.pdf", b"PDF-2"),))]}
        self.run_export(threads)
        first = self.files()
        self.run_export(threads)
        self.assertEqual(self.files(), first)
        folder = self.dest / "2014" / "2014-01-07 Offer letter"
        self.assertEqual((folder / "offer.pdf").read_bytes(), b"PDF-1")
        self.assertEqual((folder / "offer (2).pdf").read_bytes(), b"PDF-2")

    def test_missing_thread_is_reported_and_the_run_continues(self):
        code, log = self.run_export({"a1": [message()]}, ids=["ff", "a1"])
        self.assertEqual(code, 1)
        self.assertEqual([(e["thread"], e["ok"]) for e in log], [("ff", False), ("a1", True)])

    def test_password_is_never_written(self):
        class Recorder(FakeImap):
            def login(self, user, password):
                return "OK", []

            def logout(self):
                return "BYE", []

        (self.root / "review.csv").write_text("move,thread\n,ta1\n", encoding="utf-8")
        config = self.root / "config.toml"
        config.write_text(
            f'host="h"\ndestination="{self.dest.as_posix()}"\n'
            f'review="{(self.root / "review.csv").as_posix()}"\nlog="{(self.root / "log.json").as_posix()}"\n',
            encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            code = gmail_backup.main(
                config, connect=lambda host: Recorder({"a1": [message()]}),
                ask=lambda prompt: "me@example.com", secret=lambda prompt: "s3cret pass")
        self.assertEqual(code, 0)
        written = b"".join(p.read_bytes() for p in self.root.rglob("*") if p.is_file())
        self.assertNotIn(b"s3cret", written + out.getvalue().encode())


class TrashTest(Workspace):
    def run_trash(self, threads, backed_up, unwanted=(), answers=("yes",), starred=(), cutoff=date(2024, 1, 1)):
        imap = FakeImap(threads)
        imap.starred = {str(int(t, 16)) for t in starred}
        replies = iter(answers)
        with redirect_stdout(io.StringIO()):
            gmail_backup.trash(
                gmail_backup.Mailbox(imap), list(backed_up), list(unwanted), self.root / "log.json",
                self.root / "trash.json", lambda prompt: next(replies), cutoff)
        log = json.loads((self.root / "trash.json").read_text(encoding="utf-8"))
        return imap, {e["thread"]: e["result"] for e in log}

    def test_trash_moves_verified_and_unwanted_threads(self):
        threads = {"a1": [message()], "b2": [message(subject="Other")]}
        self.run_export(threads, ids=["a1"])
        imap, log = self.run_trash(threads, ["a1"], unwanted=["b2"])
        self.assertEqual(imap.trashed, ["a1", "b2"])
        self.assertEqual(log, {"a1": "trashed", "b2": "trashed"})
        self.assertEqual(next(c for c in imap.calls if c[0] == "STORE")[2:], ("+X-GM-LABELS", "(\\Trash)"))
        self.assertNotIn("EXPUNGE", [c[0] for c in imap.calls])

    def test_unverified_backup_is_never_trashed(self):
        self.run_export({"a1": [message()]})
        grown = {"a1": [message(), message(body="A later reply")], "b2": [message()]}
        imap, log = self.run_trash(grown, ["a1", "b2"])
        self.assertEqual(imap.trashed, [])
        self.assertEqual(set(log.values()), {"kept: backup not verified"})

    def test_checking_and_moving_show_progress(self):
        out = io.StringIO()
        with redirect_stdout(out):
            gmail_backup.trash(
                gmail_backup.Mailbox(FakeImap({"b2": [message()]})), [], ["b2"], self.root / "log.json",
                self.root / "trash.json", lambda prompt: "yes", date(2024, 1, 1))
        self.assertIn("checking 1/1", out.getvalue())
        self.assertIn("Moving 1 threads", out.getvalue())
        self.assertIn("moving 1/1", out.getvalue())

    def test_nothing_is_trashed_without_yes(self):
        imap, _ = self.run_trash({"b2": [message()]}, [], unwanted=["b2"], answers=("y",))
        self.assertEqual(imap.trashed, [])
        self.assertNotIn(("select", '"[Gmail]/All Mail"', False), imap.calls)

    def test_protected_threads_need_a_second_yes(self):
        threads = {"a1": [message()], "b2": [message()]}
        imap, log = self.run_trash(threads, [], unwanted=["a1", "b2"], answers=("yes", "no"), starred=["a1"])
        self.assertEqual(imap.trashed, ["b2"])
        self.assertEqual(log["a1"], "kept: starred or recent")
        imap, _ = self.run_trash(threads, [], unwanted=["a1"], answers=("yes", "yes"), cutoff=date(2000, 1, 1))
        self.assertEqual(imap.trashed, ["a1"])


class SweepImap(FakeImap):
    def __init__(self, count):
        super().__init__({})
        self.count = count

    def uid(self, command, *args):
        self.calls.append((command, *args))
        if command == "SEARCH":
            return "OK", [" ".join(str(i + 1) for i in range(self.count)).encode()]
        if command == "FETCH":
            return "OK", [(b"header", b"Subject: A social update\r\nFrom: x@example.com\r\n\r\n")]
        return "OK", []


class RefusingImap(SweepImap):
    """Refuses any STORE naming more than `limit` messages, or any at all when limit is 0."""

    def __init__(self, count, limit):
        super().__init__(count)
        self.limit, self.moved = limit, []

    def uid(self, command, *args):
        if command != "STORE":
            return super().uid(command, *args)
        uids = args[0].split(b",")
        if len(uids) > self.limit:
            return "NO", [b"the server's reason"]
        self.moved += uids
        return "OK", []


class RefusedSweepTest(Workspace):
    def sweep(self, imap):
        with redirect_stdout(io.StringIO()):
            gmail_backup.sweep(
                gmail_backup.Mailbox(imap), "q", self.root / "sweep.json", lambda prompt: "yes", 4)

    def test_refused_batch_is_split(self):
        imap = RefusingImap(5, limit=2)
        self.sweep(imap)
        self.assertEqual(imap.moved, [b"1", b"2", b"3", b"4", b"5"])

    def test_refusal_stops_with_the_reason_and_is_logged(self):
        with self.assertRaisesRegex(RuntimeError, "the server's reason"):
            self.sweep(RefusingImap(5, limit=0))
        log = json.loads((self.root / "sweep.json").read_text(encoding="utf-8"))
        self.assertEqual(log, [{"query": "q", "matched": 5, "moved": 0}])


class SweepTest(Workspace):
    def run_sweep(self, answer, count=5, batch=2):
        imap, out = SweepImap(count), io.StringIO()
        with redirect_stdout(out):
            gmail_backup.sweep(
                gmail_backup.Mailbox(imap), "q", self.root / "sweep.json", lambda prompt: answer, batch)
        return imap, out.getvalue(), json.loads((self.root / "sweep.json").read_text(encoding="utf-8"))

    def test_sweep_needs_a_before_date(self):
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            gmail_backup.parse_args(["--sweep", "category:social"])
        self.assertEqual(gmail_backup.parse_args(["--sweep", "x", "--before", "2026-01-01"]).before, date(2026, 1, 1))

    def test_sweep_query_protects_starred_and_attachments(self):
        query = gmail_backup.sweep_query("category:social", date(2026, 1, 1), date(2020, 1, 1))
        self.assertEqual(
            query, "(category:social) before:2026/01/01 -is:starred -has:attachment after:2020/01/01")

    def test_sweep_shows_samples_and_needs_yes(self):
        imap, out, log = self.run_sweep("no")
        self.assertIn("5 messages match", out)
        self.assertIn("A social update", out)
        self.assertEqual([c for c in imap.calls if c[0] == "STORE"], [])
        self.assertEqual(log[0]["moved"], 0)

    def test_sweep_trashes_in_batches_and_logs(self):
        imap, out, log = self.run_sweep("yes")
        self.assertEqual([c[1] for c in imap.calls if c[0] == "STORE"], [b"1,2", b"3,4", b"5"])
        self.assertIn("moved 5/5", out)
        self.assertEqual(log, [{"query": "q", "matched": 5, "moved": 5}])


class SweepAllTest(Workspace):
    def test_sweep_all_asks_for_each_saved_sweep(self):
        class Signed(SweepImap):
            def login(self, user, password):
                return "OK", []

            def logout(self):
                return "BYE", []

        config = self.root / "config.toml"
        config.write_text(
            'host="h"\nsweep_log="sweep.json"\n'
            '[[sweeps]]\nsearch="label:junk"\nbefore=2026-01-01\n'
            '[[sweeps]]\nsearch="category:social"\nbefore=2026-01-01\n', encoding="utf-8")
        replies = iter(["me@example.com", "no", "yes"])
        imap = Signed(2)
        with redirect_stdout(io.StringIO()):
            gmail_backup.main(
                config, connect=lambda host: imap, ask=lambda prompt: next(replies),
                secret=lambda prompt: "pw", sweep_all=True)
        log = json.loads((self.root / "sweep.json").read_text(encoding="utf-8"))
        self.assertEqual([entry["moved"] for entry in log], [0, 2])
        self.assertIn("label:junk", log[0]["query"])


class FindImap(FakeImap):
    """Three matching messages in two threads."""

    def uid(self, command, *args):
        self.calls.append((command, *args))
        if command == "SEARCH":
            return "OK", [b"1 2 3"]
        thread = {b"1": 161, b"2": 161, b"3": 178}[args[0]]
        header = b"Date: Tue, 07 Jan 2014 10:05:00 -0500\r\nFrom: a@example.com\r\nSubject: =1+1\r\n\r\n"
        return "OK", [(b"1 (X-GM-THRID %d UID 1 BODY[HEADER] {9}" % thread, header), b")"]


class FindTest(Workspace):
    def find(self):
        imap = FindImap({})
        with redirect_stdout(io.StringIO()):
            gmail_backup.find(gmail_backup.Mailbox(imap), "q", self.root / "review.csv")
        return imap, (self.root / "review.csv").read_text(encoding="utf-8-sig").splitlines()

    def test_find_writes_one_row_per_thread(self):
        imap, rows = self.find()
        self.assertEqual(rows[0], "move,thread,date,from,subject")
        self.assertEqual([row.split(",")[1] for row in rows[1:]], ["ta1", "tb2"])
        self.assertNotIn(("select", '"[Gmail]/All Mail"', False), imap.calls)

    def test_email_text_cannot_become_a_formula(self):
        _, rows = self.find()
        self.assertTrue(rows[1].endswith(",'=1+1"))

    def test_find_never_overwrites_a_review(self):
        (self.root / "review.csv").write_text("mine", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            self.find()
        self.assertEqual((self.root / "review.csv").read_text(encoding="utf-8"), "mine")

    def test_review_marks_split_the_threads(self):
        path = self.root / "review.csv"
        path.write_text("move,thread\n,ta1\nN ,tb2\ny,tc3\n", encoding="utf-8-sig")
        self.assertEqual(gmail_backup.read_review(path), (["a1", "c3"], ["b2"]))

    def test_unknown_mark_stops_the_run(self):
        path = self.root / "review.csv"
        path.write_text("move,thread\nmaybe,ta1\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "maybe"):
            gmail_backup.read_review(path)


if __name__ == "__main__":
    unittest.main()
