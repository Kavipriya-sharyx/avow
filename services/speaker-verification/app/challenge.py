"""The 4-digit spoken challenge: making the digits and finding them in a transcript.

The speaker says them inside a sentence, in English or Tamil ("My verification code is 8 3 1 5").
Digit words and numerals count; the other words of the sentence are ignored. Anything that looks
like another number ("twenty", "double", "நூறு") makes the whole transcript unusable.

Nothing here logs: digits and transcripts are never written anywhere.
"""

from __future__ import annotations

import re
import secrets
import unicodedata
from typing import Optional

LENGTH = 4

_WORDS = {
    "0": "zero பூஜ்ஜியம் பூஜ்யம் பூச்சியம் சுழியம் சைபர் ஜீரோ",
    "1": "one ஒன்று ஒன்னு ஒண்ணு",
    "2": "two இரண்டு ரெண்டு",
    "3": "three மூன்று மூனு மூணு",
    "4": "four நான்கு நாலு",
    "5": "five ஐந்து அஞ்சு",
    "6": "six ஆறு",
    "7": "seven ஏழு",
    "8": "eight எட்டு",
    "9": "nine ஒன்பது ஒம்பது ஒம்போது",
}
# Numbers that are not single digits. Ignoring them like ordinary words would let extra digits through.
_OTHER_NUMBERS = """
ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty
seventy eighty ninety hundred thousand lakh million double triple
பத்து பதினொன்று பதினொன்னு பன்னிரண்டு பன்னெண்டு பதிமூன்று பதிமூணு பதினான்கு பதினாலு பதினைந்து பதினஞ்சு
பதினாறு பதினேழு பதினெட்டு பத்தொன்பது இருபது முப்பது நாற்பது நாப்பது ஐம்பது அம்பது அறுபது எழுபது எண்பது
தொண்ணூறு நூறு ஆயிரம் லட்சம் டபுள் டிரிபிள்
"""


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


DIGIT_WORDS = {_nfc(word): digit for digit, words in _WORDS.items() for word in words.split()}
OTHER_NUMBER_WORDS = frozenset(_nfc(w) for w in _OTHER_NUMBERS.split())

# A run of numerals, of Latin letters, or of Tamil letters with their vowel signs (\w would split those).
_TOKEN = re.compile(r"\d+|[a-z]+|[\u0b80-\u0be5\u0bf0-\u0bff]+")


def new_digits() -> str:
    return f"{secrets.randbelow(10 ** LENGTH):0{LENGTH}d}"


def spoken_digits(transcript: str) -> Optional[str]:
    """Every digit said, in order. None if the transcript holds a number that is not single digits."""
    found = []
    for token in _TOKEN.findall(_nfc(transcript)):
        if token.isdecimal():
            found.extend(str(unicodedata.digit(c)) for c in token)
        elif token in OTHER_NUMBER_WORDS:
            return None
        elif token in DIGIT_WORDS:
            found.append(DIGIT_WORDS[token])
    return "".join(found)


def matches(transcript: Optional[str], expected: str) -> bool:
    """Exactly the expected digits, no more and no fewer. An unclear transcript (None) never matches."""
    return transcript is not None and spoken_digits(transcript) == expected
