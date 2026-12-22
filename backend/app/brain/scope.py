"""Strict scope: the assistant helps ONLY with Navnidhi work.

Questions outside the system (programming, general knowledge such as "what is the currency of the UK", maths homework,
news, jokes, translations …) are refused with one fixed sentence in the admin's language. The rule is written into the
master prompt AND enforced here in code, so a model that ignores the prompt still cannot answer them:

* ``off_topic(q)`` — before the AI is asked: a clearly outside question is refused without calling the AI at all.
* ``outside_answer(q, answer, used_tools)`` — after the AI answered: an answer that is plainly outside (code, a long
  general-knowledge text with nothing about Navnidhi) is replaced by the refusal.
"""
from __future__ import annotations

import re

from .. import config

REFUSAL = {
    "en": "Sorry, I can only help with Navnidhi work — stock, coils, customers, RM / FG entries, dispatch, reports and "
          "this app. Please ask me something about that.",
    "hi": "माफ़ कीजिए, मैं केवल Navnidhi के काम में मदद कर सकता हूँ — स्टॉक, कॉइल, ग्राहक, RM / FG एंट्री, डिस्पैच, "
          "रिपोर्ट और यह ऐप। कृपया इन्हीं के बारे में पूछिए।",
    "mr": "माफ करा, मी फक्त Navnidhi च्या कामात मदत करू शकतो — स्टॉक, कॉइल, ग्राहक, RM / FG एंट्री, डिस्पॅच, "
          "रिपोर्ट आणि हे ॲप. कृपया याबद्दलच विचारा.",
}
SUGGEST = ["total stock", "FG waiting for dispatch", "coils older than 100 days", "enter coil in RM"]


def refusal(lang: str) -> str:
    return REFUSAL.get(lang, REFUSAL["en"])


# Navnidhi work: anything mentioning these is never refused by the code guard (the AI still applies the prompt rule).
_DOMAIN = (
    r"coils?|stock|stocks|customers?|rm|wip|fg|scrap|dispatch\w*|despatch\w*|invoices?|challans?|billing|bills?|billed|"
    r"pcs|pieces?|packets?|leftover|toleran\w*|vehicle|slits?|"
    r"grades?|304l?|316l?|430|441|2b|mt|tons?|tonnes?|kgs?|net\s*wt|slit\w*|ctl|cut\s*to\s*length|pvc|"
    r"work\s*orders?|nsl|job\s*work|reconcil\w*|mismatch\w*|aging|ageing|inward|unloading|ledgers?|"
    r"statements?|workbooks?|snapshots?|end\s*(the\s*)?day|entry|entries|navnidhi|remind\w*|remember|forget|"
    r"कॉइल|कोइल|कॉईल|स्टॉक|माल|ग्राहक|डिस्पॅच|डिस्पैच|इनवॉइस|ग्रेड|टन|एंट्री|नोंद|स्क्रॅप|स्क्रैप|"
    r"स्टेटमेंट|आठवण|लक्षात|नवनिधी|नवनिधि"
)


def _domain_rx() -> re.Pattern:
    names = set()
    for c in getattr(config, "CUSTOMERS", []) or []:
        for n in [c.get("code"), c.get("name"), *(c.get("aliases") or [])]:
            if n and len(n) >= 2:
                names.add(re.escape(n.lower()).replace(r"\ ", r"\s*"))
    extra = "|".join(sorted(names, key=len, reverse=True))
    return re.compile(rf"(?<![\w\u0900-\u097F])({_DOMAIN}{'|' + extra if extra else ''})(?![\w\u0900-\u097F])", re.I)


# share market / stock exchange talk contains "stock" but is not Navnidhi stock
_MARKET_TALK = re.compile(r"stock\s*(market|exchange|price)|share\s*(market|price)|sensex|nifty|nse|bse|crypto|bitcoin|"
                          r"शेअर\s*बाजार|शेयर\s*बाजार", re.I)

# clearly outside the system
_OUTSIDE = re.compile(
    r"(?<![\w\u0900-\u097F])("
    r"python|java\s*script|javascript|java|c\+\+|c#|php|html|css|react|node\.?js|sql\s*query|programm?\w*|coding|"
    r"source\s*code|code\s*(for|to|in|of)|write\s+(a\s+|me\s+|the\s+)?(code|program|script|function|essay|poem|story|song|joke)|"
    r"algorithm|hello\s*world|regex|"
    r"currency|capital\s+of|population|president|prime\s*minister|chief\s*minister|minister|election|government|"
    r"country|countries|continent|planet|universe|ocean|river|mountain|"
    r"weather|temperature\s+(in|of|today)|rain(fall)?|news|headline|cricket|football|ipl|match\s+score|olympic|"
    r"movie|film|actor|actress|song|music|celebrity|recipe|cook(ing)?|restaurant|"
    r"joke|poem|poetry|story|stories|essay|riddle|quiz|horoscope|astrology|"
    r"translate|translation|meaning\s+of|synonym|antonym|grammar|"
    r"who\s+(is|was)\s+(the\s+)?(founder|inventor|ceo|king|queen|president|prime)|who\s+invented|"
    r"history\s+of\s+(india|the\s+world|england|america|rome|china|world\s+war)|world\s*war|"
    r"doctor|medicine|disease|symptom|diet|exercise|"
    r"elon\s*musk|google|facebook|instagram|youtube|chatgpt|openai|amazon|netflix|"
    r"राजधानी|चलन|मुद्रा|पंतप्रधान|प्रधानमंत्री|राष्ट्रपती|राष्ट्रपति|मुख्यमंत्री|हवामान|मौसम|बातमी|खबर|समाचार|"
    r"क्रिकेट|चित्रपट|फिल्म|गाणे|गाना|कविता|कहानी|गोष्ट|चुटकुला|विनोद|पाककृती|रेसिपी|अनुवाद|भाषांतर"
    r")(?![\w\u0900-\u097F])", re.I)

# pure arithmetic such as "25*4" or "what is 15% of 200" (not about weights)
_MATHS = re.compile(r"^\s*(what\s+is\s+|calculate\s+|solve\s+)?[\d\s.,+\-*/x×÷^%()=?]+(of\s+[\d.,]+)?\s*\??\s*$", re.I)


def off_topic(q: str) -> bool:
    """A clearly outside question (asked before the AI is called)."""
    t = (q or "").strip()
    if not t:
        return False
    if _MATHS.match(t) and not re.search(r"\b(mt|ton|kg|mm)\b", t, re.I) and re.search(r"[+\-*/x×÷^%]", t):
        return True
    if _MARKET_TALK.search(t):
        return True
    if not _OUTSIDE.search(t):
        return False
    # "write a statement for NG" / "translate the NG report" … mention the business → leave it to the AI and the prompt
    stripped = _OUTSIDE.sub(" ", t)
    return not _domain_rx().search(stripped)


_REFUSED = re.compile(r"only help with navnidhi|navnidhi work|केवल\s*navnidhi|फक्त\s*navnidhi|navnidhi\s*च्या\s*कामात|"
                      r"navnidhi\s*के\s*काम", re.I)


def outside_answer(q: str, answer: str, used_tools: list) -> bool:
    """After the AI answered: was it an answer to an outside question that should have been refused?"""
    a = answer or ""
    if used_tools or _REFUSED.search(a):
        return False
    if off_topic(q):
        return True
    if re.search(r"```", a) and not _domain_rx().search(q or ""):
        return True                              # program code for a question with nothing about Navnidhi
    # a long answer with nothing about Navnidhi in the question or in the answer = general knowledge
    if len(a) > 350 and not _domain_rx().search(q or "") and len(_domain_rx().findall(a)) < 2:
        return True
    return False


_SELF = re.compile(r"who\s+are\s+you|what\s+(can|do)\s+you\s+do|your\s+name|what\s+are\s+you|how\s+can\s+you\s+help|"
                   r"what\s+is\s+this\s+app|how\s+(do|can)\s+i\s+use\s+(this|the)\s+app|end\s+(the\s+)?day|upload\w*\s+(the\s+)?(stock|files?)|"
                   r"आप\s*कौन|तुम\s*कौन|तू\s*कोण|तुम्ही\s*कोण|क्या\s*कर\s*सकते|काय\s*करू\s*शक|"
                   r"\b(rm|wip|fg|scrap|aging|ageing|stock\s*in\s*hand|open\s*coil|reconciliation)\b", re.I)


def refused(answer: str) -> bool:
    return bool(_REFUSED.search(answer or ""))


def is_work(q: str) -> bool:
    """Clearly in scope: mentions the business, or asks about the assistant / how to use the app."""
    t = q or ""
    return not off_topic(t) and bool(_SELF.search(t) or _domain_rx().search(t))
