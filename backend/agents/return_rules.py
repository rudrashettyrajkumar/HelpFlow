"""Questions about the return rules against real refund and return requests.

"Can I return a shelf?" may be answered from the business's pages; "I want my money back"
must reach a person. The model labels the message, and the fixed checks here have the last
word. They read the message itself, so a wrong label cannot turn a request into an answer.

Every doubt ends with a person: `is_rule_question` accepts only English messages that name
the topic, consist of general questions only and show no sign of the customer's own case. Word
lists never cover every wording. What slips through still needs the model's label, and then
only gets a cited rule with a line on how to reach a person (`chat_pipeline._rule_answer`).
"""

from __future__ import annotations

import re


def _any(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)


_TOPIC = _any(
    r"\b(?:non-?)?refund\w*",
    r"\breturn(?:s|ed|ing|able)?\b",
    r"\bmoney back\b",
    r"\breimburs\w*",
    r"\bexchang(?:e|es|ed|ing)\b",
    r"\b(?:send|sending|sent|give|giving|bring|bringing|take|taking|ship)\b(?: \w+){0,4} back\b",
)

# How a general question starts. A message may hold nothing else: a statement next to the
# question ("the shelf is too small", "it's been two weeks") tells about the own case.
_QUESTION = re.compile(
    r"^(?:how|what|when|which|who|where|if|can|could|may|do|does|is|are|am|will|would|should|must"
    r"|(?:i'd|i would|i) (?:just )?(?:like|want) to (?:know|understand)"
    r"|(?:tell me|explain|(?:the |your )?(?:returns?|refunds?) (?:policy|rules?|conditions?)$))\b",
    re.IGNORECASE,
)
_GREETING = re.compile(
    r"^(?:(?:hi|hello|hey|thanks|thank you|good (?:morning|day|evening)|ok|okay|and|also|so)\b"
    r"(?: there| all)?[ ,]*)+",
    re.IGNORECASE,
)
_IF_CLAUSE = re.compile(r"^(?:if|when|what if)\b", re.IGNORECASE)
_MAX_WORDS = 30

# Not "if I want ..." or "do I need the box to return it?"
_I = r"(?<!if )(?<!when )(?<!do )(?<!can )(?<!must )(?<!should )\b(?:i|we)"
_NOT_JUST_CURIOUS = r"(?! to (?:know|understand|ask|check))"

# Clear requests, checked in every message. The key is the intent that decides whether the
# workspace sends them to a person (SENSITIVE_INTENTS).
_REQUESTS: dict[str, re.Pattern[str]] = {
    "refund": _any(
        r"\brefund (?:me|my|us|our|this|it|order)\b",
        r"\breimburse (?:me|us|my)\b",
        r"\b(?:give|get|send|pay|want|need|have) (?:me |us )?(?:my|our) money\b",
        rf"{_I}(?:'d| would)?(?: \w+){{0,2}} (?:want|need|like|demand|expect|request|require)s?"
        rf"{_NOT_JUST_CURIOUS}\b[^.?!]*\b(?:refund|money back|return|reimburse\w*|exchange"
        r"|replacement|(?:send|give|take) .* back)\b",
    ),
    "cancel": _any(r"\bcancel (?:my|our|the|this|it|order|everything)\b"),
    "complaint": _any(
        r"\bunacceptable\b", r"\boutrageous\b", r"\brip-?\s?off\b", r"\bscam(?:mers?|med)?\b",
        r"\bfurious\b", r"\blawyer\b", r"\bsue (?:you|them)\b", r"\bchargeback\b",
        r"\bfed up\b", r"\bdisgust(?:ed|ing)\b",
    ),
}

# Signs of the customer's own case, or of anger. Only checked when the topic is a return:
# in other questions these words are ordinary.
_OWN_CASE = _any(
    r"\border\s*(?:no\.?|nr\.?|number|id)?\s*[:#]?\s*\d+",
    r"#\s*\d{3,}",
    r"\bmine\b",
    r"\b(?:my|our) (?!mind|country|area|city|home|house|door|account)",
    r"\b(?:can|could|may) (?:i|we) (?:\w+ )?(?:get|have|receive) (?:\w+ ){0,2}(?:refund|money back)"
    r"(?! (?:if|when|on|after|within))\b",
    r"\bwhen (?:will|is) (?:the|this|that) (?:refund|money|return)\b",
    r"\b(?:refus|reject|declin|den(?:y|ied))\w*",
    r"\bwhy (?:did|was|were|is|has|have|haven't|hasn't) (?:you|the|this|it|nobody|no one)\b",
    r"\bwhat happened\b",
    r"\bstatus\b",
    r"\b(?:i|we)(?:'ve| have|'d| had)?(?: \w+)? (?:bought|ordered|received|returned|sent|got"
    r"|paid|purchased|requested|waited|cancell?ed|opened|assembled)\b",
    r"\b(?:i|we)(?:'m|'re| am| are) (?:\w+ )?(?:return|send|look|try|go|wait|ask|request)ing\b",
    r"\b(?:have|has|had|did|was|were|is)(?:n't| not| never)\b[^.?!]*"
    r"\b(?:arrive\w*|receive\w*|got|get|come|work\w*|refunded|replied|answered|paid)\b",
    r"\bnever (?:arrived|came|got|received|replied|answered)\b",
    r"\b(?:still|been) waiting\b",
    r"\bwhere(?:'s| is| are)\b[^.?!]*\b(?:refund|money)\b",
    r"(?<!if )(?<!when )(?<!once )(?<!that )\b(?:it|they|this|these|the (?:\w+ ){1,3}?)\s*"
    r"(?:has |have |just )?(?:arrived|came|broke|stopped)\b",
    r"(?<!if )(?<!when )(?<!once )\b(?:it|they|this|the (?:\w+ ){1,3}?)\s*(?:'s|is|was|are|were)"
    r" (?:\w+ )?(?:broken|damaged|faulty|defective|wrong|scratched|cracked|missing|late)\b",
    r"(?<!if )(?<!when )\b(?:it|they|this|the (?:\w+ ){1,3}?)\s*"
    r"(?:(?:does|do|did|will)(?:n't| not)|won't)\b",
    r"\bplease (?:\w+ )?(?:send|arrange|start|process|issue|collect|pick|refund|return|cancel"
    r"|exchange|replace|take|give|help|contact|call)\b",
    r"\bhelp me\b",
    r"\b(?:can|could|will|would) (?:you|someone|somebody|anyone)\b",
    r"\b(?:any|some) (?:way|chance)\b",
    r"\bbecause\b",
    r"\b(?:nobody|no one|even|normal|steal\w*|thieves|shout\w*)\b",
    r"\byou (?:shipped|sent|delivered|promised|said|told|charged|sold)\b",
    r"\bare you (?:going|ever)\b",
    r"\b(?:for me|or not|am i (?:getting|going)|have to ask|must i wait|too much to ask)\b",
    r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b",
    r"\bpossible to (?:get|have|receive)\b",
    # One certain thing ("the refund", "this shelf") instead of a rule about any of them.
    r"\b(?:this|these|those|now)\b",
    r"\bthe (?!(?:\w+ ){0,2}(?:policy|policies|rules?|process|procedure|window|period|labels?|fees?"
    r"|costs?|box|packaging|payment method|shipping|conditions?|deadline|limit|steps?|time)\b"
    r"|refund take\b)",
    r"\b(?:slow|sucks?|yesterday|today|tomorrow|last|ago|already)\b",
    r"\b(?:complain\w*|terrible|awful|horrible|ridiculous|useless|angry|worst|disappoint\w*"
    r"|junk|rubbish|garbage|trash|crap|shit\w*|bullshit|damn|joke|liars?|legal|court)\b",
    r"!\s*!",
)

# Used on the finished answer. General rules pass ("refunds arrive within five days").
_PROMISE = _any(
    r"\b(?:we|i)(?:'ll| will| can| have|'ve)? (?:\w+ )?(?:refund|reimburse|approve|issue|process)"
    r"(?:ed|d)? (?:you\b|your\b|it\b|the refund|a refund)",
    r"\byou(?:'re| are) (?:\w+ )?(?:entitled|eligible)\b",
    r"\byour (?:refund|return|request)(?: \w+)? (?:is|was|has been|will be)"
    r" (?:approved|accepted|confirmed|processed|guaranteed)\b",
    r"\b(?:guarantee|promise)\b[^.]*\brefund\b",
    r"\byou(?:'ll| will) (?:definitely |certainly )?(?:get|receive|have)"
    r" (?:a |your |the )?(?:full )?(?:refund|money)\b",
)

# Wording that decides what a fault or a condition counts as. Only the team can do that.
_JUDGEMENT = _any(
    r"\b(?:is|are|be|been|was|were|as) (?:\w+ )?(?:considered|regarded|deemed|classed"
    r"|classified)\b",
    r"\b(?:would|could|might|should|will) (?:\w+ )?(?:be|count|qualify) (?:\w+ ){0,3}"
    r"(?:fault\w*|defect\w*|damaged?|returnable|refundable|covered|accepted|acceptable)\b",
    r"\bcounts? as\b",
    r"\bqualif(?:y|ies|ied)\b",
    r"\beligible for (?:a )?(?:full )?(?:returns?|refunds?)\b",
    r"\b(?:this|that|it|your \w+|such an? \w+) (?:is|are|falls|would be)"
    r" (?:\w+ )?(?:covered|under)\b",
    r"\b(?:this|that|it|which) (?:is|sounds like|looks like|means it is) (?:an? )?(?:\w+ )?"
    r"(?:fault\w*|defect\w*)\b",
)

# A question that describes a fault or a condition is different: any answer sounds like a
# verdict on it. It passes only if it leaves the decision to the team and gives no verdict.
_CONDITION = _any(
    r"\b(?:broken?|damag\w*|fault\w*|defect\w*|scratch\w*|crack\w*|missing|wobbl\w*|short(?:er)?"
    r"|bent|stain\w*|used|dent\w*|loose|wrong|opened|assembled|worn|chipped|torn|dirty|marks?"
    r"|crooked|holes?|fell|split|warped|peel\w*)\b",
)
_VERDICT = _any(
    r"^\W*(?:yes|no|yeah|sure|of course|absolutely|certainly)\b",
    r"\byou (?:can|could|may|cannot|can't|can not) (?:\w+ )?(?:return|send back|exchange)"
    r" (?:it|this|that|them|such|the)\b",
    r"\b(?:it|this|that|such an? \w+) (?:can|could|may|cannot|can't) (?:\w+ )?be"
    r" (?:returned|refunded|exchanged|sent back)\b",
    r"\b(?:such(?! as\b)|this|these|those)\b",
    r"\b(?:is|are) an? (?:\w+ )?(?:fault|defect)\b",
    r"\bthat (?:meets|falls|is)\b",
)
_TEAM_DECIDES = re.compile(
    r"\b(?:team|person|colleague)\b[^.!?]*\b(?:decid\w*|check\w*|look\w*|assess\w*)\b",
    re.IGNORECASE,
)


def _plain(text: str) -> str:
    return " ".join(text.replace("’", "'").split())


def request_intent(message: str, sensitive_intents: frozenset[str]) -> str | None:
    """The intent of a clear request in the message, or None. Independent of the model."""
    text = _plain(message)
    for intent, pattern in _REQUESTS.items():
        if intent in sensitive_intents and pattern.search(text):
            return intent
    return None


def about_returns(message: str) -> bool:
    return bool(_TOPIC.search(_plain(message)))


def _only_questions(text: str) -> bool:
    if len(text.split()) > _MAX_WORDS:
        return False
    sentences = re.split(r"[.?!;:\n]+|\s[-\u2013\u2014]+\s", text)
    sentences = [_GREETING.sub("", s.strip(" ,")) for s in sentences]
    sentences = [s for s in sentences if s]
    for sentence in sentences:
        commas_allowed = 1 if _IF_CLAUSE.match(sentence) else 0
        if not _QUESTION.match(sentence) or sentence.count(",") > commas_allowed:
            return False
    return bool(sentences)


def is_rule_question(message: str) -> bool:
    """Is this certainly only about the rules? Everything uncertain is False."""
    text = _plain(message)
    return bool(
        _TOPIC.search(text)
        and _only_questions(text)
        and not _OWN_CASE.search(text)
        and not any(pattern.search(text) for pattern in _REQUESTS.values())
    )


# Added to every answer about the rules. The quoted words always pass `request_intent`.
OFFER_PERSON = (
    "To return something now, write “I want to return something” and a person takes over."
)


def decides_case(question: str, answer: str) -> bool:
    """Does the answer promise a refund, or judge a fault or condition, instead of stating a
    rule from the pages?"""
    text = _plain(answer.replace("*", ""))
    if _PROMISE.search(text):
        return True
    # "Our team decides whether it counts as a fault" judges nothing.
    rules = re.sub(
        r"\b(?:whether|decides? if)\b[^.,;!?]*", "decides", text, flags=re.IGNORECASE
    )
    if _JUDGEMENT.search(rules):
        return True
    described = {word.lower() for word in _CONDITION.findall(_plain(question))}
    if not described:
        return False
    if not _TEAM_DECIDES.search(text) or _VERDICT.search(rules):
        return True
    # Naming the described condition outside a quoted rule ("unless they are faulty") means
    # that the rule was applied to it.
    rules = re.sub(r"\b(?:unless|if) (?:it|they) (?:is|are) \w+", "", rules, flags=re.IGNORECASE)
    words = re.findall(r"[a-z]+", rules.lower().replace("you used", ""))
    return any(word.startswith(stem[:5]) for word in words for stem in described)
