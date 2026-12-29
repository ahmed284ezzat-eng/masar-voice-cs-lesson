"""Turn what the learner said into an answer.

The recogniser returns free text: "عشرة", "اتنين", "الاجابة رقم 2", or a
request to hear the question again. This module normalises the Arabic
(diacritics, alef and ya forms, Arabic-Indic digits) and scores the text
against the three options of the open question.

It is a direct port of the matcher in the original web lesson, so the same
words are understood in the same way.
"""

import re

DIACRITICS = re.compile(r"[\u064B-\u0652\u0670\u0640\u06D6-\u06ED]")
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"

# Spoken ordinals for "the first / second / third answer".
ORDINALS = [
    ["واحد", "اول", "اولي", "1"],
    ["اتنين", "اثنين", "التانيه", "تانيه", "2"],
    ["تلاته", "ثلاثه", "تالت", "3"],
]

REPEAT_ANYWHERE = re.compile(
    r"(مش فاهم|مش سامع|مش سمعت|مسمعتش|مش عارف|معرفش|معلش|مش واضح|كرر|اعد|عيد)"
)
REPEAT_ONLY = re.compile(r"^(تاني|تاني كده|تاني لو سمحت|تاني بقي)$")


def normalize(text):
    s = str(text or "")
    s = DIACRITICS.sub("", s)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
    s = s.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    s = "".join(str(ARABIC_DIGITS.index(ch)) if ch in ARABIC_DIGITS else ch for ch in s)
    s = re.sub(r"[^\w\s]", " ", s, flags=re.UNICODE)
    s = s.replace("_", " ")
    return re.sub(r"\s+", " ", s).strip()


def interpret(raw, question):
    """Return {'type': 'none'|'repeat'|'answer'|'ambiguous', 'index': int}.

    'ambiguous' means two options scored the same; the caller takes 'index'
    as the best guess, exactly like the web lesson did.
    """
    text = normalize(raw)
    if not text:
        return {"type": "none"}
    if REPEAT_ONLY.match(text):
        return {"type": "repeat"}
    if REPEAT_ANYWHERE.search(text) and len(text) < 40:
        return {"type": "repeat"}

    options = question["options"]
    keys = question.get("keys", [])
    candidates = []
    for index in range(len(options)):
        for ordinal in ORDINALS[index]:
            candidates.append({"option": index, "keyword": normalize(ordinal), "weight": 7})
        for key in (keys[index] if index < len(keys) else []):
            candidates.append({"option": index, "keyword": normalize(key), "weight": 4})
    # Longer phrases first, so "خمسه عشر" wins over "خمسه".
    candidates.sort(key=lambda c: len(c["keyword"]), reverse=True)

    work = " %s " % text
    scores = [0] * len(options)
    for cand in candidates:
        keyword = cand["keyword"]
        if not keyword:
            continue
        weight = cand["weight"] + min(4, len(keyword) / 3.0)
        whole = " %s " % keyword
        if whole in work:
            scores[cand["option"]] += weight
            work = work.replace(whole, " ")
        elif len(keyword) >= 4 and keyword in work:
            # A word with an article or a prefix attached: weaker, but still counted.
            scores[cand["option"]] += weight * 0.6
            work = work.replace(keyword, " ")

    best, best_score, tie = -1, 0.0, False
    for index, score in enumerate(scores):
        if score > best_score:
            best, best_score, tie = index, score, False
        elif score == best_score and score > 0:
            tie = True
    if best < 0:
        return {"type": "none"}
    if tie:
        return {"type": "ambiguous", "index": best}
    return {"type": "answer", "index": best}
