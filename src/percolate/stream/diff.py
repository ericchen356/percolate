"""Keeps only the new text of a page version (context doc §11.2).

Page versions already hold extracted text, so there is no HTML clean-up here. Anything
doubtful is kept: a wasted judge call costs less than a lost alert.
"""

import re

from percolate.config import Diff

_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_WEEKDAY = r"(?:mon|tue|tues|wed|wednes|thu|thur|thurs|fri|sat|satur|sun)(?:day)?\.?"
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_DATE = (
    rf"(?:{_WEEKDAY},? )?(?:{_MONTH} {_DAY}(?:,? \d{{4}})?|{_DAY} {_MONTH}(?:,? \d{{4}})?|"
    r"\d{4}-\d{2}-\d{2}|\d{1,2}[/.]\d{1,2}[/.]\d{2,4})"
)
_TIME = r"\d{1,2}(?::\d{2}(?::\d{2})?(?: ?[ap]\.?m\.?)?| ?[ap]\.?m\.?)(?: \(?[a-z]{2,4}\)?)?"
_AGO = r"(?:\d+|an?) (?:second|sec|minute|min|hour|hr|day|week|month|year)s? ago"
_LABEL = r"(?:(?:last |first )?(?:updated|published|posted|modified|edited)(?: on| at)?:? )?"
_WHEN = rf"{_LABEL}(?:{_AGO}|{_DATE}(?:,? (?:at )?{_TIME})?|{_TIME}(?:,? (?:on )?{_DATE})?)"
_NUMBER = r"\d[\d.,]*[km]?"
_COUNTED = r"(?:view|comment|share|like|read|follower|reaction|repl)(?:s|y|ies)?"
_COUNTER = rf"{_NUMBER} (?:{_COUNTED}|min(?:ute)?s? read)|{_COUNTED}:? \(?{_NUMBER}\)?"

# Bylines need capital letters, so this one is matched with case.
_WORD = r"(?:[A-Z]\.|[A-Z][\w'’-]+)"
_NAME = rf"{_WORD}(?: (?:{_WORD}|de|del|der|van|von|bin|al|la)){{1,4}}"
_ROLE = r"(?:[\w ]*(?:writer|reporter|correspondent|editor|journalist|columnist|contributor))"
_BYLINE = re.compile(rf"By {_NAME}(?:(?:,| and|, and| &) {_NAME})*(?:,? (?i:{_ROLE}))?")

# Two of these can be one letter apart ("eight" and "eighty"), and that is news, not a typo fix.
_NUMBER_WORDS = frozenset(
    """zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen
    fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty
    ninety hundred hundreds thousand thousands million millions billion billions trillion
    trillions dozen dozens first second third fourth fifth sixth seventh eighth ninth tenth
    single double triple""".split()
)

_WHEN_OR_COUNTER = re.compile(rf"{_WHEN}|{_COUNTER}", re.IGNORECASE)
_TRAILING_DATE = re.compile(rf",? {_WHEN}$", re.IGNORECASE)
_SEPARATOR = re.compile(r"\s*[|•·–—]\s*|\s+-\s+")


class BlockDiffer:
    """Compares paragraphs. A block is new if the old version does not hold the same words."""

    def __init__(self, config: Diff) -> None:
        self._min_block_words = config.min_block_words
        self._typo_min_letters = config.typo_min_letters

    def diff(self, old: str | None, new: str) -> str | None:
        blocks = _blocks(new)
        if old is None:
            return "\n".join(blocks) or None
        before = _blocks(old)
        # Only a block that is gone can have been corrected into a new one.
        gone = [block for block in before if block not in blocks]
        kept = [
            block
            for block in blocks
            if block not in before
            and not self._is_noise(block)
            and not any(self._is_typo_fix(was, block) for was in gone)
        ]
        return "\n".join(kept) or None

    def _is_noise(self, block: str) -> bool:
        if len(block.split()) >= self._min_block_words:
            return False
        return all(_is_date_counter_or_byline(part) for part in _SEPARATOR.split(block))

    def _is_typo_fix(self, old: str, new: str) -> bool:
        """True if every changed word is long, lower case and one edit away from the old one.

        Known gap: two real words one edit apart, such as "casual" and "causal".
        """
        a, b = old.split(" "), new.split(" ")
        if len(a) != len(b):
            return False
        return all(self._is_typo(x, y) for x, y in zip(a, b, strict=True) if x != y)

    def _is_typo(self, old: str, new: str) -> bool:
        (before, x, after), (before_new, y, after_new) = _bare(old), _bare(new)
        return (
            (before, after) == (before_new, after_new)
            and all(w.isalpha() and w.islower() for w in (x, y))
            and min(len(x), len(y)) >= self._typo_min_letters
            and x[0] == y[0]
            and not (x in _NUMBER_WORDS and y in _NUMBER_WORDS)
            and _one_edit_apart(x, y)
        )


def _blocks(text: str) -> list[str]:
    squashed = (" ".join(block.split()) for block in text.split("\n"))
    return [block for block in squashed if block]


def _bare(word: str) -> tuple[str, str, str]:
    """Split a word into leading punctuation, the word itself and trailing punctuation."""
    core = re.sub(r"^\W+|\W+$", "", word)
    start = word.index(core) if core else 0
    return word[:start], core, word[start + len(core) :]


def _one_edit_apart(a: str, b: str) -> bool:
    """One letter added, removed or replaced, or two neighbours swapped."""
    if len(a) > len(b):
        a, b = b, a
    i = next((n for n, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), len(a))
    if len(a) < len(b):
        return a[i:] == b[i + 1 :]
    swapped = a[i : i + 2] == b[i : i + 2][::-1] and a[i + 2 :] == b[i + 2 :]
    return a[i + 1 :] == b[i + 1 :] or swapped


def _is_date_counter_or_byline(part: str) -> bool:
    if _WHEN_OR_COUNTER.fullmatch(part) or _BYLINE.fullmatch(part):
        return True
    return bool(_BYLINE.fullmatch(_TRAILING_DATE.sub("", part)))
