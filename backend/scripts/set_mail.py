"""Connect the company mailbox during Windows setup (or any time later).

    python backend/scripts/set_mail.py               # asks for the email address and the 16-letter App Password
    python backend/scripts/set_mail.py --if-missing  # only asks when no mailbox password is saved yet (used by setup)

The address and password are tested first (IMAP sign-in + SMTP sign-in, nothing is sent) and written to the
project's .env only when the sign-in works — so nobody has to type the password again inside the app.
The running app picks the change up by itself (no restart needed).
"""
from __future__ import annotations

import getpass
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import envfile  # noqa: E402
from app.mail import client, settings  # noqa: E402  (stdlib-only modules: no database needed)

LINE = "  " + "-" * 58


def ask(prompt: str, default: str = "") -> str:
    v = input(f"  {prompt}{f' [{default}]' if default else ''}: ").strip()
    return v or default


def yes(prompt: str, default=True) -> bool:
    v = input(f"  {prompt} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
    return default if not v else v.startswith("y")


def test(cfg: dict) -> tuple[bool, bool]:
    imap_ok = smtp_ok = False
    print("  Checking the mailbox (nothing is sent)...")
    try:
        with client.imap(cfg) as conn:
            typ, data = conn.select('"INBOX"', readonly=True)
            n = int((data or [b"0"])[0] or 0) if typ == "OK" else 0
        print(f"    [OK] Reading mail (IMAP) - signed in, {n} emails in the Inbox")
        imap_ok = True
    except client.MailError as exc:
        print(f"    [X]  Reading mail (IMAP) - {exc}")
    try:
        with client.smtp(cfg):
            pass
        print("    [OK] Sending mail (SMTP) - signed in")
        smtp_ok = True
    except client.MailError as exc:
        print(f"    [X]  Sending mail (SMTP) - {exc}")
    return imap_ok, smtp_ok


def main() -> int:
    path = envfile.env_path()
    cur = settings.load()
    if "--if-missing" in sys.argv and cur.get("password") and cur.get("address"):
        print(f"  Company email already connected ({cur['address']}). Change it any time with change_email_windows.bat")
        return 0
    if not sys.stdin.isatty():
        print("  Company email: connect it later from the app (Email -> Connect mailbox).")
        return 0
    print()
    print("  Company email (Gmail)")
    print(LINE)
    print("  The app reads and sends the company's email itself, so it needs the")
    print("  mailbox address and a Google *App Password* (16 letters, NOT the normal")
    print("  Gmail password). Make one at  https://myaccount.google.com/apppasswords")
    print("  (2-Step Verification must be on). Press Enter on the address to skip.")
    print(LINE)
    last = cur.get("address") or ""
    while True:
        address = ask("Email address", last)
        if not address:
            print("  Skipped - connect the mailbox later from the app (Email page).")
            return 0
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address):
            print("    That does not look like an email address, e.g. office@gmail.com")
            continue
        last = address
        provider = settings.guess_provider(address)
        if not address.lower().endswith(("@gmail.com", "@googlemail.com")):
            print("    Not a gmail.com address - treated as Google Workspace (company domain on Gmail).")
            if not yes("Is this mailbox on Gmail / Google Workspace?"):
                print("  Other providers: connect from the app (Email page -> choose the provider). Skipped here.")
                return 0
        pw = getpass.getpass("  App Password (16 letters, spaces allowed; typing is hidden): ")
        pw = re.sub(r"\s+", "", pw)
        if not pw:
            print("    No password typed.")
            continue
        if len(pw) != 16 or not pw.isalpha():
            print(f"    Note: you typed {len(pw)} characters - Google App Passwords are exactly 16 letters.")
            if not yes("Try it anyway?", default=False):
                continue
        cfg = settings.candidate(address, pw, provider)
        imap_ok, smtp_ok = test(cfg)
        if imap_ok:
            settings.save(cfg)
            print(f"  [OK] Mailbox connected and saved to {path}")
            if not smtp_ok:
                print("       Sending did not sign in - reading mail works; check again from the app (Email -> settings).")
            print("       Open the app -> Email: it downloads the mail by itself. No need to type the password again.")
            return 0
        print()
        print("  The sign-in did not work. Usual reasons:")
        print("   - the normal Gmail password was typed instead of a 16-letter App Password")
        print("   - a typing mistake in the App Password (make a new one if unsure)")
        print("   - no internet connection on this computer right now")
        choice = ask("Type R to try again, S to save it anyway, or press Enter to skip", "").lower()
        if choice.startswith("r"):
            continue
        if choice.startswith("s"):
            settings.save(cfg)
            print(f"  Saved to {path} without a working sign-in - fix it later from the app (Email page).")
            return 0
        print("  Skipped - connect the mailbox later from the app (Email page).")
        return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print("\n  Email setup skipped.")
        sys.exit(0)
