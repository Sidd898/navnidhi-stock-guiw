"""Voice / chat navigation: "open RM entry", "आरएम एंट्री उघडा", "dispatch kholo"."""
from __future__ import annotations

import re

# route, label, admin only, words (English / Hindi / Marathi / Roman)
PAGES = [
    ("/rm/new", "RM entry", False, r"rm entry|new rm|raw material entry|inward entry|rm form|आरएम एंट्री|आर एम एंट्री|कच्चा माल एंट्री"),
    ("/rm", "RM register", False, r"rm register|rm list|raw material register|rm module|आरएम रजिस्टर|rm\b"),
    ("/fg", "FG entry", False, r"fg entry|finished goods|fg page|fg module|एफजी|fg\b"),
    ("/dispatch", "Dispatch", False, r"dispatch|despatch|invoice page|डिस्पॅच|डिस्पैच"),
    ("/work-orders", "Processing entry", False, r"processing entry|work order|wo upload|plan entry|प्रोसेसिंग एंट्री|वर्क ऑर्डर"),
    ("/processing", "Processing", False, r"processing|प्रोसेसिंग"),
    ("/coils", "Coil search", False, r"coil search|search coil|कॉइल सर्च"),
    ("/customers", "Customers", False, r"customers|customer list|ग्राहक"),
    ("/market", "Market job work", False, r"market|job work|मार्केट"),
    ("/reconciliation", "Reconciliation", False, r"reconciliation|recon|mismatch"),
    ("/uploads", "Data uploads", False, r"uploads?|upload files|data upload|अपलोड"),
    ("/sheets", "Workbook editor", False, r"workbook|excel editor|sheet editor|editor|एक्सेल"),
    ("/statement", "Customer statement", False, r"statement|स्टेटमेंट"),
    ("/sessions", "Work sessions", False, r"sessions?|work session|day session|end day|end of day|सेशन"),
    ("/assistant/me", "My assistant", False, r"my assistant|assistant settings|my memory|memory"),
    ("/history", "History", True, r"history|हिस्ट्री"),
    ("/admin/users", "Users", True, r"users|user management|यूजर|युजर"),
    ("/admin/customers", "Customer admin", True, r"customer admin|manage customers"),
    ("/admin/activity", "Team activity", True, r"team activity|activity|टीम"),
    ("/assistant/brain", "AI brain", True, r"ai brain|ai settings|brain"),
    ("/assistant/voice", "Voice & sounds", True, r"voice settings|voice & sounds|sounds|आवाज"),
    ("/assistant", "Assistant admin", True, r"assistant admin|intents"),
    ("/mail", "E-mail", True, r"mail|email|e-mail|inbox|मेल"),
    ("/", "Dashboard", False, r"dashboard|overview|home|डॅशबोर्ड|डैशबोर्ड|होम"),
]

_OPEN = re.compile(r"\b(open|go to|goto|show me the|take me to|navigate to|switch to|launch|bring up|kholo|khol do|ughda|ughad|jao|chalo|"
                   r"page)\b|उघडा|उघड|खोलो|खोल दो|चलो|जाओ|दाखवा पेज|पर जाओ|वर जा", re.I)


def match(text: str, user: dict) -> dict | None:
    t = text.strip()
    if not _OPEN.search(t):
        return None
    admin = user.get("role") == "admin"
    body = _OPEN.sub(" ", t)
    for to, lab, adm, words in PAGES:
        if adm and not admin:
            continue
        if re.search(rf"(?<![a-z])(?:{words})", body, re.I):
            return dict(to=to, label=lab)
    return None


def catalog(user: dict) -> list[dict]:
    admin = user.get("role") == "admin"
    return [dict(to=to, label=lab) for to, lab, adm, _ in PAGES if admin or not adm]
