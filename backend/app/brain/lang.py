"""Language helpers for English / Hindi / Marathi (Devanagari and Roman "Hinglish"/"Minglish")."""
from __future__ import annotations

import re

DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_DEV = re.compile(r"[\u0900-\u097F]")

# words that only appear in Marathi (vs Hindi) — enough to tell the two apart in short commands
_MR = re.compile(r"(आहे|आहेत|करा|दाखवा|उघडा|नको|हो\b|काय|किती|मला|माझ|तुम्ही|झाले|झाला|पाहिजे|सांगा|टाका|बघा|आणि|च्या|ची(?!\S)|चा(?!\S)|आली(?!\S)|आला(?!\S)|"
                 r"\b(ahe|ahet|kara|dakhva|dakhwa|ughda|nako|kay|kiti|mala|majha|sanga|taka|bagha|ani|pahije)\b)", re.I)
_HI = re.compile(r"(है|हैं|करो|दिखाओ|खोलो|नहीं|हाँ|हां|क्या|कितना|मुझे|मेरा|बताओ|डालो|और|का(?!\S)|की(?!\S)|के(?!\S)|आई(?!\S)|आया(?!\S)|"
                 r"\b(hai|hain|karo|dikhao|kholo|nahi|haan|kya|kitna|mujhe|mera|batao|dalo|aur|chahiye)\b)", re.I)

YES = re.compile(r"^\s*(yes|yeah|yep|y|ok|okay|sure|confirm|confirmed|correct|right|go ahead|do it|save|save it|submit|post( it)?|"
                 r"commit|proceed|done|fine|perfect|haan?|haa|ha|ho|hoy|barobar|thik|theek|theek hai|thik ahe|chalega|kar do|"
                 r"karo|save karo|हो|होय|हाँ|हां|हा|ठीक|ठीक है|ठीक आहे|बरोबर|चालेल|सेव्ह करा|सेव करो|कन्फर्म)\b[\s.!]*", re.I)
NO = re.compile(r"^\s*(no|nope|nah|cancel|stop|abort|leave it|forget it|don'?t|not now|nahi|nahin|nako|radd|band karo|"
                r"नाही|नको|नहीं|ना|रद्द|कॅन्सल|कैंसल|बंद करो|राहू द्या|रहने दो)\b[\s.!]*", re.I)
SKIP = re.compile(r"^\s*(skip|none|no|nil|na|n/?a|not available|nothing|blank|leave( it)? (blank|empty)|don'?t know|"
                  r"pass|next|nahi|nako|nahin|नाही|नको|नहीं|काही नाही|कुछ नहीं|पुढे|आगे)\b[\s.!]*$", re.I)

_UNITS_HI = {
    "शून्य": 0, "एक": 1, "दो": 2, "दोन": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "पाच": 5, "छह": 6, "सहा": 6,
    "सात": 7, "आठ": 8, "नौ": 9, "नऊ": 9, "दस": 10, "दहा": 10, "ek": 1, "do": 2, "don": 2, "teen": 3, "tin": 3,
    "char": 4, "paanch": 5, "panch": 5, "pach": 5, "chhe": 6, "saha": 6, "saat": 7, "sat": 7, "aath": 8, "nau": 9,
    "nau": 9, "das": 10, "daha": 10,
}
_EN_NUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
           "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20}


def detect(text: str) -> str:
    """'mr' | 'hi' | 'en' — script first, then tell-tale words of Roman Hindi / Marathi."""
    t = text or ""
    if _DEV.search(t):
        mr, hi = len(_MR.findall(t)), len(_HI.findall(t))
        return "mr" if mr >= hi and mr else "hi" if hi else "mr" if re.search(r"(ळ|ण्या|ऱ्)", t) else "hi"
    mr, hi = len(_MR.findall(t)), len(_HI.findall(t))
    if mr > hi and mr:
        return "mr"
    if hi:
        return "hi"
    return "en"


def detect_marked(text: str) -> str | None:
    """Only when the message itself clearly shows the language (tell-tale words) — else None (keep the current one)."""
    t = text or ""
    mr, hi = len(_MR.findall(t)), len(_HI.findall(t))
    if mr > hi:
        return "mr"
    if hi > mr:
        return "hi"
    if not _DEV.search(t) and len(re.findall(r"[A-Za-z]{3,}", t)) >= 4:
        return "en"
    return None


def normalize(text: str) -> str:
    """Devanagari digits → 0-9, spoken decimals ('point', 'दशांश') → '.', number words → digits."""
    t = (text or "").translate(DEV_DIGITS)
    # "5 point 2" → 5.2 — only after a plain number (not "batch H1A0822735 point 3" = unloading point 3)
    t = re.sub(r"(?<![\w./-])(\d+)\s*(?:point|dot|दशांश|दशमलव|पूर्णांक|पॉइंट|पॉईंट|पोइंट)\s*(\d+)\b(?!\s*(?:mt|ton|kg|mm))?", r"\1.\2", t, flags=re.I)
    t = re.sub(r"\b(point|dot)\s+(\w+)", lambda m: "." + str(_EN_NUM.get(m.group(2).lower(), m.group(2))) if m.group(2).lower() in _EN_NUM else m.group(0), t, flags=re.I)

    def word(m):
        w = m.group(0)
        v = _EN_NUM.get(w.lower(), _UNITS_HI.get(w, _UNITS_HI.get(w.lower())))
        return str(v) if v is not None else w
    t = re.sub(r"\b(" + "|".join(map(re.escape, list(_EN_NUM) + [k for k in _UNITS_HI if k.isascii()])) + r")\b", word, t, flags=re.I)
    t = re.sub("(" + "|".join(re.escape(k) for k in _UNITS_HI if not k.isascii()) + r")(?=\s|$)", word, t)
    # Hindi/Marathi words turned into digits above: "4 पूर्णांक 2" → 4.2
    t = re.sub(r"(?<![\w./-])(\d+)\s*(?:दशांश|दशमलव|पूर्णांक)\s*(\d+)\b", r"\1.\2", t)
    return t


def is_yes(t: str) -> bool:
    return bool(YES.match(t or "")) and not NO.match(t or "")


def is_no(t: str) -> bool:
    return bool(NO.match(t or ""))


def is_skip(t: str) -> bool:
    return bool(SKIP.match(t or ""))


# short fixed phrases the built-in engine says, per language (the AI brain writes its own wording)
PHRASES = {
    "en": dict(confirm="Shall I save it? Say yes to save, or tell me what to change.",
               confirm_reverse="Shall I reverse it? Say yes to reverse, or cancel.",
               saved="Done — saved.", cancelled="Okay, cancelled. Nothing was saved.",
               ask="What is the {label}?", ask_opt="{label}? Say skip if there is none.",
               pick="Which {label}? For example {examples}.", no_access="You don't have access to this.",
               fix="Please correct this: {msg}"),
    "hi": dict(confirm="क्या मैं इसे सेव करूँ? सेव करने के लिए हाँ बोलिए, या बताइए क्या बदलना है।",
               confirm_reverse="क्या मैं इसे रिवर्स करूँ? हाँ या कैंसल बोलिए।",
               saved="हो गया — सेव कर दिया।", cancelled="ठीक है, रद्द कर दिया। कुछ भी सेव नहीं हुआ।",
               ask="{label} क्या है?", ask_opt="{label}? न हो तो स्किप बोलिए।",
               pick="कौन सा {label}? जैसे {examples}।", no_access="आपके पास इसकी अनुमति नहीं है।",
               fix="कृपया यह ठीक कीजिए: {msg}"),
    "mr": dict(confirm="हे सेव्ह करू का? सेव्ह करण्यासाठी हो म्हणा, किंवा काय बदलायचे ते सांगा.",
               confirm_reverse="हे रिव्हर्स करू का? हो किंवा रद्द म्हणा.",
               saved="झाले — सेव्ह केले.", cancelled="ठीक आहे, रद्द केले. काहीही सेव्ह झाले नाही.",
               ask="{label} काय आहे?", ask_opt="{label}? नसेल तर स्किप म्हणा.",
               pick="कोणता {label}? उदा. {examples}.", no_access="तुम्हाला याची परवानगी नाही.",
               fix="कृपया हे दुरुस्त करा: {msg}"),
}


def phrase(lang: str, key: str, **kw) -> str:
    return PHRASES.get(lang, PHRASES["en"]).get(key, PHRASES["en"][key]).format(**kw)
