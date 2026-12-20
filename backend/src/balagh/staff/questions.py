"""Parse aggregate intent only. Catalog IDs and date bounds are resolved server-side."""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

ALIASES = {
    "roads": "road roads طرق طريق الشوارع شوارع",
    "water": "water مياه ماء",
    "waste": "waste garbage نفايات نظافة",
    "street-lighting": "lighting انارة",
}


def words(text: str) -> list[str]:
    text = re.sub(r"[ـً-ْ]", "", text.casefold()).translate(
        str.maketrans("أإآى٠١٢٣٤٥٦٧٨٩", "اااي0123456789")
    )
    return [w.removeprefix("ال") for w in text.strip(" ؟?.!").split()]


@dataclass(frozen=True)
class Plan:
    tool: str
    start: date
    end: date
    category: UUID | None


# Only accept understood modifiers. Unknown names, predicates or combined requests
# must not silently turn into a broader aggregate.
FILLER = set(
    words("""please show give tell me us can you how many much what is are the number of
 total count did we receive received reports report complaints issues complaint issue service
 this period during for from in on by per over our all have has do which most highest has
 get list a to there with time take long average mean
 كم عدد بلاغ بلاغات شكاوي شكوي مشاكل اعرض اظهر لي ما هي هو اي اكثر اعلي
 اجمالي مجموع لدينا عندنا خلال فتره فترة حسب في من عن علي لكل تم استلامها يستغرق متوسط زمن وقت""")
)

INTENTS = {
    "department_workload": "departments department workload load اقسام قسم عبء ادارات ادارة",
    "geographic_aggregation": "where areas area concentrated concentration "
    "hotspots clusters اين مناطق منطقة تتركز تجمع كثافة",
    "category_distribution": "categories category type types distribution "
    "increased grew تصنيف تصنيفات فئة فئات انواع نوع توزيع زادت زاد ازدادت ارتفعت",
    "feedback_analysis": "feedback rating ratings satisfaction تقييم تقييمات رضا",
    "timing": "review resolution resolve response reviewing reviewed حل مراجعة "
    "للمراجعة للحل معالجة استجابة",
    "date_range_comparison": "compare comparison periods previous compared trend "
    "versus قارن فترات سابقة مقارنة بالفترة",
    "overdue_reports": "overdue late delayed متاخر متاخرة تاخير متاخره تجاوزت موعد",
}
PERIODS = {
    "today": ("today", "اليوم"),
    "month": ("this month", "هذا الشهر", "الشهر الحالي"),
    "last": ("last month", "الشهر الماضي", "الشهر السابق"),
    "week": ("last seven days", "last 7 days", "اخر سبعة ايام", "اخر 7 ايام"),
}


def interpret(
    text: str,
    start: date,
    end: date,
    category: UUID | None,
    catalog: list[tuple[UUID, str, str]],
    today: date,
) -> Plan | None:
    tokens = " " + " ".join(words(text)) + " "
    periods = set()
    for period, phrases in PERIODS.items():
        for phrase in phrases:
            phrase_key = " " + " ".join(words(phrase)) + " "
            if phrase_key in tokens:
                periods.add(period)
                tokens = tokens.replace(phrase_key, " ")
    if len(periods) > 1:
        return None
    if periods:
        end = today
        start = today.replace(day=1)
        if "today" in periods:
            start = today
        if "week" in periods:
            start = today - timedelta(days=6)
        if "last" in periods:
            end = start - timedelta(days=1)
            start = end.replace(day=1)
    # Consume the whole service name before matching the Roads alias "الشوارع".
    tokens = tokens.replace(" انارة شوارع ", " انارة ")
    matched = set()
    for key, slug, title in catalog:
        for alias in [title, slug.replace("-", " "), *ALIASES.get(slug, "").split()]:
            term = " " + " ".join(words(alias)) + " "
            if term in tokens:
                matched.add(key)
    if len(matched) > 1 or matched and category and category not in matched:
        return None
    if matched:
        category = matched.pop()
        for key, slug, title in catalog:
            if key == category:
                for alias in [title, slug.replace("-", " "), *ALIASES.get(slug, "").split()]:
                    tokens = tokens.replace(" " + " ".join(words(alias)) + " ", " ")
    # Recognise whole time questions without letting "wait" alone imply a review.
    for phrase in (
        "أوقات المراجعة",
        "review times",
        "كم استغرقنا لبدء مراجعة البلاغات",
        "كم يستغرق بدء مراجعة البلاغات",
        "how long did reports wait for review",
        "how long did it take to review reports",
    ):
        tokens = tokens.replace(" " + " ".join(words(phrase)) + " ", " review ")
    terms = set(tokens.split())
    growth = set(words("زادت زاد ازدادت ارتفعت increased grew"))
    if terms & {"reports", "بلاغات"} and terms & growth:
        if terms <= (FILLER - {"average", "mean", "متوسط"}) | growth | {"هل"}:
            return Plan("date_range_comparison", start, end, category)
    remaining = terms - FILLER
    intents = set()
    for tool, vocabulary in INTENTS.items():
        found = terms.intersection(words(vocabulary))
        if found:
            intents.add(tool)
            remaining -= found
    if remaining:
        return None
    if intents == {"timing", "date_range_comparison"}:
        if not terms.intersection(
            words("review reviewing reviewed مراجعة للمراجعة")
        ) or terms.intersection(words("resolution resolve حل للحل معالجة")):
            return None
        tool = "response_comparison"
    elif intents == {"department_workload", "overdue_reports"}:
        tool = "department_overdue"
    elif len(intents) == 1:
        tool = intents.pop()
    elif not intents and terms.intersection(words("reports complaints issues بلاغات شكاوي")):
        tool = "report_statistics"
    else:
        return None
    if terms.intersection(words("average mean متوسط")) and tool not in {
        "feedback_analysis",
        "timing",
    }:
        return None
    if tool == "category_distribution" and terms.intersection(growth):
        tool = "category_growth"
    return Plan(tool, start, end, category)
