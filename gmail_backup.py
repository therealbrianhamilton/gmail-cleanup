"""Back up chosen Gmail threads (exact .eml, readable text, attachments) and clear old mail.

--find lists matching threads in a review file. With no option, the kept threads are saved;
that only reads (read-only mailbox, BODY.PEEK).
--trash moves reviewed threads to Gmail Trash, after checking the backup. It never expunges.
--sweep moves mail matching a Gmail search and date range to Trash, without a backup.
Usage: python gmail_backup.py [--find SEARCH | --trash | --sweep-all
       | --sweep SEARCH --before YYYY-MM-DD [--after YYYY-MM-DD]]
"""
import argparse
import csv
import email
import getpass
import hashlib
import html
import imaplib
import json
import re
import sys
import tomllib
from datetime import date, timedelta
from email import policy
from email.utils import parsedate_to_datetime
from pathlib import Path

SIGNATURE = re.compile(r"^(image\d{3}|Outlook-.*)\.(png|jpe?g|gif)$", re.IGNORECASE)


class Mailbox:
    """The few IMAP calls needed. Gmail's X-GM-THRID is the thread ID in decimal."""

    def __init__(self, imap):
        self.imap = imap
        self.open(readonly=True)

    def open(self, readonly):
        _, folders = self.imap.list()
        line = next((f for f in folders if b"\\All" in f), None)  # "All Mail" is localised
        if line is None:
            raise RuntimeError('turn on "Show in IMAP" for All Mail in Gmail\'s label settings')
        name = line.decode().rsplit(' "/" ', 1)[1]
        status, _ = self.imap.select(name, readonly=readonly)
        if status != "OK":
            raise RuntimeError(f"could not open {name}")

    def uids(self, thread_id):
        _, found = self.imap.uid("SEARCH", None, "X-GM-THRID", str(int(thread_id, 16)))
        return found[0].split()

    def search(self, query):
        """UIDs matching a Gmail search, written as in the Gmail search box."""
        quoted = '"' + query.replace("\\", "\\\\").replace('"', '\\"') + '"'
        status, found = self.imap.uid("SEARCH", None, "X-GM-RAW", quoted)
        if status != "OK":
            raise RuntimeError(f"search failed: {query}")
        return found[0].split()

    def listing(self, uid):
        """(thread ID, headers) for one message."""
        _, data = self.imap.uid("FETCH", uid, "(X-GM-THRID BODY.PEEK[HEADER.FIELDS (DATE FROM SUBJECT)])")
        described = b" ".join(part[0] if isinstance(part, tuple) else part for part in data)
        thread = int(re.search(rb"X-GM-THRID (\d+)", described)[1])
        return format(thread, "x"), email.message_from_bytes(data[0][1], policy=policy.default)

    def summary(self, uid):
        _, data = self.imap.uid("FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (DATE FROM SUBJECT)])")
        mail = email.message_from_bytes(data[0][1], policy=policy.default)
        return f"{message_date(mail)}  {str(mail['From'])[:30]:30}  {str(mail['Subject'])[:60]}"

    def trash_uids(self, uids):
        """Move messages to Trash, halving any batch the server refuses."""
        status, reply = self.imap.uid("STORE", b",".join(uids), "+X-GM-LABELS", "(\\Trash)")
        if status == "OK":
            return
        if len(uids) == 1:
            raise RuntimeError(f"Gmail refused to move a message to Trash: {reply}")
        middle = len(uids) // 2
        self.trash_uids(uids[:middle])
        self.trash_uids(uids[middle:])

    def is_protected(self, thread_id, cutoff):
        """Starred, or its newest message is later than the cutoff date."""
        newest, starred = date.min, False
        for uid in self.uids(thread_id):
            _, data = self.imap.uid("FETCH", uid, "(FLAGS INTERNALDATE)")
            stamp = imaplib.Internaldate2tuple(data[0])
            newest = max(newest, date(*stamp[:3]))
            starred = starred or b"\\Flagged" in imaplib.ParseFlags(data[0])
        return starred or newest > cutoff

    def trash(self, thread_id):
        for uid in self.uids(thread_id):
            status, _ = self.imap.uid("STORE", uid, "+X-GM-LABELS", "(\\Trash)")
            if status != "OK":
                raise RuntimeError(f"could not trash message {uid.decode()}")

    def thread(self, thread_id):
        messages = []
        for uid in self.uids(thread_id):
            status, data = self.imap.uid("FETCH", uid, "(BODY.PEEK[])")
            if status != "OK":
                raise RuntimeError(f"could not fetch message {uid.decode()}")
            messages.append(data[0][1])
        return messages


def clean(name, limit):
    """A file or folder name Windows accepts, keeping the extension."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    stem, dot, ext = name.rpartition(".")
    if dot and len(ext) <= 5:
        return f"{stem[: limit - len(ext) - 1].strip(' .')}.{ext}"
    return name[:limit].strip(" .") or "untitled"


def message_date(mail):
    try:
        return parsedate_to_datetime(str(mail["Date"])).date().isoformat()
    except (TypeError, ValueError):
        return "0000-00-00"


def folder_for(dest, thread_id, first):
    date = message_date(first)
    subject = str(first["Subject"] or "no subject").replace(".", " ")
    folder = dest / date[:4] / clean(f"{date} {subject}", 70)
    text = folder / "email.txt"
    if text.exists() and f"Thread: {thread_id}\n" not in text.read_text(encoding="utf-8"):
        folder = folder.with_name(f"{folder.name} {thread_id[-6:]}")
    return folder


def body_text(mail):
    part = mail.get_body(preferencelist=("plain", "html"))
    if part is None:
        return "(no text body)"
    try:
        text = part.get_content()
    except (LookupError, UnicodeError):  # unknown or broken charset in old mail
        text = part.get_payload(decode=True).decode("utf-8", "replace")
    if part.get_content_subtype() == "html":
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return text


def attachments(mail):
    for part in mail.walk():
        name = part.get_filename()
        if not name or SIGNATURE.match(name):
            continue
        if part.get_content_type() == "message/rfc822":
            yield name, part.get_payload(0).as_bytes()
        elif not part.is_multipart():
            yield name, part.get_payload(decode=True) or b""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save(folder, name, data):
    """Write data without ever replacing a different file; return the name used."""
    name = clean(name, 90)
    path, number = folder / name, 1
    while path.exists() and digest(path.read_bytes()) != digest(data):
        number += 1
        path = folder / f"{Path(name).stem} ({number}){Path(name).suffix}"
    if not path.exists():
        path.write_bytes(data)
        if digest(path.read_bytes()) != digest(data):
            raise OSError(f"verification failed: {path}")
    return path.name


def save_thread(dest, thread_id, raws):
    mails = [email.message_from_bytes(raw, policy=policy.default) for raw in raws]
    folder = folder_for(dest, thread_id, mails[0])
    folder.mkdir(parents=True, exist_ok=True)
    names, text = [], [f"Subject: {mails[0]['Subject']}", f"Thread: {thread_id}", ""]
    for number, (raw, mail) in enumerate(zip(raws, mails, strict=True), start=1):
        names.append(save(folder, f"message-{number:02}.eml", raw))
        files = [save(folder, name, data) for name, data in attachments(mail)]
        names += files
        text += ["=" * 70, f"Date: {mail['Date']}", f"From: {mail['From']}", f"To: {mail['To']}",
                 f"Attachments: {'; '.join(files) or 'none'}", "", body_text(mail), ""]
    # email.txt is generated by this script, so it is safe to replace.
    (folder / "email.txt").write_text("\n".join(text), encoding="utf-8", errors="replace")
    return folder, sorted(set(names))


def export(mailbox, thread_ids, dest, log_path):
    log = []
    for number, thread_id in enumerate(thread_ids, start=1):
        entry = {"thread": thread_id, "ok": False}
        try:
            raws = mailbox.thread(thread_id)
            if not raws:
                raise LookupError("not found (in Trash or Spam?)")
            folder, names = save_thread(dest, thread_id, raws)
            entry.update(ok=True, folder=str(folder), files=names)
        except Exception as error:  # noqa: BLE001 - one bad thread must not stop the run (EXPORT-7)
            entry["error"] = f"{type(error).__name__}: {error}"
        log.append(entry)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(json.dumps(log, indent=1), encoding="utf-8")
        print(f"{number}/{len(thread_ids)} {'saved' if entry['ok'] else 'FAILED ' + entry['error']}")
    failed = sum(not entry["ok"] for entry in log)
    print(f"Done: {len(log) - failed} saved, {failed} failed. Log: {log_path}")
    return 1 if failed else 0


def is_backed_up(folder, raws):
    """True only if every message and attachment is byte-identical to a saved file (TRASH-1)."""
    saved = {digest(p.read_bytes()) for p in folder.iterdir() if p.is_file()}
    wanted = [digest(raw) for raw in raws]
    for raw in raws:
        mail = email.message_from_bytes(raw, policy=policy.default)
        wanted += [digest(data) for _, data in attachments(mail)]
    return set(wanted) <= saved


def confirmed(ask, question):
    return ask(f"{question} Type yes: ").strip().lower() == "yes"


def check(mailbox, thread_id, needs_backup, folders, cutoff):
    """Return (verdict, protected): verdict is 'ready' or the reason to keep the thread."""
    raws = mailbox.thread(thread_id)
    if not raws:
        return "not found (already in Trash?)", False
    if needs_backup:
        folder = folders.get(thread_id)
        if not folder or not Path(folder).is_dir() or not is_backed_up(Path(folder), raws):
            return "backup not verified", False
    return "ready", mailbox.is_protected(thread_id, cutoff)


def trash(mailbox, backed_up, unwanted, export_log, log_path, ask, cutoff):
    folders = {}
    if export_log.exists():
        folders = {e["thread"]: e["folder"] for e in json.loads(export_log.read_text(encoding="utf-8")) if e["ok"]}
    log, ready, protected = [], [], []
    threads = [(t, True) for t in backed_up] + [(t, False) for t in unwanted]
    for number, (thread_id, needs_backup) in enumerate(threads, start=1):
        print(f"checking {number}/{len(threads)}", flush=True)
        try:
            verdict, is_protected = check(mailbox, thread_id, needs_backup, folders, cutoff)
        except Exception as error:  # noqa: BLE001 - a thread that cannot be checked is kept (TRASH-1)
            verdict, is_protected = f"{type(error).__name__}: {error}", False
        if verdict == "ready":
            (protected if is_protected else ready).append(thread_id)
        else:
            log.append({"thread": thread_id, "result": f"kept: {verdict}"})
    print(f"{len(ready) + len(protected)} threads can be trashed, {len(log)} will be kept, "
          f"of {len(backed_up)} backed up and {len(unwanted)} not wanted.")
    if ready + protected and confirmed(ask, "Move them to Gmail Trash?"):
        if protected:
            if confirmed(ask, f"{len(protected)} are starred or recent. Trash those too?"):
                ready += protected
            else:
                log += [{"thread": t, "result": "kept: starred or recent"} for t in protected]
        print(f"Moving {len(ready)} threads to Gmail Trash...", flush=True)
        mailbox.open(readonly=False)
        for number, thread_id in enumerate(ready, start=1):
            print(f"moving {number}/{len(ready)}", flush=True)
            try:
                mailbox.trash(thread_id)
                log.append({"thread": thread_id, "result": "trashed"})
            except Exception as error:  # noqa: BLE001 - report and carry on (TRASH-5)
                log.append({"thread": thread_id, "result": f"FAILED {error}"})
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(json.dumps(log, indent=1), encoding="utf-8")
    done = sum(e["result"] == "trashed" for e in log)
    print(f"Done: {done} moved to Trash. Log: {log_path}")
    return 1 if any(e["result"].startswith("FAILED") for e in log) else 0


def dated_query(search, before=None, after=None):
    query = f"({search})"
    query += f" before:{before:%Y/%m/%d}" if before else ""
    return query + (f" after:{after:%Y/%m/%d}" if after else "")


def sweep_query(search, before, after=None):
    query = f"{dated_query(search, before)} -is:starred -has:attachment"
    return query + (f" after:{after:%Y/%m/%d}" if after else "")


def cell(value):
    """Text from an email that a spreadsheet will not run as a formula."""
    text = " ".join(str(value or "").split())
    return f"'{text}" if text.startswith(("=", "+", "-", "@")) else text


def find(mailbox, query, path):
    if path.exists():
        raise FileExistsError(f"{path} already exists; rename or delete it first")
    uids, rows = mailbox.search(query), {}
    for number, uid in enumerate(uids, start=1):
        thread_id, mail = mailbox.listing(uid)
        # The "t" stops spreadsheets reading a hex ID as a number.
        rows.setdefault(thread_id, ["", f"t{thread_id}", message_date(mail), cell(mail["From"]),
                                    cell(mail["Subject"])])
        print(f"read {number}/{len(uids)}", flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", newline="", encoding="utf-8-sig") as out:
        csv.writer(out).writerows([["move", "thread", "date", "from", "subject"], *rows.values()])
    print(f"Done: {len(rows)} threads listed in {path}. Put n in the move column for any you do not want.")
    return 0


def read_review(path):
    """Return (threads to keep a copy of, threads not wanted)."""
    keep, unwanted = [], []
    # Spreadsheets may save in a local encoding; only the two ASCII columns matter here.
    with path.open(newline="", encoding="utf-8-sig", errors="replace") as source:
        for row in csv.DictReader(source):
            mark, thread_id = row["move"].strip().lower(), row["thread"].strip().removeprefix("t")
            if mark not in ("", "y", "yes", "n", "no"):
                raise ValueError(f"unknown mark {mark!r} in the move column of {path}")
            (unwanted if mark.startswith("n") else keep).append(thread_id)
    return keep, unwanted


def sweep(mailbox, query, log_path, ask, batch=500):
    uids = mailbox.search(query)
    print(f"{len(uids)} messages match: {query}")
    for uid in uids[:: max(1, len(uids) // 15)][:15]:  # a spread of samples, oldest to newest
        print("  " + mailbox.summary(uid))
    moved = 0
    try:
        if uids and confirmed(ask, f"Move all {len(uids)} to Gmail Trash?"):
            mailbox.open(readonly=False)
            for start in range(0, len(uids), batch):
                mailbox.trash_uids(uids[start : start + batch])
                moved += len(uids[start : start + batch])
                print(f"moved {moved}/{len(uids)}", flush=True)
    finally:
        log = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else []
        log.append({"query": query, "matched": len(uids), "moved": moved})
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"Done: {moved} moved to Trash. Log: {log_path}")
    return 0


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Back up, trash or sweep Gmail.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--find", metavar="SEARCH", help='list matching threads, e.g. "has:attachment larger:5M"')
    mode.add_argument("--trash", action="store_true", help="trash the reviewed threads")
    mode.add_argument("--sweep", metavar="SEARCH", help='Gmail search, e.g. "category:social"')
    mode.add_argument("--sweep-all", action="store_true", help="run every sweep saved in config.toml")
    parser.add_argument("--before", type=date.fromisoformat, help="only mail before this day")
    parser.add_argument("--after", type=date.fromisoformat, help="only mail on or after this day")
    args = parser.parse_args(argv)
    if args.sweep and not (args.sweep.strip() and args.before):
        parser.error("--sweep needs a search and --before")
    if not (args.sweep or args.find) and (args.before or args.after):
        parser.error("--before and --after only apply to --find and --sweep")
    return args


def main(config_path, connect=imaplib.IMAP4_SSL, ask=input, secret=getpass.getpass, do_trash=False,
         today=date.today, query=None, sweep_all=False, find_query=None):
    config = tomllib.loads(Path(config_path).read_text(encoding="utf-8"))
    base = Path(config_path).resolve().parent
    queries = [query] if query else []
    if sweep_all:
        queries = [sweep_query(saved["search"], saved["before"]) for saved in config["sweeps"]]
    keep, unwanted = [], []
    if not (queries or find_query):
        keep, unwanted = read_review(base / config["review"])
    address = ask("Gmail address: ").strip()
    password = secret("App password (hidden): ").replace(" ", "")
    imap = connect(config["host"])
    imap.login(address, password)
    try:
        mailbox = Mailbox(imap)
        if queries:
            for each in queries:
                sweep(mailbox, each, base / config["sweep_log"], ask)
            return 0
        if find_query:
            return find(mailbox, find_query, base / config["review"])
        destination = Path(config["destination"]).expanduser()
        if not do_trash:
            return export(mailbox, keep, destination, base / config["log"])
        cutoff = today() - timedelta(days=config["min_age_days"])
        return trash(mailbox, keep, unwanted, base / config["log"], base / config["trash_log"], ask, cutoff)
    finally:
        imap.logout()


if __name__ == "__main__":
    args = parse_args(sys.argv[1:])
    settings = Path(__file__).with_name("config.toml")
    if not settings.exists():
        sys.exit("Copy config.example.toml to config.toml first (see README.md).")
    sys.exit(main(settings, do_trash=args.trash, sweep_all=args.sweep_all,
                  query=sweep_query(args.sweep, args.before, args.after) if args.sweep else None,
                  find_query=dated_query(args.find, args.before, args.after) if args.find else None))
