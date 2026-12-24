"""Quick notes: notes with no notes model, no key and no download.

Everything here is picked from the transcript by rules, in the words that were
said, so it is instant and cannot invent anything. It is what a new Cora uses
until the user connects an AI provider or downloads a notes model. English,
romanized Hindi-English and Devanagari; other languages get the topics only.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from .common import format_ts
from .vocabulary import _COMMON_WORDS

MODEL = "quick"
ABOUT = "Quick notes, picked from the transcript without AI. For written notes, connect an AI provider or download a notes model in Settings."
NONE = "- None noted."
GENERIC = re.compile(r"^(participant|speaker|unknown|someone|you)\b", re.I)

_TASK = re.compile(
    r"\b(i will|i'll|i’ll|we will|we'll|we’ll|i need to|i have to|can you|could you|please (send|share|check|review|forward|update|add|call|book|fix)|"
    r"i want you to|follow up (with|on)|remind me|(kar|bhej|dekh|bata|bana) (dunga|dungi|denge|lunga|lungi|lenge)|karunga|karungi|karenge|bhejunga|bhejungi|bhejenge|dekhunga|dekhungi|bataunga|bataungi|"
    r"(kar|bhej|bata|bana) (do|dena|dijiye))\b"
    r"|(कर|भेज|देख|बता|बना) ?(दूंगा|दूँगा|दूंगी|दूँगी|देंगे|लूंगा|लूँगा|लूंगी|लूँगी|दो|देना|दीजिए)|करूंगा|करूँगा|करूंगी|करूँगी|करेंगे", re.I)
# Hindi says who will do it in the verb's ending: likh dungi, bhejunga, लिख दूंगी. A letter there is also
# a vowel sign, which \b does not count as one: _L and _R mark a word's edges in both scripts.
_L, _R = r"(?<![\w\u0900-\u0963])", r"(?![\w\u0900-\u0963])"   # \u0964 is the full stop
_DO = (r"(?:kar|bhej|dekh|bata|bana|likh|laga|rakh|bhar|dikha|samjha|sambhal|nikal|hata|jod|mangwa|mangva|kharid|khareed|puch|pooch|karwa|karva|de|le|"
       r"कर|भेज|देख|बता|बना|लिख|लगा|रख|भर|दिखा|समझा|संभाल|सँभाल|निकाल|हटा|जोड़|मंगवा|मँगवा|खरीद|ख़रीद|पूछ|करवा|दे|ले)")
_HI_I = re.compile(_L + r"(?:" + _DO + r"\s?(?:dunga|dungi|doonga|doongi|lunga|lungi|loonga|loongi|दूंगा|दूँगा|दूंगी|दूँगी|लूंगा|लूँगा|लूंगी|लूँगी)|"
                   + _DO + r"(?:unga|ungi|oonga|oongi|ूंगा|ूँगा|ूंगी|ूँगी|ऊंगा|ऊँगा|ऊंगी|ऊँगी)|(?:dunga|dungi|दूंगा|दूँगा|दूंगी|दूँगी))" + _R, re.I)
_HI_WE = re.compile(_L + _DO + r"\s?(?:denge|lenge|enge|देंगे|लेंगे|ेंगे|एंगे|एँगे)" + _R, re.I)
_HI_ASK = re.compile(_L + _DO + r"(?:\s?(?:do|dena|dijiye|dijiyega|lo|lena|lijiye|दो|देना|दीजिए|दीजिएगा|लो|लेना|लीजिए)|(?:iye|iyega|िए|िएगा))" + _R, re.I)
# "Dekhiye," and "dekhenge" are said the way "look" and "we'll see" are.
_HI_TALK = re.compile(_L + r"(?:dekhiye|dekhenge|dekh lenge|dekh lo|maan lo|देखिए|देखेंगे|देख लेंगे|देख लो|मान लो)" + _R, re.I)
_HI_THEY = re.compile(_L + _DO + r"\s?(?:dega|degi|lega|legi|ega|egi|देगा|देगी|लेगा|लेगी|ेगा|ेगी|एगा|एगी)" + _R, re.I)
_HI_TO = re.compile(r"(?:^|, )(?P<who>[A-Z][\w-]+)(?: ji| bhai)?,? (?:aap|tum|tu|zara|please)\b")
# What the call turned down is as much an outcome as what it chose.
_AGAINST = re.compile(
    r"\bwe(?:(?:’|')ve| have)? (?:decided|agreed) (?:not to|against)\b|\bwe (?:will not|won(?:’|')t|are not going to|aren(?:’|')t going to) "
    r"(?:do|use|launch|support|ship|include|add|build|change|hire|buy|sign|renew|move|go with)\b|"
    r"^(?:no,? )?not in this (?:release|version|quarter|sprint|phase)\b|"
    + _L + r"(?:nahi|nahin|नहीं) (?:karenge|lenge|denge|rakhenge|chhodenge|chodenge|banayenge|bhejenge|करेंगे|लेंगे|देंगे|रखेंगे|छोड़ेंगे|बनाएंगे|भेजेंगे)" + _R
    + r"|" + _L + r"(?:is|iss|इस) (?:release|version|quarter|sprint|phase|hafte|mahine|saal|रिलीज़|रिलीज|वर्जन|वर्ज़न|हफ्ते|हफ़्ते|महीने|साल) (?:mein|me|main|में) (?:nahi|nahin|नहीं) (?:hoga|hogi|होगा|होगी)" + _R, re.I)
_IF = re.compile(r"\b(if|unless|agar|when|once|as soon as)\b|अगर|जब", re.I)
_UNLESS = re.compile(r"\b(until|unless|if|jab tak|agar|maybe|perhaps|might|shayad)\b|\?$|जब तक|अगर|शायद", re.I)
_ASKED = re.compile(r"\b(can you|could you|please|i want you to|(kar|bhej|bata|bana) (do|dena|dijiye))\b|(कर|भेज|बता|बना) ?(दो|देना|दीजिए)", re.I)
_SMALL_TALK = re.compile(r"\b(i'll|i’ll|i will|we'll|we’ll|we will) (be (right )?back|be late|see|go (first|ahead)|start (with|by|off)|(share|stop sharing) my screen|stop sharing|drop off|jump|hop|join|say|be honest|see you|talk to you|let you go|wait)\b"
                         r"|\bcan you (hear|see) (me|my|it|this)\b", re.I)
_DECIDED = re.compile(
    r"\b(we (have )?(decided|agreed)|we(’|')ve (decided|agreed)|it(’|')?s (decided|final|agreed)|let(’|')?s go with|we(’|')?(ll| will) go with|"
    r"we are going with|we(’|')re going with|agreed to|(final|tay|decide) (kar|ho) (diya|liya|gaya|lete))\b"
    r"|(तय|फाइनल|फ़ाइनल) (कर|हो) ?(दिया|लिया|गया|लेते)", re.I)
_NOT = re.compile(r"\b(not|never|nahi|nahin)\b|n(’|')t\b|नहीं", re.I)
_MAYBE = re.compile(r"\b(if|maybe|perhaps|might|should|unless|agar|shayad)\b|\?$|अगर|शायद", re.I)
_TOGETHER = re.compile(r"\b(we will|we(’|')ll|(kar|bhej|dekh|bata|bana)? ?(denge|lenge)|karenge|bhejenge)\b|देंगे|करेंगे", re.I)
_NOT_A_PERSON = re.compile(r"^(the|a|an|our|your|their|his|her|my|each|every|no)\b|\b(client|customer|vendor|team|company|office|legal|finance|hr|sales|marketing|support|engineering|management|server|app|system|project|meeting)s?$", re.I)
_THIRD = re.compile(r"\b(?P<who>[A-Z][\w-]+(?: [A-Z][\w-]+)?) (?:will|is going to) (?!be\b|have\b|not\b|never\b)\w+")
_CALLED = re.compile(r"^(?:(?:okay|ok|so|and|hey|hi|yes|great),? )?(?P<who>[A-Z][\w-]+),? (?:can|could) you\b|^(?P<who2>[A-Z][\w-]+), please\b")
_WONDER = re.compile(r"\b(can|could) you (believe|imagine|guess|see|hear)\b", re.I)
_NOT_A_NAME = {"it", "this", "that", "there", "they", "he", "she", "we", "you", "who", "what", "which", "everyone", "someone", "nobody", "nothing"}
_CALENDAR = set("monday tuesday wednesday thursday friday saturday sunday january february march april june july august september october november december".split())
_OPEN_REPLY = re.compile(r"\b(not sure|don(’|')t know|no idea|let me check|need to check|will check|find out|get back to you|pata nahi|dekhna padega|check kar)\b|पता नहीं|देखना पड़ेगा", re.I)
_DUE = re.compile(r"\b(?:by |on |before |till )?((?:next |this )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|tomorrow|tonight|today|"
                  r"next (?:week|month)|end of (?:the )?(?:day|week|month)|eod|\d{1,2}(?:st|nd|rd|th)? (?:of )?(?:january|february|march|april|june|july|august|september|october|november|december)|"
                  r"(?:january|february|march|april|june|july|august|september|october|november|december) \d{1,2})\b", re.I)
# The same days in Hindi, in either script, and English ones spelled in Hindi letters as the speech model writes them.
_DAYS = {"Monday": "somwar|somvar|सोमवार|मंडे|मन्डे", "Tuesday": "mangalwar|mangalvar|मंगलवार|ट्यूजडे|ट्यूज़डे", "Wednesday": "budhwar|budhvar|बुधवार|वेडनेसडे|वेडनसडे",
         "Thursday": "guruwar|guruvar|गुरुवार|गुरूवार|थर्सडे", "Friday": "shukrawar|shukravar|शुक्रवार|फ्राइडे|फ्राईडे", "Saturday": "shaniwar|shanivar|शनिवार|सैटरडे",
         "Sunday": "raviwar|ravivar|itwar|itvar|रविवार|इतवार|संडे", "next week": "(?:agle|अगले) (?:hafte|हफ्ते|हफ़्ते|सप्ताह)", "next month": "(?:agle|अगले) (?:mahine|महीने)",
         "in two days": "parso|parson|परसों", "today": "aaj|आज", "tomorrow": "kal|कल"}
_HI_DAYS = [(day, re.compile(_L + f"(?:{said})" + _R, re.I)) for day, said in _DAYS.items()]
_STOP = _COMMON_WORDS | set(
    "about after again all any because been before being both but come could doing done down each even every from get gets getting give goes "
    "going gone gonna good got great guess into know last less look looking lot made make making many maybe mean more most much need needs "
    "never next nice nothing one only other out over people please point possible probably put quite really said same say saying see seems "
    "some someone something sorry still stuff sure take talk tell than them these thing things think those time today tomorrow too try "
    "trying two under until use used using very want wants was way week were which while who with work working yes yet able actually "
    "already always anything basically bit call different exactly first fine hear kind little meeting new okay part question three "
    "hai hain haan nahi nahin kya aur toh bhi mein main mera meri mujhe hum aap tum yeh woh voh iska uska isko usko karna karo kar "
    "raha rahe rahi tha thi the hoga hogi gaya gayi abhi phir agar lekin matlab achha accha theek thik sab kuch koi kaise kahan kyun "
    "chahiye bhej bhejo dena dijiye laga bana unko unke inka inko jaldi woh hoon hun aaj hafte mahine log dunga dungi denge karenge karunga karungi "
    "चाहिए भेज दूंगा दूंगी देंगे करेंगे करूंगा करूंगी आज कल हमें मुझे "
    "wala wali wale liye saath baat bhai yaar jaise pehle baad unka apna apne bahut thoda "
    "है हैं हाँ हां नहीं क्या और तो भी में मैं मेरा मेरी मुझे हम आप तुम यह ये वह वो का की के को से पर ने कर रहा रहे रही था थी थे होगा गया गई अभी फिर "
    "अगर लेकिन मतलब अच्छा ठीक सब कुछ कोई कैसे कहाँ क्यों वाला लिए साथ बात एक इस उस जो कि ही हो".split())
_WORD = re.compile(r"[^\W\d_](?:[^\W_]|[\u0900-\u097F'’-])*", re.U)


SAME_LINE_S = 15.0
SAID = 120   # the most of one line the opening repeats
_TASK_VERB = re.compile(r"\b(send|share|check|review|forward|update|add|call|book|fix|handle|write|prepare|draft|order|set up|follow|schedule|finish|make|create|"
                        r"talk|ask|get|bring|test|build|deploy|look|take|do|confirm|arrange|organi[sz]e|pay|sign|submit|email|message)\b", re.I)


def _seconds(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    total = 0.0
    try:
        for part in str(value or "0").replace(",", ".").split(":"):
            total = total * 60 + float(part or 0)
    except ValueError:
        return 0.0
    return total


def _clock(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600}:{whole // 60 % 60:02d}:{whole % 60:02d}" if whole >= 3600 else format_ts(seconds)


def _words(text: str) -> list[str]:
    out = []
    for word in _WORD.findall(text):
        word = re.sub(r"(’|')(s|re|ve|ll|d|m|t)$", "", word, flags=re.I)
        if len(word) >= 3 and word.lower() not in _STOP and "'" not in word and "’" not in word:
            out.append(word)
    return out


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?।])\s+", text) if s.strip()]


def _due(text: str) -> str:
    found = _DUE.search(text)
    return found.group(1) if found else next((day for day, said in _HI_DAYS if said.search(text)), "")


_CUE = re.compile(r"(?:,| and| so| but)?\s+(?=(?:we (?:have )?(?:decided|agreed)|i will|i(?:’|')ll)\b)", re.I)
_LEANS = re.compile(r"\b(that|what|which|think|hope|guess|sure|because|than|as|how|where|why|or)$", re.I)


def _clauses(sentence: str) -> list[str]:
    """Speech models leave full stops out: "… fails I will fix it by Thursday we decided to …" says three things."""
    out, at = [], 0
    for cut in _CUE.finditer(sentence):
        first, rest = sentence[at:cut.start()], sentence[cut.end():]
        if len(first.split()) >= 5 and len(rest.split()) >= 4 and not (_IF.search(first) or _UNLESS.search(first) or _LEANS.search(first)):
            out.append(first)
            at = cut.end()
    return out + [sentence[at:]]


_FILLER = re.compile(r"^(?:(?:okay|ok|so|and|yes|yeah|yep|no|sure|great|right|alright|well|then|thanks|theek hai|thik hai|haan|nahi|achha|accha|toh|"
                     r"ठीक है|हाँ|हां|नहीं|अच्छा|तो)(?:,\s*|\s+(?=(?:i|we|main|hum|मैं|हम)\b)))+", re.I)
_MINE = re.compile(r"\b(i|my|me|mine|myself|we|us|our|you|your)\b|\b(?:i|we|you)(?:’|')", re.I)


def _promise(task: dict[str, str]) -> str:
    """A task for the opening lines: "Ravi will fix …" where that only moves the name, else the words as said."""
    text = _short(_FILLER.sub("", task["text"]).strip(), SAID)
    said = re.match(r"(?:i will|i(?:’|')ll) (.+)$", text, re.I)
    named = task["owner"] != "unassigned"
    if said and named and not _MINE.search(said[1]):
        return f"{task['owner']} will {said[1].rstrip('.!।')}"
    due = f" ({task['due']})" if task["due"] and task["due"].lower() not in text.lower() else ""
    return f"{task['owner'] + ': ' if named else ''}“{text.rstrip('.।')}”{due}"


def _outcome(text: str) -> str:
    text = _short(_FILLER.sub("", text).strip(), SAID).rstrip(".!।")
    said = re.match(r"we(?: have|(?:’|')ve)? (?:decided|agreed) (?:to|on) (.+)$", text, re.I)
    return said[1] if said and not _MINE.search(said[1]) else f"“{text}”"


def _opening(label: str, items: list[str], limit: int) -> str:
    items = list(dict.fromkeys(items))
    more = f"; and {len(items) - limit} more below" if len(items) > limit else ""
    return f"\n\n**{label}:** {'; '.join(items[:limit])}{more}." if items else ""


def _short(text: str, limit: int = 220) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _topics(turns: list[dict[str, Any]], count: int, names: set[str], everywhere: Counter | None = None) -> list[str]:
    """The words these turns come back to; with `everywhere`, those that set them apart from the rest of the call."""
    seen, spelled = Counter(), {}
    for turn in turns:
        for word in _words(turn["text"]):
            key = word.lower()
            if key in names or key in _CALENDAR:
                continue
            seen[key] += 1
            spelled.setdefault(key, Counter())[word] += 1
    score = {k: (n * n / everywhere[k] if everywhere else n) * (1 + min(len(k), 9) / 9) for k, n in seen.items() if n >= 2}
    best = sorted(score, key=lambda k: (-score[k], k))[:count]
    return [spelled[k].most_common(1)[0][0] for k in best]


def _names(turns: list[dict[str, Any]]) -> list[str]:
    """Names said more than once with a capital inside a sentence (a first word is capital anyway)."""
    found: Counter = Counter()
    lower: Counter = Counter()
    for turn in turns:
        for sentence in _sentences(turn["text"]):
            words = sentence.split()
            lower.update(w.strip(".,!?;:").lower() for w in words if w[:1].islower())
            pairs = re.match(r"[A-Z][\w&-]+(?: [A-Z][\w&-]+){1,2}", sentence)  # a first word counts with a capital after it
            rest = sentence if pairs else " ".join(words[1:])
            for phrase in re.findall(r"(?:[A-Z][\w&-]+)(?: [A-Z][\w&-]+){0,2}", rest):
                if len(phrase) >= 3 and phrase.lower() not in _STOP and phrase.lower() not in _CALENDAR:
                    found[phrase] += 1
    return [name for name, n in found.most_common() if n >= 2 and lower[name.lower()] == 0][:8]


def _length(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "under a minute"
    if minutes < 60:
        return f"{minutes} minute{'' if minutes == 1 else 's'}"
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest} min" if rest else f"{hours} h"


def _listed(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def quick_notes(segments: list[dict[str, Any]], user_notes: str = "") -> dict[str, Any]:
    """The notes shape of notes.generate_enhanced_notes, from transcript lines alone."""
    turns = [dict(who=s.get("speaker_name") or "Someone", text=s["text"].strip(), at=_seconds(s.get("start")), end=_seconds(s.get("end")))
             for s in segments if (s.get("text") or "").strip()]
    if not turns:
        return {"title": "", "overview": "No speech was detected in this recording.", "action_items_md": NONE, "decisions_md": NONE,
                "timeline_md": NONE, "open_questions_md": NONE, "key_entities_md": NONE, "keywords": []}
    talk: Counter = Counter()
    for turn in turns:
        talk[turn["who"]] += len(turn["text"])
    people = [name for name, _ in talk.most_common()]
    name_words = {w.lower() for p in people for w in p.split()}

    tasks: list[dict[str, str]] = []
    decided: list[tuple[str, str]] = []   # what was said, and the line for the notes
    against: list[tuple[str, str]] = []
    questions: list[tuple[str, str]] = []
    heard: dict[str, float] = {}   # a line both tracks caught (a loudspeaker) is one line

    def on_the_call(name: str) -> str | None:
        return next((p for p in people if name.lower() in (p.lower(), p.split()[0].lower())), None)

    for i, turn in enumerate(turns):
        for sentence in (c for whole in _sentences(turn["text"]) for c in _clauses(whole)):
            size = len(sentence.split())
            said = " ".join(re.findall(r"[\w\u0900-\u097F]+", sentence.lower()))
            again = turn["at"] - heard.get(said, -math.inf) <= SAME_LINE_S
            heard[said] = turn["at"]
            if again:
                continue
            line = _short(sentence)
            noted = (line, f"- {line} ({turn['who']}, {_clock(turn['at'])})")
            third = _THIRD.search(sentence)
            if third and (third["who"].lower() in _STOP | _NOT_A_NAME | _CALENDAR or not _TASK_VERB.search(sentence)):
                third = None
            first = sentence.split()[0].strip(",") if size else ""
            other = on_the_call(first) if _HI_THEY.search(sentence) and not sentence.endswith("?") else None   # "Ravi sheet bhej dega"
            hindi = not _HI_TALK.search(sentence) and (_HI_I.search(sentence) or _HI_WE.search(sentence) or _HI_ASK.search(sentence))
            if size >= 3 and _AGAINST.search(sentence) and not _UNLESS.search(sentence):
                before = _sentences(turns[i - 1]["text"])[-1:] if i and re.match(r"(no,? )?not in this", sentence, re.I) else []
                if before and before[0].endswith("?"):   # "What about the lanterns?" "Not in this release."
                    line = _short(f"{before[0]} {line}")
                against.append((line, f"- {line} ({turn['who']}, {_clock(turn['at'])})"))
            elif size >= 4 and _DECIDED.search(sentence) and not (_NOT.search(sentence) or _MAYBE.search(sentence)):
                decided.append(noted)
            elif size >= 4 and (_TASK.search(sentence) or third or other or hindi and not sentence.endswith("?")) and not (
                    _SMALL_TALK.search(sentence) or _WONDER.search(sentence) or _NOT.search(sentence)):
                called = _CALLED.search(sentence)
                asked = _HI_TO.search(sentence)
                named = third["who"] if third else called and (called["who"] or called["who2"]) or asked and asked["who"]
                if other:
                    owner = other
                elif named:   # someone on the call by their full name; "The Client will send it" names no owner
                    owner = on_the_call(named) or ("unassigned" if _NOT_A_PERSON.search(named) or named.lower() in _STOP | _NOT_A_NAME else named)
                elif _ASKED.search(sentence) or _TOGETHER.search(sentence) or _HI_WE.search(sentence) or _HI_ASK.search(sentence) and not _HI_I.search(sentence) \
                        or GENERIC.match(turn["who"]) and turn["who"] != "You":
                    owner = "unassigned"
                else:
                    owner = turn["who"]
                tasks.append({"text": line, "owner": owner, "due": _due(sentence)})
            elif size >= 4 and sentence.endswith("?") and not _SMALL_TALK.search(sentence):
                reply = next((t for t in turns[i + 1:i + 3] if t["who"] != turn["who"]), None)
                if reply is None or _OPEN_REPLY.search(reply["text"]):
                    questions.append(noted)
    decisions = [md for _, md in decided] + [md for _, md in against]

    start, end = turns[0]["at"], max(max(t["end"], t["at"]) for t in turns)
    parts = max(1, min(8, round((end - start) / 300)))
    everywhere = Counter(w.lower() for t in turns for w in _words(t["text"]))
    timeline = []
    for part in range(parts):
        low, high = (start + (end - start) * k / parts for k in (part, part + 1))
        inside = [t for t in turns if low <= t["at"] < high or part == parts - 1 and t["at"] >= high]
        topics = _topics(inside, 4, name_words, everywhere)
        if topics:
            timeline.append(f"- **{_clock(inside[0]['at'])}** — {', '.join(topics)}")

    main = _topics(turns, 5, name_words)
    who = f"{_listed(people[:5])}{' and others' if len(people) > 5 else ''} spoke" if len(people) > 1 else f"{people[0]} spoke"
    overview = f"{who} for {_length(end - start)}." + (f" Mentioned most: {_listed(main)}." if main else "")
    # The last word on a matter is the one that counts; tasks someone took, and by when, come first.
    overview += _opening("Decided", [_outcome(text) for text, _ in decided[-3:]], 3) + _opening("Turned down", [_outcome(text) for text, _ in against[-2:]], 2)
    overview += _opening("To do", [_promise(t) for t in sorted((t for t in tasks if not _IF.search(t["text"])), key=lambda t: (t["owner"] == "unassigned", not t["due"]))], 4)
    overview += _opening("Still open", [f"“{_short(text, SAID)}”" for text, _ in questions], 3).replace("?”.", "?”") + "\n\n" + ABOUT
    named = [p for p in people if not GENERIC.match(p)]
    entities = _names(turns)
    mine = [line.strip(" -*\t") for line in user_notes.splitlines() if line.strip(" -*\t")]
    decisions = [f"- Your note: {_short(line)}" for line in mine] + decisions

    def section(lines: list[str], limit: int) -> str:
        lines = list(dict.fromkeys(lines))
        more = [f"- {len(lines) - limit} more in the transcript."] if len(lines) > limit else []
        return "\n".join(lines[:limit] + more) or NONE

    return {
        "title": f"Call with {_listed(named[:3])}" if named and len(people) > 1 else "",
        "overview": overview,
        "action_items_md": section([f"- {t['text']} (Owner: {t['owner']}{', Due: ' + t['due'] if t['due'] else ''})" for t in tasks], 15),
        "decisions_md": section(decisions, 10 + len(mine)),
        "timeline_md": "\n".join(timeline) or NONE,
        "open_questions_md": section([md for _, md in questions], 8),
        "key_entities_md": section([f"- {e}" for e in entities], 8),
        "keywords": entities,
    }
