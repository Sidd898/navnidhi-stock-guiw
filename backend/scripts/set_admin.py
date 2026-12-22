"""Set the admin sign-in (ADMIN_USERNAME / ADMIN_PASSWORD) in the project's .env file.

    python backend/scripts/set_admin.py              # asks for username and password
    python backend/scripts/set_admin.py --if-missing # only asks when ADMIN_PASSWORD is empty (used by setup)

The running app picks the change up by itself (no restart needed).
"""
from __future__ import annotations

import getpass
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import envfile  # noqa: E402

MIN = 8


def ok_password(pw: str, user: str) -> str | None:
    if len(pw) < MIN:
        return f"use at least {MIN} characters"
    if not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
        return "use letters and numbers"
    if pw.lower() == user.lower():
        return "the password cannot be the username"
    return None


def main() -> int:
    path = envfile.env_path()
    if "--if-missing" in sys.argv and envfile.get("ADMIN_USERNAME") and envfile.get("ADMIN_PASSWORD"):
        print(f"  Admin sign-in already set in {path} (user: {envfile.get('ADMIN_USERNAME')}).")
        return 0
    if not sys.stdin.isatty():
        print(f"  Set ADMIN_USERNAME and ADMIN_PASSWORD in {path} before signing in.")
        return 0
    print("\n  Admin sign-in for Navnidhi Stock Management")
    print("  -------------------------------------------")
    current = envfile.get("ADMIN_USERNAME") or "admin"
    while True:
        user = input(f"  Admin username [{current}]: ").strip() or current
        if re.fullmatch(r"[A-Za-z0-9._-]{3,40}", user):
            break
        print("    3-40 characters: letters, digits, '.', '_' or '-'")
    while True:
        pw = getpass.getpass(f"  Admin password (min {MIN}, letters + numbers; typing is hidden): ")
        problem = ok_password(pw, user)
        if problem:
            print(f"    {problem}")
            continue
        if getpass.getpass("  Type the password again: ") != pw:
            print("    the two passwords do not match")
            continue
        break
    envfile.update({"ADMIN_USERNAME": user, "ADMIN_PASSWORD": pw})
    print(f"  Saved to {path}. Sign in as '{user}'.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
