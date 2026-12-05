"""Consent at the start of every nearby-live call (cannot be disabled).

The agent speaks a fixed, uninterruptible opening that says it is an AI assistant and asks for
30 seconds. Nothing about the medicine is asked until the shop clearly says yes. This module is the
pure, deterministic part: it classifies what the shop said and decides the next step. The pipeline
(`app/voice/consent_filter.py`) holds the timers and speaks the lines.

    yes                      -> PROCEED      (ask about the medicine)
    no / busy / later / "don't call" -> DECLINE  (sorry, thanks, hang up, tile "Declined",
                                                  number added to the do-not-call list)
    unclear or silence, twice -> NO_CONSENT  (polite goodbye, tile "No consent")
    IVR prompt, or sound without words for the whole wait -> AUTOMATED (hang up, "Automated line")
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Literal

from app.core.numbers import words
from app.core.verify_rules import AFFIRMATIVE, NEGATIVE

ConsentReply = Literal["yes", "decline", "ivr", "unclear"]

# Seconds the agent waits for a reply after the opening (or after asking again).
CONSENT_REPLY_WAIT_S: Final = 8.0
MAX_CONSENT_MISSES: Final = 2


class ConsentAction(StrEnum):
    WAIT = "wait"
    PROCEED = "proceed"
    ASK_AGAIN = "ask_again"
    DECLINE = "decline"
    NO_CONSENT = "no_consent"
    AUTOMATED = "automated"


# End reasons in packages/contracts/events.schema.json for each way consent can end a call.
END_REASON_FOR: Final[dict[ConsentAction, str]] = {
    ConsentAction.DECLINE: "declined",
    ConsentAction.NO_CONSENT: "no_consent",
    ConsentAction.AUTOMATED: "automated_line",
}

# Words that only mean "go ahead" in a reply to "may I ask?".
_GO_AHEAD: Final[frozenset[str]] = frozenset(
    {
        "boliye",
        "bolo",
        "bolie",
        "बोलिए",
        "बोलिये",
        "बोलो",
        "poochiye",
        "puchiye",
        "pucho",
        "poocho",
        "पूछिए",
        "पूछिये",
        "पूछो",
        "go ahead",
        "tell me",
        "ask",
        "cheppandi",
        "adagandi",
        "చెప్పండి",
        "అడగండి",
        "heli",
        "keli",
        "ಹೇಳಿ",
        "ಕೇಳಿ",
    }
)
CONSENT_YES: Final[frozenset[str]] = AFFIRMATIVE | _GO_AHEAD

# The NEGATIVE read-back lexicon plus busy / later / "don't call" in each language.
_BUSY_LATER_STOP: Final[frozenset[str]] = frozenset(
    {
        "busy",
        "बिज़ी",
        "बिजी",
        "బిజీ",
        "ಬ್ಯುಸಿ",
        "later",
        "baad mein",
        "baad me",
        "बाद में",
        "बाद मे",
        "తర్వాత",
        "తరువాత",
        "ಆಮೇಲೆ",
        "call mat karo",
        "phone mat karo",
        "mat karo",
        "कॉल मत करो",
        "फ़ोन मत करो",
        "फोन मत करो",
        "मत करो",
        "vaddu",
        "వద్దు",
        "beda",
        "ಬೇಡ",
        "don t call",
        "dont call",
        "do not call",
        "not interested",
        "no thanks",
    }
)
CONSENT_DECLINE: Final[frozenset[str]] = NEGATIVE | _BUSY_LATER_STOP

# "na" is also a tag particle ("haan, boliye na" means "yes, go ahead"). It declines only when the
# reply has no yes word in it; every other negative word always declines.
_TAG_PARTICLES: Final[frozenset[str]] = frozenset({"na", "ना"})

# Phone menus, hold messages and network announcements: hang up, no do-not-call entry.
IVR_PHRASES: Final[frozenset[str]] = frozenset(
    {
        "press",
        "dial",
        "प्रेस",
        "दबाएं",
        "दबाएँ",
        "दबाइए",
        "ప్రెస్",
        "నొక్కండి",
        "ಪ್ರೆಸ್",
        "ಒತ್ತಿ",
        "your call is important",
        "please hold",
        "please stay on the line",
        "all our executives",
        "all our lines",
        "this call may be recorded",
        "this call is being recorded",
        "welcome to",
        "the number you have dialled",
        "the number you have dialed",
        "switched off",
        "not reachable",
        "कृपया लाइन पर बने रहें",
        "आप जिस नंबर",
    }
)

_SCRIPT_LANGUAGE: Final = (
    ("ऀ", "ॿ", "hi-IN"),
    ("ఀ", "౿", "te-IN"),
    ("ಀ", "೿", "kn-IN"),
)


def _padded(text: str) -> str:
    return " " + " ".join(words(text)) + " "


def _found(padded: str, phrases: frozenset[str]) -> set[str]:
    return {phrase for phrase in phrases if f" {phrase} " in padded}


def classify_consent(text: str) -> ConsentReply:
    """What a reply to "may I ask about a medicine for 30 seconds?" means."""
    padded = _padded(text)
    if _found(padded, IVR_PHRASES):
        return "ivr"
    has_yes = bool(_found(padded, CONSENT_YES))
    declines = _found(padded, CONSENT_DECLINE)
    if has_yes:
        declines -= _TAG_PARTICLES
    if declines:
        return "decline"
    if has_yes:
        return "yes"
    return "unclear"


def detect_script_language(text: str) -> str | None:
    """hi-IN, te-IN or kn-IN when the text is mostly in that script; None for Latin or mixed."""
    counts: dict[str, int] = {}
    for char in text:
        for start, end, language in _SCRIPT_LANGUAGE:
            if start <= char <= end:
                counts[language] = counts.get(language, 0) + 1
    if not counts:
        return None
    language, count = max(counts.items(), key=lambda item: item[1])
    return language if count * 2 > sum(counts.values()) else None


@dataclass
class ConsentGate:
    """Consent state for one call. Not thread-safe; owned by one pipeline."""

    max_misses: int = MAX_CONSENT_MISSES
    phase: Literal["opening", "listening", "granted", "ended"] = "opening"
    misses: int = 0
    heard_voice: bool = False
    outcome: str | None = None

    @property
    def open(self) -> bool:
        """True once the shop said yes: the conversation may go on."""
        return self.phase == "granted"

    @property
    def pending(self) -> bool:
        return self.phase in ("opening", "listening")

    def opening_done(self) -> None:
        """The opening question (or the repeat) finished playing: start listening."""
        if self.phase == "opening":
            self.phase = "listening"
        self.heard_voice = False

    def on_voice_activity(self) -> None:
        if self.pending:
            self.heard_voice = True

    def on_transcript(self, text: str) -> ConsentAction:
        if not self.pending or not text.strip():
            return ConsentAction.WAIT
        reply = classify_consent(text)
        if reply == "ivr":
            return self._end(ConsentAction.AUTOMATED)
        if self.phase == "opening":
            return ConsentAction.WAIT  # "hello?" over the opening; wait for the question to end
        if reply == "decline":
            return self._end(ConsentAction.DECLINE)
        if reply == "yes":
            self.phase = "granted"
            self.outcome = "granted"
            return ConsentAction.PROCEED
        self.heard_voice = False
        return self._miss()

    def on_timeout(self) -> ConsentAction:
        """No words for CONSENT_REPLY_WAIT_S after the question."""
        if self.phase != "listening":
            return ConsentAction.WAIT
        if self.heard_voice:
            return self._end(ConsentAction.AUTOMATED)  # sound but never a word: music or a menu
        return self._miss()

    def _miss(self) -> ConsentAction:
        self.misses += 1
        if self.misses >= self.max_misses:
            return self._end(ConsentAction.NO_CONSENT)
        self.phase = "opening"  # the repeat is played; listen again when it ends
        return ConsentAction.ASK_AGAIN

    def _end(self, action: ConsentAction) -> ConsentAction:
        self.phase = "ended"
        self.outcome = END_REASON_FOR[action]
        return action
