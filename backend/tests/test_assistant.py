"""Intent-routing regression for Navnidhi Assist.  Run from backend/:  python3 -m tests.test_assistant
(needs the 2026-11-14 snapshot and the default intents)."""
from app import assistant

D = "2026-11-14"
CASES = {
    "show me dispatch of coil no l478": "coil_dispatch", "dispatch of ng 1417": "coil_dispatch", "dispatch of 478": "coil_dispatch",
    "where is coil L-591": "coil_overview", "XY260700101257-02-01": "coil_overview", "history of ng1417": "coil_history",
    "coil 4654 history": "coil_history", "processing of l 591": "coil_processing", "fg of NG-1417": "coil_fg",
    "what is wrong with nexus 45": "coil_issues", "nexus stock": "total_stock", "total stock": "total_stock",
    "market stock": "total_stock", "wip of llabdhi": "wip_total", "total wip": "wip_total", "which customer has most fg": "fg_total",
    "raw material stock": "rm_total", "scrap of NG": "scrap_total", "what is our yield": "scrap_total",
    "dispatch last month": "dispatch_period", "show dispatch of NG in october": "dispatch_period",
    "kingston dispatch last month": "dispatch_period", "inward this month": "inward_period",
    "coils received last 30 days": "inward_period", "old stock": "aging_stock", "fg older than 30 days": "aging_stock",
    "fg pending dispatch": "fg_pending", "pending fg of UB": "fg_pending", "what is running on the line": "wip_lines",
    "today's plan": "todays_plan", "show critical issues": "issues_summary", "issues of bhulni": "issues_summary",
    "reconciliation status": "health", "market summary": "market_overview", "show kingston": "market_party",
    "navratan": "market_party", "dormant parties": "market_dormant", "new parties": "market_new", "top 5 parties": "market_top",
    "parties holding stock": "market_holding", "which files are loaded": "snapshot_info", "help": "help", "hi": "greeting",
    "bhulni summary": "customer_overview", "ng summary": "customer_overview",
}
FOLLOW_UPS = [("dispatch of l478", "coil_dispatch"), ("history of it", "coil_history"), ("and its fg", "coil_fg"),
              ("issues of it", "coil_issues"), ("what about ng 1417", "coil_overview"), ("processing", "coil_processing")]


def run():
    bad = 0
    for q, want in CASES.items():
        got = (assistant.ask(q, D, log=False).get("intent") or {}).get("id")
        if got != want:
            bad += 1
            print(f"MISS  {q!r}: got {got}, want {want}")
    ctx = {}
    for q, want in FOLLOW_UPS:
        r = assistant.ask(q, D, ctx, log=False)
        ctx = r.get("context") or ctx
        got = (r.get("intent") or {}).get("id")
        if got != want:
            bad += 1
            print(f"MISS  follow-up {q!r}: got {got}, want {want}")
    total = len(CASES) + len(FOLLOW_UPS)
    print(f"{total - bad}/{total} routed correctly")
    return bad == 0


if __name__ == "__main__":
    raise SystemExit(0 if run() else 1)
