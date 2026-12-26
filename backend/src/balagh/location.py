"""Local location checks. A name is a routing clue, never a verified address."""

import re
import unicodedata

ARABIC_FOLD = str.maketrans("أإآٱىة", "اااايه")
ARABIC_DIACRITICS = re.compile(r"[\u0640\u064b-\u065f\u0670]")


def normalize_arabic(text: str) -> str:
    normalized = ARABIC_DIACRITICS.sub("", unicodedata.normalize("NFKC", text))
    return " ".join(normalized.translate(ARABIC_FOLD).split())


def words(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", normalize_arabic(text).casefold()))


UNKNOWN = re.compile(
    r"\b(?:لا اعرف|لا ادري|ما بعرف|بعرفش|ما بعرفش|مش عارفه?|غير معروفه?|"
    r"مش عارفين|ما عندي فكره|مش واضح|مش معروفه?|مابعرف|مش متاكد[اه]?|غير متاكد[اه]?|"
    r"لست متاكد[اه]?|unknown|no idea|not sure|don t know|dont know)\b"
)
PLACE = re.compile(
    r"\b(?:بالقرب من|بجوار|قرب|عند|جنب|بجانب|مقابل|امام|خلف|بين|حد|"
    r"(?:ب|في )?(?:ال)?(?:حي|شارع|طريق|باب|مدرسه|جامع|مسجد|مستشفي|دوار|سوق|مدخل|بوابه|"
    r"مفرق|مخبز|صيدليه|بنك|جسر|ميدان|ممر)|near|opposite|beside|behind|at|next to)\b"
)
SUFFIX = re.compile(r"\b(?:street|st|road|rd|avenue|district|hospital|school|square)\b")
GENERIC = set(
    words(
        "هنا هون هناك هان من جنب مقابل بجانب قرب عند بعيد حوالي بجوار جانب قريب في مش "
        "مكان موقع هذا هاي الحارة الحي حي منطقة المنطقة المدرسة مدرسة شارع الشارع طريق "
        "الطريق السوق سوق الدوار دوار المسجد مسجد الجامع جامع البيت بيت بيتي المحل محل "
        "مبنى المدينة المستشفى مستشفى ممر المشاة الرئيسي الكبير الكبيرة نفس المكان واضح "
        "اكيد البلد جنين عنده ابدا عندها عندي شوي حفرة الحفرة مشكلة المشكلة خطر لا أعرف "
        "اللي يلي الي هو هي انت فيه فيها بناية العمارة البناية اي اشي حدا مشكله بالشارع جنبنا "
        "بعرف عارف مش متأكد بالضبط فقط جدا كبير كبيرة "
        "the a an this my me here there nearby near house home school street road market hospital "
        "junction crossing main park shop next to opposite behind beside at place area city "
        "district pothole is it very big"
    ).split()
)


def written_quality(text: str) -> str:
    cleaned = words(text)
    if UNKNOWN.search(cleaned) or re.search(r"https?://|www\.", text, re.I):
        return "uncertain"

    def specific(part: str) -> bool:
        return any(
            (
                len(token) >= 2
                and token.isalpha()
                and len(set(token)) > 1
                and token not in GENERIC
                and not PLACE.fullmatch(token)
            )
            or (token.isdecimal() and len(token) <= 4 and int(token) > 0)
            for token in part.split()
        )

    marker = PLACE.search(cleaned)
    if marker and specific(cleaned[marker.end() :]):
        return "named"
    suffix = SUFFIX.search(cleaned)
    if suffix and specific(cleaned[: suffix.start()]):
        return "named"
    return "generic" if marker or suffix else "missing"


def written_area(initial: str, reply: str) -> str | None:
    """Accept a replacement or an added name, never an identical or uncertain reply."""
    if not words(reply) or words(initial) == words(reply):
        return None
    if written_quality(reply) == "named":
        return reply
    if initial and written_quality(initial) == "generic":
        combined = f"{initial}، {reply}"
        if written_quality(combined) == "named":
            return combined
    return None


# Only compare explicit, opposing directions on the same named entrance.
# An unrelated direction elsewhere in the description is not a contradiction.
_AR_GATE = re.compile(
    r"\b(?:ب|ل)?(?:ال)?(?:مدخل|باب|بوابه) (\w+) (?:ال)?(شمالي|جنوبي|شرقي|غربي)ه?\b"
)
_EN_GATE = re.compile(r"\b(north|south|east|west) (\w+) (?:gate|entrance)\b")
_OPPOSITE = {
    "شمالي": "جنوبي",
    "جنوبي": "شمالي",
    "شرقي": "غربي",
    "غربي": "شرقي",
    "north": "south",
    "south": "north",
    "east": "west",
    "west": "east",
}


def _gates(text: str) -> set[tuple[str, str]]:
    normalized = words(text)
    return set(_AR_GATE.findall(normalized)) | {
        (name, direction) for direction, name in _EN_GATE.findall(normalized)
    }


def conflicting_entrances(description: str, address: str) -> bool:
    reported = _gates(description)
    return any((name, _OPPOSITE[side]) in reported for name, side in _gates(address))
