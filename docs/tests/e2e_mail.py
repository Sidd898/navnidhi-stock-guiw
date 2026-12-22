"""UI test of the Gmail-style Email page against a local test mailbox.

Run the app with a test .env (NAVNIDHI_ENV_FILE) that points at a local IMAP/SMTP server, then:
    python3 docs/tests/e2e_mail.py http://127.0.0.1:8001
Nothing is sent to the internet.
"""
import os
import sys
import time

from playwright.sync_api import sync_playwright

LABEL = f"QA {int(time.time()) % 100000}"  # fresh label every run, so the test can be repeated
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8001"
SHOTS = "/tmp/shots"
os.makedirs(SHOTS, exist_ok=True)
errors, ok = [], []


def check(cond, msg):
    (ok if cond else errors).append(msg)
    print(("PASS " if cond else "FAIL ") + msg, flush=True)


def rows(pg):
    return pg.locator("[data-testid=mail-row]")


with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1500, "height": 900}, timezone_id="Asia/Kolkata")
    pg.on("pageerror", lambda e: errors.append(f"JS error: {e}"))
    pg.on("dialog", lambda d: d.accept())
    pg.goto(BASE + "/")
    time.sleep(5)
    if pg.locator("[data-testid=choose-jobwork]").count():
        pg.click("[data-testid=choose-jobwork]")
        time.sleep(3)
    pg.goto(BASE + "/mail")
    time.sleep(5)
    if pg.locator("div.fixed.inset-0.z-\\[70\\]").count():
        pg.keyboard.press("Escape")
        time.sleep(1)
    check(pg.locator("[data-testid=gmail]").count() == 1, "Gmail layout shown")
    n = rows(pg).count()
    check(n >= 5, f"inbox rows listed ({n})")
    check(pg.locator("[data-testid=mail-nav-inbox]").count() == 1 and pg.locator("[data-testid=mail-nav-cat-plan]").count() == 1, "sidebar with boxes + smart folders")
    check("WO NSL-1333" in pg.inner_text("[data-testid=mail-list]"), "brain headline chip in the list")
    pg.screenshot(path=f"{SHOTS}/m1_inbox.png")

    # open the work order mail -> brain panel + blocked picture banner
    rows(pg).filter(has_text="NSL-1333").first.click()
    time.sleep(3)
    check(pg.locator("[data-testid=mail-reader]").count() == 1, "reader opened")
    brain = pg.locator("[data-testid=mail-brain]")
    check(brain.count() == 1 and "NSL-1333" in brain.inner_text(), "brain panel with work order")
    check(pg.locator("[data-testid=mail-images-blocked]").count() == 1, "remote picture blocked (ask)")
    pg.screenshot(path=f"{SHOTS}/m2_reader.png")
    star = pg.locator("[data-testid=reader-star]")
    if star.get_attribute("title") == "Remove star":  # starred by an earlier run: unstar first
        star.click()
        time.sleep(1.5)
    star.click()
    time.sleep(1.5)
    check(star.get_attribute("title") == "Remove star", "star from the reader")
    brain.locator("button", has_text="NSL-1333").first.click()
    time.sleep(3)
    check("NSL-1333" in pg.input_value("[data-testid=mail-search]") and rows(pg).count() >= 1, "brain chip searches related mail")
    pg.screenshot(path=f"{SHOTS}/m3_search.png")
    pg.fill("[data-testid=mail-search]", "")
    pg.press("[data-testid=mail-search]", "Enter")
    time.sleep(3)
    pg.click("[data-testid=mail-nav-starred]")
    time.sleep(3)
    check("NSL-1333" in pg.inner_text("[data-testid=mail-list]"), "starred box shows the starred mail")
    pg.click("[data-testid=mail-nav-inbox]")
    time.sleep(3)

    # bulk select 2 quotations -> label -> archive -> undo
    before = rows(pg).count()
    q = rows(pg).filter(has_text="Quotation")
    q.nth(0).locator("[role=checkbox]").click()
    q.nth(1).locator("[role=checkbox]").click()
    time.sleep(0.5)
    check(pg.locator("[data-testid=mail-bulk-actions]").count() == 1, "bulk toolbar appears")
    pg.click("[data-testid=bulk-label]")
    time.sleep(0.5)
    pg.fill("[data-testid=mail-label-menu] input", LABEL)
    pg.keyboard.press("Enter")
    time.sleep(2)
    pg.screenshot(path=f"{SHOTS}/m4_labelled.png")
    check(LABEL in pg.inner_text("[data-testid=mail-list]"), "label added to selected rows")
    pg.keyboard.press("Escape")  # close any open menu
    time.sleep(0.5)
    q = rows(pg).filter(has_text="Quotation")
    q.nth(0).locator("[role=checkbox]").click()
    q.nth(1).locator("[role=checkbox]").click()
    time.sleep(0.3)
    pg.click("[data-testid=bulk-archive]")
    time.sleep(2)
    after = rows(pg).count()
    check(after == before - 2, f"archived 2 rows ({before} -> {after})")
    undo = pg.locator("button", has_text="Undo")
    check(undo.count() >= 1, "undo toast offered")
    if undo.count():
        undo.first.click()
        time.sleep(3)
        check(rows(pg).count() == before, "undo restored the rows")
    pg.click(f"[data-testid=mail-nav-label-{LABEL.replace(' ', '-')}]")
    time.sleep(3)
    check(rows(pg).count() == 2, "label folder lists 2 emails")
    pg.click("[data-testid=mail-nav-inbox]")
    time.sleep(3)

    # keyboard: j moves, x selects, Esc clears
    pg.keyboard.press("j")
    pg.keyboard.press("j")
    pg.keyboard.press("x")
    time.sleep(0.3)
    check(pg.locator("[data-testid=mail-bulk-actions]").count() == 1, "keyboard j/x selects a row")
    pg.keyboard.press("Escape")
    time.sleep(0.3)

    # compose -> draft autosave -> close -> drafts box -> discard
    pg.keyboard.press("c")
    time.sleep(1)
    check(pg.locator("[data-testid=mail-compose]").count() == 1, "c opens compose")
    pg.fill("[data-testid=compose-to]", "plan@ngindia.com")
    pg.fill("[data-testid=compose-subject]", "QA draft - please ignore")
    pg.fill("[data-testid=compose-body]", "Draft body from the UI test")
    time.sleep(4)
    check("Draft saved" in pg.inner_text("[data-testid=mail-compose]"), "draft autosaved")
    pg.keyboard.press("Escape")
    time.sleep(1.5)
    pg.click("[data-testid=mail-nav-drafts]")
    time.sleep(2)
    check("QA draft" in pg.inner_text("[data-testid=drafts-list]"), "draft listed in Drafts")
    pg.screenshot(path=f"{SHOTS}/m5_drafts.png")
    pg.locator("[data-testid=drafts-list] li", has_text="QA draft").first.click()
    time.sleep(2)
    pg.click("[data-testid=compose-discard]")
    time.sleep(2)
    check(pg.locator("[data-testid=drafts-list] li", has_text="QA draft").count() == 0, "draft discarded")

    # reply + send to the local test SMTP (nothing leaves the computer) with the undo-send period
    pg.click("[data-testid=mail-nav-inbox]")
    time.sleep(3)
    rows(pg).filter(has_text="NSL-1333").first.click()
    time.sleep(3)
    pg.click("[data-testid=reader-reply]")
    time.sleep(2)
    body = pg.input_value("[data-testid=compose-body]")
    check("plan@ngindia.com" in pg.input_value("[data-testid=compose-to]") and "Navnidhi" in body, "reply prefilled with sender + signature")
    pg.fill("[data-testid=compose-body]", "Received, will process today.\n\n" + body)
    pg.click("[data-testid=compose-send]")
    time.sleep(1)
    check(pg.locator("text=Sending…").count() >= 1, "undo-send toast shown")
    time.sleep(8)
    check(pg.locator("text=Message sent").count() >= 1, "message sent after the undo period")
    pg.screenshot(path=f"{SHOTS}/m6_sent.png")

    # delete from the reader -> Trash -> restore
    pg.click("[data-testid=reader-delete]")
    time.sleep(3)
    pg.click("[data-testid=mail-nav-trash]")
    time.sleep(3)
    check("NSL-1333" in pg.inner_text("[data-testid=mail-list]"), "deleted conversation is in Trash")
    check(pg.locator("[data-testid=mail-empty-box]").count() == 1, "Empty Trash now offered")
    r = rows(pg).filter(has_text="NSL-1333").first
    r.hover()
    time.sleep(0.3)
    r.locator("button[title=Restore]").click()
    time.sleep(3)
    pg.click("[data-testid=mail-nav-inbox]")
    time.sleep(3)
    check("NSL-1333" in pg.inner_text("[data-testid=mail-list]"), "restored to Inbox")

    # settings: page size 10 -> pagination
    pg.goto(BASE + "/mail/settings?tab=display")
    time.sleep(4)
    check(pg.locator("[data-testid=mail-settings-tabs]").count() == 1, "settings page opens")
    pg.select_option("[data-testid=pref-page_size]", "10")
    time.sleep(0.5)
    pg.screenshot(path=f"{SHOTS}/m7_settings.png")
    pg.click("[data-testid=mail-settings-save]")
    time.sleep(2)
    pg.goto(BASE + "/mail")
    time.sleep(5)
    rng = pg.inner_text("[data-testid=mail-range]")
    check(rng.startswith("1–10 of"), f"page size 10 applied ({rng})")
    pg.click("[data-testid=mail-next-page]")
    time.sleep(3)
    check(pg.inner_text("[data-testid=mail-range]").startswith("11–"), "next page works")
    pg.goto(BASE + "/mail/insights")
    time.sleep(5)
    check(pg.locator("[data-testid=insights-kpis]").count() == 1, "insights page renders")
    pg.screenshot(path=f"{SHOTS}/m8_insights.png", full_page=True)
    pg.goto(BASE + "/mail/settings?tab=display")
    time.sleep(4)
    pg.select_option("[data-testid=pref-page_size]", "50")
    pg.click("[data-testid=mail-settings-save]")
    time.sleep(2)
    b.close()

print(f"\n{len(ok)} passed, {len(errors)} failed")
for e in errors:
    print("  -", e)
sys.exit(1 if errors else 0)
