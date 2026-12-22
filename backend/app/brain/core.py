"""The personal assistant's brain: one entry point for every typed or spoken message.

With an AI key set (Admin → AI brain): an operation in progress continues step by step; EVERY other message goes to the
AI model (agent.py — master prompt + tools that read the real data). The built-in engine answers only when the AI
cannot (no internet, rate limit reached …).
Without a key: memory commands → navigation → starting an operation → the built-in stock engine (intents).
"""
from __future__ import annotations

import copy
import re
from datetime import date, datetime

from fastapi import HTTPException

from .. import assistant, voice
from .. import auth as app_auth
from . import lang as L
from . import agent, llm, memory, nav, ops, scope

# ------------------------------------------------------------------ rule-based triggers
START = [
    ("reverse", re.compile(r"\b(reverse|undo|cancel|delete)\b.{0,30}\b(entry|invoice|dispatch|fg|rm)\b|(रिवर्स|रद्द).{0,20}(एंट्री|इनवॉइस)", re.I)),
    ("rm_entry", re.compile(
        r"(\b(rm|raw material|inward)\b|आरएम|आर एम|कच्चा माल|कच्चा माल).{0,40}(entry|enter|add|receive|received|inward|नोंद|एंट्री|डालो|टाका|करा|करो|kara|karo|dalo|taka|nond)"
        r"|\b(enter|add|receive|new|naya|navin)\s+(a\s+)?(new\s+)?(rm\s+)?coil\b(?!\s+search)|coil\s+(aaya|aayi|aali|ala|aala)|कॉइल\s+(आया|आली|आला)"
        r"|want to enter .{0,20}coil|(rm|आरएम)\s+(मध्ये|में|me|madhe)\s+(coil|कॉइल)", re.I)),
    ("fg_entry", re.compile(r"(\b(fg|finished goods)\b|एफजी).{0,30}(entry|enter|post|add|karo|kara|करो|करा|टाका|डालो|nond|नोंद)"
                            r"|\b(enter|post|add|do|make)\s+(the\s+|an?\s+)?fg\b", re.I)),
    ("dispatch", re.compile(r"\b(make|create|new|enter|post|do|add|prepare|book)\s+(a\s+|an\s+|the\s+)?(dispatch|despatch|invoice)\b"
                            r"|(\b(dispatch|despatch)\b|डिस्पॅच|डिस्पैच).{0,30}(karo|kara|करो|करा|करायचा|करना|karna|karaycha|entry|एंट्री|bana|बनाओ|banao)"
                            r"|i want to (dispatch|despatch)|^\s*(dispatch|despatch)\s+(coil|the coil)", re.I)),
    ("statement", re.compile(r"(download|send|give|make|generate|create|prepare|बनाओ|द्या|दो|banao|pdf|excel).{0,30}(statement|स्टेटमेंट)"
                             r"|(statement|स्टेटमेंट).{0,30}(pdf|excel|download|बनाओ|द्या)", re.I)),
    ("create_user", re.compile(r"\b(create|add|new|make)\s+(a\s+)?(new\s+)?user\b|नया यूज़र|नया यूजर|नवीन युजर|नवीन यूजर", re.I)),
    ("end_day", re.compile(r"\bend (the |my )?day\b|\bend of (the )?day\b|\bday end\b|\bclose (the |my )?day\b|दिवस संपला|दिन खत्म|दिवस संपव", re.I)),
]
CANCEL = re.compile(r"^\s*(cancel|abort|stop|stop it|forget it|leave it|never ?mind|radd|cancel karo|cancel kara|band karo|रद्द|रद्द करा|रद्द करो|"
                    r"कॅन्सल|कैंसल|रहने दो|राहू द्या|बंद करो|nako re)\b", re.I)
REMEMBER = re.compile(r"^\s*(please\s+)?(remember|note down|keep in mind|yaad rakh\w*|याद रख\w*|लक्षात ठेव\w*)\s*(that|this|:|की|कि)?\s*(.+)$", re.I)
REMEMBER_END = re.compile(r"^(.+?)\s*(,|-)?\s*(remember (this|that|it)|हे लक्षात ठेवा|लक्षात ठेवा|याद रखना|याद रखो|yaad rakhna|lakshat theva)\s*[.!]*$", re.I)
REMIND = re.compile(r"^\s*(remind me to|reminder:?|mujhe yaad dila\w* (ki)?|मला आठवण करून द्या की?|मुझे याद दिलाना कि?)\s*(.+)$", re.I)
FORGET = re.compile(r"^\s*(forget|bhool jao|भूल जाओ|विसरून जा|विसर)\s*(about|that|ki|की)?\s*(.*)$", re.I)
WHAT_MEM = re.compile(r"what do you (remember|know) about me|what have you learn\w*|what you know about me|मेरे बारे में क्या|माझ्याबद्दल काय|my memory", re.I)
QUESTION = re.compile(r"\?|\b(how many|how much|what|which|show|list|why|when|where|who|kitn[ae]|kiti|kya|kaun|kon|dikhao|dakhva|batao|sanga)\b|"
                      r"कितन|किती|क्या|कौन|कोण|दाखवा|दिखाओ|बताओ|सांगा", re.I)
GENERAL = re.compile(r"\b(python|javascript|code|program|script|function|sql|excel formula|write (a|an|me)|essay|letter|email to|poem|translate|"
                     r"explain|what is|who is|how to|why does|calculate|formula|recipe|weather|news)\b", re.I)


_FENCE = re.compile(r"```([\w+#.-]*)[ \t]*\n?(.*?)```", re.S)


def _split_code(answer: str) -> tuple[str, list[dict]]:
    """Fenced code in an AI answer becomes its own copyable block; the text keeps a short pointer."""
    code = []

    def take(m):
        code.append(dict(type="code", lang=(m.group(1) or "").lower(), text=m.group(2).rstrip()))
        return "\n"
    text = _FENCE.sub(take, answer or "")
    return re.sub(r"\n{3,}", "\n\n", text).strip(), code


def _resp(answer: str, *, lang: str = "en", blocks=None, suggestions=None, context=None, actions=None, expect=False,
          intent=None, source="rules", speech: str | None = None, matched=True) -> dict:
    if "```" in (answer or ""):
        answer, code = _split_code(answer)
        blocks = code + list(blocks or [])
        if speech is None:
            speech = voice.speech_text(answer) if answer else ""
        if not answer:
            answer = {"hi": "यह रहा:", "mr": "हे घ्या:"}.get(lang, "Here you go:")
    return dict(answer=answer, speech=speech if speech is not None else voice.speech_text(answer), lang=lang, blocks=blocks or [],
                suggestions=suggestions or [], context=context or {}, actions=actions or [], expect_reply=expect,
                intent=intent, source=source, matched=matched)


# ------------------------------------------------------------------ key figures for the AI brain
def key_figures(d: str) -> str:
    try:
        from .. import engine
        s = engine.get_snapshot(d)
        t = s["totals"]
        cust = ", ".join(f"{c['name']} {c['kpi']['stock']:.3f}" for c in sorted(s["customers"], key=lambda c: -c["kpi"]["stock"]))
        return (f"Snapshot {d}: stock in hand {t['stock']:.3f} MT (RM {t['rm']:.3f}, WIP {t['wip']:.3f}, FG {t['fg']:.3f}), "
                f"{t['open_coils']} open coils, scrap {t['scrap']:.3f} MT. Stock by customer (MT): {cust}.")
    except Exception:  # noqa: BLE001
        return ""


def _examples() -> str:
    ex = []
    for it in assistant._compiled_intents()[:40]:
        e = next((x for x in it["examples"] if "{" not in x), it["examples"][0] if it["examples"] else "")
        if e:
            ex.append(e.replace("{coil}", "L-478").replace("{customer}", "NG").replace("{party}", "Kingston Alloys")
                      .replace("{period}", "last month").replace("{number}", "90").replace("{grade}", "304").replace("{severity}", "critical"))
    return "; ".join(ex[:30])


def system_prompt(user: dict, d: str, page: str, s: dict) -> str:
    uid = user["id"]
    facts = memory.facts(uid, 40) if s.get("learn", True) else []
    name = assistant._name()
    allowed_ops = [k for k, v in ops.PERM.items() if app_auth.can(user, v) and s["operations"].get(ops.SETTING[k], True)]
    customers = ", ".join(c["code"] for c in ops._customers())
    schemas = "\n".join(f"  - {k}: {ops.SCHEMA[k].format(customers=customers)}" for k in allowed_ops)
    pages = "; ".join(f"{p['to']} = {p['label']}" for p in nav.catalog(user))
    general = f"Requests outside Navnidhi work are NOT answered: reply only with \"{scope.refusal(llm.language(s))}\""
    mem = "\n".join(f"  - {f['text']}" for f in facts) or "  (nothing yet)"
    return f"""You are {name}, the personal assistant of {user.get('full_name') or user['username']} (username {user['username']}, role {user['role']}) at Navnidhi Steels LLP — a stainless-steel coil processing company (slitting, cut-to-length, job work) in Maharashtra, India. Today is {date.today():%A %d %B %Y}, time {datetime.now():%H:%M}.
The app tracks customer raw-material (RM) coils, processing (WIP), finished goods (FG), dispatch invoices and scrap. Weights are metric tons (MT, 3 decimals), sizes in mm.

LANGUAGE: {agent.lang_rule(s)} Keep coil numbers, invoice numbers, units and all figures exactly as they are. Be warm, short and practical; address them by first name now and then.

WHAT YOU REMEMBER ABOUT THIS PERSON:
{mem}
WORK PROFILE (learned from their activity): {memory.profile_text(uid)}
CURRENT PAGE: {page or '/'}
{key_figures(d) if s.get('share_figures', True) else ''}

Return ONLY one JSON object:
{{"kind": "data"|"op"|"nav"|"chat", "lang": "en"|"hi"|"mr",
  "query_en": "data: the question as a short English query for the stock engine",
  "op": "op: one of {', '.join(allowed_ops + ['end_day'])}",
  "slots": {{"op: details already given, using the field names below"}},
  "to": "nav: one route",
  "answer": "chat: the complete answer in markdown, in {llm.LANGUAGES[llm.language(s)]}",
  "remember": ["lasting facts / preferences about the person worth remembering (in English) — usually empty"]}}

kind=data → ANY question about stock, coils, customers, dispatch, inward, aging, WIP, FG, scrap, processing plans, market parties, reconciliation or reports. NEVER invent figures — the stock engine answers with real data. Examples it understands: {_examples()}.
kind=op → the person wants to DO one of these (only these are allowed for them). Fields:
{schemas or '  (none)'}
  - end_day: no fields (end of day: download files and sign out)
kind=nav → open a page. Routes: {pages}.
kind=chat → greetings, small talk, questions about you, and: {general}
"remember" → only stable facts they tell you or clearly show (preferred language, the customers they handle, their duties, how they like answers). Never store passwords or one-off questions."""


def _ai_route(q: str, d: str, context: dict, user: dict, page: str, s: dict, lang: str) -> dict:
    msgs = memory.recent_turns(user["id"], 10) if s.get("learn", True) else []
    if msgs and msgs[-1]["role"] == "user" and msgs[-1]["content"] == q:
        msgs = msgs[:-1]
    msgs = [m for m in msgs if m["content"].strip()] + [dict(role="user", content=q)]
    while msgs and msgs[0]["role"] != "user":
        msgs = msgs[1:]
    plan = llm.chat_json(system_prompt(user, d, page, s), msgs, s=s)
    for f in plan.get("remember") or []:
        if s.get("learn", True) and not s.get("_test") and memory.prefs(user["id"]).get("learn") is not False and isinstance(f, str) and 4 < len(f) < 300:
            memory.remember(user["id"], f, source="learned")
    return plan


def _translate(text: str, lang: str, s: dict) -> str:
    if lang == "en" or not text:
        return text
    tgt = {"hi": "Hindi", "mr": "Marathi"}[lang]
    try:
        out = llm.chat(f"Translate the user's text into natural, simple {tgt} (Devanagari). Keep numbers, coil numbers, invoice numbers, "
                       "units (MT, mm), markdown formatting and links exactly unchanged. Return only the translation.",
                       [dict(role="user", content=text)], s=s, max_tokens=1200)
        return out.strip() or text
    except llm.LLMError:
        return text


# ------------------------------------------------------------------ operations
def _op_block(op: dict, pv: dict | None = None, *, stage: str, ask: str | None = None, done: dict | None = None) -> dict:
    lang = op["lang"]
    if pv:
        fields = [dict(label=a, value=b) for a, b in pv["fields"]]
    else:
        fields = []
        for k, v in op["slots"].items():
            if k in ("qty", "nos", "rows", "coil_id") or v in (None, "", {}):
                continue
            if isinstance(v, dict):
                v = v.get("label") or v
            if isinstance(v, float) and k != "net_wt":
                v = f"{v:g}"
            if k in ("recv_date", "process_date", "dispatch_date") and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v)):
                v = date.fromisoformat(v).strftime("%d.%m.%Y")
            fields.append(dict(label=ops.label(k, lang), value=f"{ops.r3(v)} MT" if k == "net_wt" else str(v)))
        if op["id"] == "fg_entry" and op["extra"].get("lines"):
            qty = op["slots"].get("qty") or {}
            pv = dict(table=dict(head=["#", "Size", "Planned", "Actual"], rows=[[str(i), f"{ln['width']} × {ln['length']}", ops.r3(ln["wip"]),
                                                                                ops.r3(qty[str(ln["row"])]) if str(ln["row"]) in qty else "…"]
                                                                               for i, ln in enumerate(op["extra"]["lines"], 1)]))
        if op["id"] == "dispatch" and op["slots"].get("rows"):
            fields.append(dict(label=ops.label("coils", lang), value=f"{len(op['slots']['rows'])} FG row(s) selected"))
    return dict(type="op", op=op["id"], title=ops.title(op["id"], lang), stage=stage, fields=fields, ask=ask,
                warnings=(pv or {}).get("warnings", []), errors=list(((pv or {}).get("errors") or {}).values()),
                info=(pv or {}).get("info", []), table=(pv or {}).get("table"), confirm=stage == "confirm",
                done=done)


def _advance(op: dict, user: dict, base_ctx: dict, prefix: str = "") -> dict:
    """Ask for the next missing detail, or show the preview and ask for confirmation."""
    lang = op["lang"]
    spec = ops.OPS[op["id"]]
    key, optional, examples = spec["missing"](op)
    if key:
        op["asked"] = key
        op["stage"] = "fill"
        q = op["extra"].pop("ask_label", None) if key.startswith("line:") else None
        q = q or ops.ask_text(op, key, lang, optional=optional, examples=examples if key in ("customer", "party", "kind", "coils", "coil") else None)
        blocks = [_op_block(op, stage="fill", ask=q)]
        if examples:
            blocks.append(ops.chips(examples + (["skip"] if optional else [])))
        return _resp((prefix + " " if prefix else "") + q, lang=lang, blocks=blocks, context=dict(base_ctx, op=op), expect=True,
                     intent=dict(id=op["id"], name=ops.title(op["id"], "en"), action="operation"))
    if op["id"] == "statement":
        return _finish_statement(op, user, base_ctx)
    pv = spec["preview"](op, user)
    if not pv["ok"]:
        errs = pv["errors"]
        fld = next((k for k in errs if k in ops.LABELS), None)
        msg = next(iter(errs.values()))
        if fld:
            op["slots"].pop(fld, None)
            op["asked"] = fld
        op["stage"] = "fill"
        text = L.phrase(lang, "fix", msg=msg)
        return _resp(text, lang=lang, blocks=[_op_block(op, pv, stage="fill", ask=text)], context=dict(base_ctx, op=op), expect=True,
                     intent=dict(id=op["id"], name=ops.title(op["id"], "en"), action="operation"))
    op["stage"] = "confirm"
    op["asked"] = None
    text = L.phrase(lang, "confirm_reverse" if op["id"] == "reverse" else "confirm")
    if pv["warnings"] and op["id"] != "reverse":
        text = ("Please check the warning. " if lang == "en" else "") + text
    yes = "Yes, reverse" if op["id"] == "reverse" else "Yes, save"
    return _resp(text, lang=lang, blocks=[_op_block(op, pv, stage="confirm", ask=text), ops.chips([yes, "Cancel"])],
                 context=dict(base_ctx, op=op), expect=True, intent=dict(id=op["id"], name=ops.title(op["id"], "en"), action="operation"))


def _finish_statement(op: dict, user: dict, base_ctx: dict) -> dict:
    s = op["slots"]
    fmt = s.get("format", "pdf")
    from urllib.parse import urlencode
    path = "/api/statement/download?" + urlencode(dict(customer=s["customer"], format=fmt, source="assistant"))
    lang = op["lang"]
    text = {"en": f"Here is the **{s['customer']}** stock statement ({fmt.upper().replace('XLSX', 'Excel')}). The download has started.",
            "hi": f"**{s['customer']}** का स्टॉक स्टेटमेंट ({fmt.upper().replace('XLSX', 'Excel')}) डाउनलोड हो रहा है।",
            "mr": f"**{s['customer']}** चे स्टॉक स्टेटमेंट ({fmt.upper().replace('XLSX', 'Excel')}) डाउनलोड होत आहे."}[lang if lang in ("hi", "mr") else "en"]
    return _resp(text, lang=lang, blocks=[dict(type="download", title="Stock statement", items=[dict(url=path, label=f"{s['customer']} statement", format=fmt,
                                                                                 filename=f"{s['customer']}_statement.{fmt}")],
                                  link=dict(label="Choose sections & preview", href=f"/statement?customer={s['customer']}"))],
                 actions=[dict(type="download", path=path)], context=base_ctx, intent=dict(id="statement", name="Customer statement", action="operation"),
                 suggestions=["Open Customer statement page" if lang == "en" else "open statement"])


def start_op(op_id: str, q: str, user: dict, lang: str, base_ctx: dict, s: dict, ai_slots: dict | None = None) -> dict:
    if op_id == "end_day":
        text = {"en": "To end your day, open **Work sessions** → *End day*: it downloads all your files and signs you out.",
                "hi": "दिन खत्म करने के लिए **Work sessions** → *End day* खोलिए: सारी फाइलें डाउनलोड होंगी और आप साइन आउट हो जाएंगे।",
                "mr": "दिवस संपवण्यासाठी **Work sessions** → *End day* उघडा: सर्व फाइल्स डाउनलोड होतील आणि तुम्ही साइन आउट व्हाल."}[lang if lang in ("hi", "mr") else "en"]
        return _resp(text, lang=lang, actions=[dict(type="navigate", to="/sessions")], context=base_ctx,
                     intent=dict(id="end_day", name="End of day", action="navigate"))
    if not s["operations"].get(ops.SETTING[op_id], True) or not app_auth.can(user, ops.PERM[op_id]):
        text = {"en": "That isn't available on your account.", "hi": "यह आपके खाते में उपलब्ध नहीं है।",
                "mr": "हे तुमच्या खात्यात उपलब्ध नाही."}[lang if lang in ("hi", "mr") else "en"]
        return _resp(text, lang=lang, context=base_ctx)
    op = ops.new_state(op_id, lang)
    op["extra"]["uid"] = user["id"]
    if ai_slots:
        bits = ops.apply_ai_slots(op, ai_slots)
        if bits:
            q = q + " " + bits
    got = ops.OPS[op_id]["parse"](op, q)
    op["slots"].update(got)
    hello = {"en": f"Sure — {ops.title(op_id, 'en')}.", "hi": f"ठीक है — {ops.title(op_id, 'hi')}।", "mr": f"ठीक आहे — {ops.title(op_id, 'mr')}."}[lang if lang in ("hi", "mr") else "en"]
    return _advance(op, user, base_ctx, prefix=hello)


def continue_op(op: dict, q: str, user: dict, d: str, base_ctx: dict, s: dict, ai: bool, page: str) -> dict:
    lang = llm.language(s)
    op["lang"] = lang
    spec = ops.OPS[op["id"]]
    if CANCEL.match(q) or (op["stage"] == "confirm" and L.is_no(q) and re.search(r"cancel|रद्द|नको", q, re.I)):
        return _resp(L.phrase(lang, "cancelled"), lang=lang, blocks=[_op_block(op, stage="cancelled")], context=base_ctx,
                     intent=dict(id=op["id"], name=ops.title(op["id"], "en"), action="operation"))
    if op["stage"] == "confirm" and L.is_yes(q):
        pv = spec["preview"](op, user)
        if not pv["ok"]:
            return _advance(op, user, base_ctx)
        try:
            done = spec["commit"](op, user, pv)
        except HTTPException as e:
            det = e.detail if isinstance(e.detail, str) else (e.detail or {}).get("message") or str(e.detail)
            text = L.phrase(lang, "fix", msg=det)
            return _resp(text, lang=lang, blocks=[_op_block(op, pv, stage="confirm", ask=text)], context=dict(base_ctx, op=op), expect=True)
        text = (L.phrase(lang, "saved") + " " + done["text"]) if lang != "en" else done["text"]
        blk = _op_block(op, pv, stage="saved", done=dict(text=done["text"], link=done.get("link")))
        return _resp(text, lang=lang, blocks=[blk], context=base_ctx, speech=done.get("speech"),
                     intent=dict(id=op["id"], name=ops.title(op["id"], "en"), action="operation"),
                     suggestions={"rm_entry": ["enter another coil in RM", "open RM register"], "fg_entry": ["enter FG for another coil", "fg pending dispatch"],
                                  "dispatch": ["make another dispatch", "dispatch today"]}.get(op["id"], []))
    if op["stage"] == "confirm" and L.is_no(q) and len(q.split()) <= 2:
        op["stage"] = "fill"
        text = {"en": "Okay — what should I change?", "hi": "ठीक है — क्या बदलूँ?", "mr": "ठीक आहे — काय बदलू?"}[lang if lang in ("hi", "mr") else "en"]
        return _resp(text, lang=lang, blocks=[_op_block(op, stage="fill", ask=text)], context=dict(base_ctx, op=op), expect=True)
    before = copy.deepcopy(op["slots"])
    asked = op.get("asked")
    if asked and L.is_skip(q):
        op.setdefault("skipped", []).append(asked)
        return _advance(op, user, base_ctx)
    # with the AI on, a question or a longer sentence in the middle of an entry is checked by the AI first
    # ("answer it" vs "fill the form"); short answers ("304", "0.5 x 1250") fill the form directly
    ai_first = ai and op["stage"] != "confirm" and (QUESTION.search(q) or len(q.split()) > 3)
    got = {} if ai_first else spec["parse"](op, q)
    if not got and ai:
        try:
            ex = llm.chat_json(
                f"Extract details for the '{op['id']}' operation from the person's message (English, Hindi or Marathi; numbers may be words). "
                f"Fields: {ops.SCHEMA[op['id']].format(customers=', '.join(c['code'] for c in ops._customers()))}. "
                f"Already have: {op['slots']}. Just asked for: {asked}. Return JSON "
                '{"action": "fill"|"confirm"|"cancel"|"skip"|"other", "slots": {...}}. '
                '"fill" ONLY when the message gives values for this entry\'s fields (an answer to what was asked). '
                '"other" when it asks for information, a figure, a list or a report (e.g. "NG FG older than 60 days", '
                '"stock of UB", "how many coils …", "UB मध्ये किती …") or talks about anything else — even if it names a customer.',
                [dict(role="user", content=q)], s=s)
            act = ex.get("action")
            if act == "cancel":
                return _resp(L.phrase(lang, "cancelled"), lang=lang, blocks=[_op_block(op, stage="cancelled")], context=base_ctx)
            if act == "skip" and asked:
                op.setdefault("skipped", []).append(asked)
                return _advance(op, user, base_ctx)
            if act == "confirm" and op["stage"] == "confirm":
                return continue_op(op, "yes", user, d, base_ctx, s, ai, page)
            if act == "other":
                inner = handle_free(q, d, base_ctx, user, page, s, lang, ai)
                inner["context"] = dict(inner.get("context") or {}, op=op)
                inner["answer"] += "\n\n" + ("*(Your " + ops.title(op["id"], "en") + " is still open — answer the question above to continue.)*"
                                             if lang == "en" else "")
                return inner
            bits = ops.apply_ai_slots(op, ex.get("slots") or {})
            if bits:
                got = spec["parse"](op, bits)
            if not got:
                got = spec["parse"](op, q)
        except llm.LLMError:
            got = spec["parse"](op, q)
    op["slots"].update(got)
    if op["slots"] == before and not got:
        if asked:
            again = ops.ask_text(op, asked, lang) if not asked.startswith("line:") else None
            text = {"en": "Sorry, I didn't get that. ", "hi": "माफ़ कीजिए, समझ नहीं आया। ", "mr": "माफ करा, समजले नाही. "}[lang if lang in ("hi", "mr") else "en"]
            r = _advance(op, user, base_ctx)
            r["answer"] = text + r["answer"] if again else text + r["answer"]
            r["speech"] = voice.speech_text(r["answer"])
            return r
    if op["stage"] == "confirm":
        op["stage"] = "fill"
    return _advance(op, user, base_ctx)


# ------------------------------------------------------------------ memory commands
def memory_cmd(q: str, user: dict, lang: str) -> dict | None:
    uid = user["id"]
    m = REMIND.match(q)
    if m:
        memory.remember(uid, "Reminder: " + m.group(3).strip(), kind="task")
        return _resp({"en": f"Okay, I'll remind you: *{m.group(3).strip()}*. It will show in your suggestions.",
                      "hi": f"ठीक है, मैं याद दिलाऊँगा: *{m.group(3).strip()}*।", "mr": f"ठीक आहे, मी आठवण करून देईन: *{m.group(3).strip()}*."}[lang if lang in ("hi", "mr") else "en"],
                     lang=lang, intent=dict(id="memory", name="Memory", action="memory"))
    m = REMEMBER.match(q) or REMEMBER_END.match(q)
    if m:
        fact = (m.group(4) if m.re is REMEMBER else m.group(1)).strip()
        memory.remember(uid, fact, kind="pref" if re.search(r"prefer|like|always|language|भाषा", fact, re.I) else "fact")
        return _resp({"en": f"Got it — I'll remember that: *{fact}*", "hi": f"समझ गया — याद रखूँगा: *{fact}*",
                      "mr": f"समजले — लक्षात ठेवेन: *{fact}*"}[lang if lang in ("hi", "mr") else "en"], lang=lang,
                     intent=dict(id="memory", name="Memory", action="memory"), suggestions=["what do you remember about me"])
    m = FORGET.match(q)
    if m and (m.group(3) or "").strip() and not re.search(r"password", q, re.I):
        n = memory.forget(uid, m.group(3).strip())
        return _resp({"en": f"Done — forgot {n} thing{'s' if n != 1 else ''}." if n else "I had nothing like that saved.",
                      "hi": f"ठीक है — {n} बातें भूल गया।" if n else "ऐसा कुछ सेव नहीं था।",
                      "mr": f"ठीक आहे — {n} गोष्टी विसरलो." if n else "असे काही सेव्ह नव्हते."}[lang if lang in ("hi", "mr") else "en"],
                     lang=lang, intent=dict(id="memory", name="Memory", action="memory"))
    if WHAT_MEM.search(q):
        f = memory.facts(uid, 30)
        p = memory.profile_text(uid)
        lines = "\n".join(f"- {x['text']}" for x in f) or "- (nothing you told me yet)"
        return _resp(f"Here's what I know about you:\n\n{lines}\n\n**From your work:** {p}\n\nSay *forget …* to remove something, or open **My assistant**.",
                     lang=lang, intent=dict(id="memory", name="Memory", action="memory"),
                     actions=[], suggestions=["open my assistant"])
    return None


# ------------------------------------------------------------------ dispatch for a named invoice number
KB_ACTIONS = {"invoice_lookup", "billing_pending", "dispatch_register", "dispatch_help"}
PREP_RX = re.compile(r"\b(prepare|make|create|open|start|do|book|post|enter)\b.{0,30}\b(dispatch|despatch)\b|"
                     r"\b(dispatch|despatch)\b.{0,30}\b(invoice|inv|bill)\b|डिस्पॅच|डिस्पैच", re.I)


def prepare_dispatch_cmd(q: str, user: dict, lang: str, base_ctx: dict) -> dict | None:
    """'prepare dispatch for invoice 571' → open New dispatch pre-filled from that invoice's billing details."""
    from . import dispatch_kb as dkb
    no, fy = dkb.invoice_no(q)
    if not no or not PREP_RX.search(q) or QUESTION.search(q) and not re.search(r"\b(prepare|make|create|open)\b", q, re.I):
        return None
    intent = dict(id="prepare_dispatch", name="Prepare dispatch for an invoice", action="navigate")
    if not app_auth.can(user, "dispatch.create"):
        return _resp("You don't have permission to make dispatch entries.", lang=lang, context=base_ctx, intent=intent, actions=[])
    try:
        info = dkb.lookup(no, None, fy)
    except Exception as e:  # noqa: BLE001
        return _resp(f"I couldn't read the billing details just now ({e}).", lang=lang, context=base_ctx, intent=intent, actions=[])
    p = info["prepare"]
    if not p:
        return _resp(f"I found no billing details, invoice PDF or dispatch for invoice **{no}**. Upload the invoice PDF under "
                     f"**Dispatch → From invoices**, or make the dispatch by hand.", lang=lang, context=base_ctx, intent=intent,
                     actions=[dict(type="navigate", to="/dispatch?tab=invoices")], suggestions=["how do I upload invoices"])
    text = {"dispatched": f"Invoice **{no}** is already dispatched — opening it in the dispatch register.",
            }.get(p["kind"], f"Opening the dispatch form for invoice **{no}**, pre-filled from the "
                             f"{ {'invoice_pdf': 'invoice PDF and its billing details', 'billing_table': 'billing table', 'billing_email': 'billing email', 'invoice_lines': 'invoice lines'}[p['kind']] }. "
                             f"Check the ticked FG rows, then post — nothing is saved until you confirm.")
    return _resp(text, lang=lang, context=base_ctx, intent=intent, actions=[dict(type="navigate", to=p["to"])])


HOWTO_RX = re.compile(r"^\s*(please\s+)?(how|why|explain|what\s+(is|are|does|do)|where|when|can\s+i|kaise|kasa|kase|कैसे|कसे|का\b)", re.I)


def kb_howto_cmd(q: str, lang: str, base_ctx: dict) -> dict | None:
    """'how do I reverse a dispatch', 'why is 1 pc left over' … → the dispatch knowledge (before an entry is started)."""
    from . import dispatch_kb as dkb
    if dkb.invoice_no(q)[0] or not HOWTO_RX.search(q) or re.search(r"\bhow\s+much\b", q, re.I) or (re.search(r"\bhow\s+many\b", q, re.I) and "upload" not in q.lower()):
        return None
    if not re.search(r"dispatch|despatch|invoice|bill|pcs|pieces?|slit|leftover|left over|toleran|scrap flag|green|yellow|reverse|"
                     r"डिस्पॅच|डिस्पैच|इनवॉइस", q, re.I):
        return None
    r = dkb.answer_howto(q)
    if not r:
        return None
    return _resp(r["text"], lang=lang, context=base_ctx, suggestions=r["suggestions"], actions=[],
                 intent=dict(id="dispatch_help", name="Dispatch / billing how-to", action="dispatch_help"))


# ------------------------------------------------------------------ free messages (no operation running)
def refuse(q: str, lang: str, context: dict) -> dict:
    """A question outside Navnidhi work: one fixed polite sentence, in the admin's language — no AI is asked."""
    return _resp(scope.refusal(lang), lang=lang, context={k: v for k, v in (context or {}).items() if k != "op"},
                 matched=False, suggestions=scope.SUGGEST, actions=[], source="scope",
                 intent=dict(id="outside", name="Outside Navnidhi work — not answered", action="refuse"))


def handle_free(q: str, d: str, context: dict, user: dict, page: str, s: dict, lang: str, ai: bool) -> dict:
    if scope.off_topic(q):
        return refuse(q, lang, context)
    r = prepare_dispatch_cmd(q, user, lang, {k: v for k, v in (context or {}).items() if k != "op"})
    if r:
        return r
    if ai:
        try:
            return agent.run(q, d, context, user, page, s, lang, start_op)
        except llm.LLMError as err:
            e = llm.friendly(err, s.get("provider"))
            out = handle_rules(q, d, context, user, page, s, lang, ai_down=e)
            note = {"en": f"*(AI brain unavailable — {e}. Answered by the built-in engine.)*",
                    "hi": f"*(AI ब्रेन उपलब्ध नहीं — {e}. यह जवाब बिल्ट-इन इंजन से है।)*",
                    "mr": f"*(AI ब्रेन उपलब्ध नाही — {e}. हे उत्तर बिल्ट-इन इंजिनचे आहे.)*"}[lang if lang in ("hi", "mr") else "en"]
            out["answer"] = (out.get("answer") or "") + "\n\n" + note
            out["ai_error"] = str(err)[:600]
            return out
    return handle_rules(q, d, context, user, page, s, lang)


def handle_rules(q: str, d: str, context: dict, user: dict, page: str, s: dict, lang: str, ai_down: str = "") -> dict:
    """The built-in engine (no AI): fixed phrases, intents and the step-by-step operations."""
    base_ctx = {k: v for k, v in (context or {}).items() if k != "op"}
    r = memory_cmd(q, user, lang)
    if r:
        return r
    nv = nav.match(q, user)
    if nv and len(q.split()) <= 8:
        text = {"en": f"Opening **{nv['label']}**.", "hi": f"**{nv['label']}** खोल रहा हूँ।", "mr": f"**{nv['label']}** उघडत आहे."}[lang if lang in ("hi", "mr") else "en"]
        return _resp(text, lang=lang, actions=[dict(type="navigate", to=nv["to"])], context=base_ctx,
                     intent=dict(id="navigate", name="Open page", action="navigate"))
    r = prepare_dispatch_cmd(q, user, lang, base_ctx) or kb_howto_cmd(q, lang, base_ctx)
    if r:
        return r
    for op_id, rx in START:
        if rx.search(q):
            return start_op(op_id, q, user, lang, base_ctx, s)
    rule = assistant.ask(q, d, base_ctx)
    kb_rule = (rule.get("intent") or {}).get("action") in KB_ACTIONS
    if rule.get("matched") and (kb_rule or not (GENERAL.search(q) and (rule.get("confidence") or 1) < 0.7)):
        return _from_rule(rule, lang, base_ctx)
    # not understood, or a general request (code, letters …) the engine only half-recognised → explain the AI brain
    if ai_down and (GENERAL.search(q) or not rule.get("matched")):
        # an AI key is set but the AI could not answer this time: say so plainly (the note with the reason is added)
        msg = {"en": "I couldn't get the AI brain to answer this one just now — please ask again in a moment.",
               "hi": "अभी AI ब्रेन से इसका जवाब नहीं मिल सका — थोड़ी देर में फिर पूछिए।",
               "mr": "आत्ता AI ब्रेनकडून याचे उत्तर मिळाले नाही — थोड्या वेळाने पुन्हा विचारा."}[lang if lang in ("hi", "mr") else "en"]
        return _resp(msg, lang=lang, context=base_ctx, matched=False, suggestions=[q[:80]], actions=[])
    if GENERAL.search(q) or (lang != "en" and not rule.get("matched")):
        msg = {"en": "I didn't understand that. I help with Navnidhi work — stock questions, RM entry, FG entry, dispatch, reports and "
                     "this app, e.g. *total stock* or *enter coil in RM*. With the **AI brain** switched on I also understand free "
                     "Hindi and Marathi sentences.",
               "hi": "मैं समझ नहीं पाया। मैं Navnidhi के काम में मदद करता हूँ — स्टॉक के सवाल, RM एंट्री, FG एंट्री, डिस्पैच और रिपोर्ट।",
               "mr": "मला समजले नाही. मी Navnidhi च्या कामात मदत करतो — स्टॉकचे प्रश्न, RM एंट्री, FG एंट्री, डिस्पॅच आणि रिपोर्ट."}[lang if lang in ("hi", "mr") else "en"]
        if user.get("role") == "admin":
            msg += "\n\nPaste any AI key (Groq is free) in **Admin → AI brain**." if lang == "en" else ""
        return _resp(msg, lang=lang, context=base_ctx, matched=False,
                     suggestions=["enter coil in RM", "total stock", "make dispatch"],
                     actions=[], blocks=[dict(type="choices", items=[dict(label="Open AI brain settings", query="open ai brain")])] if user.get("role") == "admin" else [])
    return _from_rule(rule or assistant.ask(q, d, base_ctx), lang, base_ctx)


def _from_rule(rule: dict, lang: str, base_ctx: dict) -> dict:
    out = dict(rule)
    out.setdefault("blocks", [])
    out["speech"] = voice.speech_text(out.get("answer"))
    out["lang"] = lang if re.search(r"[\u0900-\u097F]", out.get("answer") or "") else "en"
    out["actions"] = []
    out["expect_reply"] = bool(rule.get("clarify"))
    out["source"] = "rules"
    out["context"] = dict(rule.get("context") or {})
    return out


# ------------------------------------------------------------------ entry point
def handle(q: str, d: str, context: dict | None, user: dict, page: str = "", test: bool = False) -> dict:
    s = llm.load()
    s["_test"] = test          # admin test window: answer normally, but remember nothing
    ai = llm.available(s)
    q = (q or "").strip()[:1500]
    context = context or {}
    # always the admin's language — never the language of the message or a personal choice
    lang = llm.language(s)
    uid = user["id"]
    pr = memory.prefs(uid)
    op = context.get("op")
    base_ctx = {k: v for k, v in context.items() if k != "op"}
    if op and op.get("id") in ops.OPS:
        out = continue_op(op, q, user, d, base_ctx, s, ai, page)
    else:
        out = handle_free(q, d, context, user, page, s, lang, ai)
    if s.get("learn", True) and not test and pr.get("learn", True) is not False:
        try:
            memory.add_turn(uid, "user", q, lang)
            memory.add_turn(uid, "assistant", out.get("answer", "")[:2000], out.get("lang"), (out.get("intent") or {}).get("id") if isinstance(out.get("intent"), dict) else None)
        except Exception:  # noqa: BLE001
            pass
    out["ai"] = ai
    return out
