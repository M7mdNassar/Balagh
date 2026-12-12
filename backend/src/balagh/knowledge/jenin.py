"""Reviewed citizen excerpts from the owner-provided Jenin corpus."""

import re
from hashlib import sha256
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from balagh.knowledge.publication import Block, Citation, Document

# These fingerprints bind this review to the supplied editions. A changed file needs a new review.
EDITIONS = {
    "01_municipality_and_scope": (
        "4dc8e8b98e55ffb7f5488aae3ccab5b5edf40796e5ea43d30afbc1b4cc0e3f3b"
    ),
    "02_water_and_sewerage": ("f6a7fb7f837e0c9b2e99747edbc362881e9c449dc94a4948db3dcaaccb38d848"),
    "03_engineering_roads_building": (
        "846734e9a566b7dd3438d8156ab3a13867624f936759575c0a66f930149dc373"
    ),
    "04_health_environment_and_waste": (
        "40fbe606e97a03f84ef3967e075f6fee2aeed5cedb1a649d19420ea535bf5193"
    ),
    "05_complaints_and_balag_workflow": (
        "44e4aac97fb912267a30132884b3b2163d6c20c436d0c65af7ea76754b6d3fbb"
    ),
    "06_fees_and_collection": ("69950da9c9a313e556f190bea437b3bf313d9ee58e2956edd99d415f8699310f"),
    "07_rights_safety_privacy": (
        "eb8350f9b744908962fb409de6eb4b6cf002baaf76e1ea4e2ba1444f8df6f537"
    ),
}
DEFAULT_SOURCES = {"03": "engineering", "04": "health_env", "06": "collection"}
SECTION_SOURCES = {
    ("01", "الإطار العام"): "local_gov_law",
    ("01", "الصلاحيات المحلية العامة في القانون"): "local_gov_law",
    ("01", "الدوائر الظاهرة في موقع بلدية جنين"): "jenin_main",
    ("01", "المشاريع والإعلانات"): "jenin_main",
    ("02", "الخدمات والمعلومات المنشورة"): "jenin_main",
    ("02", "جدول توزيع المياه"): "water_schedule",
    ("02", "العدادات والشحن والفواتير"): "jenin_main",
    ("05", "القنوات المنشورة"): "complaints",
    ("07", "احترام متلقي الخدمة"): "conduct_8_2023",
}
WITHHELD = {
    "03": {
        "تركيب مصباح أو وحدة إنارة",
        "شراء أو استئجار فضلة طريق",
        "تحديد حد شارع ومسار شارع",
        "الموقع والترسيم",
    },
    "04": {"رخصة موقف سيارة خاص", "رخص اللوحات الإعلانية", "السلامة"},
    "05": {"حالات البلاغ في المشروع"},
    "06": {"مكاتب الجباية"},
    "07": {"المشاركة المجتمعية", "الطوارئ"},
}
# These FAQ units repeat volatile claims or unconfirmed emergency numbers.
WITHHELD_FAQS = {
    "06": "س: هل الدوام من 8 إلى 2؟",
    "07": "س: هل أستخدم البوت عند حريق؟",
}
GENERAL_HEADINGS = {
    "أسئلة شائعة",
    "الذمم والرصيد",
    "الدفع الآمن",
    "جمع النفايات",
    "بلاغ عن حاوية ممتلئة أو تالفة",
}
GUIDANCE = Citation(
    source_id="balagh-guidance",
    title="بلاغ — إرشاد عام للمواطن",
    verification="GENERAL_GUIDANCE",
)


def registry(path: Path) -> dict[str, Citation]:
    approved = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        columns = [part.strip() for part in line.strip("|").split("|")]
        if len(columns) != 6:
            continue
        key, title, address, kind, status, _ = columns
        if status != "ACTIVE" or kind not in {"OFFICIAL", "OFFICIAL_BUT_RECHECK"}:
            continue
        if key in approved:
            raise ValueError("Duplicate active source in the Jenin registry.")
        url = urlsplit(address)
        allowed_hosts = {"jenin.city", "mjr.ogb.gov.ps", "www.molg.pna.ps", "info.wafa.ps"}
        if (
            url.scheme != "https"
            or url.netloc not in allowed_hosts
            or url.fragment
            or (
                url.query
                and (
                    url.hostname != "jenin.city"
                    or not re.fullmatch(r"app=[a-z0-9.]+", url.query)
                    or len(parse_qsl(url.query)) != 1
                )
            )
        ):
            raise ValueError("Unexpected URL in the active Jenin source registry.")
        # The registry distinguishes publication from current municipal verification.
        verification = "OFFICIAL" if kind == "OFFICIAL" else "OFFICIAL_BUT_RECHECK"
        approved[key] = Citation(source_id=key, title=title, url=address, verification=verification)
    return approved


def prepare(root: Path) -> list[Document]:
    root = root.resolve(strict=True)
    citations = registry(root / "config/00_sources.md")
    directory = (root / "documents").resolve(strict=True)
    if not directory.is_relative_to(root):
        raise ValueError("The Jenin documents directory is outside the supplied root.")
    documents = []
    for stem, expected in EDITIONS.items():
        source = (directory / f"{stem}.md").resolve(strict=True)
        if not source.is_relative_to(directory):
            raise ValueError("A Jenin document points outside the eligible directory.")
        data = source.read_bytes()
        number = stem[:2]
        if sha256(data).hexdigest() != expected:
            raise ValueError(f"Source {number} has changed and requires publication review.")
        first, _, text = data.decode("utf-8").partition("\n")
        title = first.removeprefix("# ").strip()
        sections = re.split(r"(?m)^## (.+)$", text)
        blocks = []
        for heading, raw in zip(sections[1::2], sections[2::2], strict=True):
            heading = heading.strip()
            if heading in WITHHELD.get(number, set()):
                continue
            if heading == "أسئلة شائعة" and number in WITHHELD_FAQS:
                raw = "\n\n".join(
                    pair for pair in raw.strip().split("\n\n") if WITHHELD_FAQS[number] not in pair
                )
            key = SECTION_SOURCES.get((number, heading))
            if key is None and heading not in GENERAL_HEADINGS:
                key = DEFAULT_SOURCES.get(number)
            if key and key not in citations:
                # Unavailable registry entries never become anonymous guidance.
                continue
            citation = citations[key] if key else GUIDANCE
            if number in {"03", "04"} and key:
                citation = citation.model_copy(update={"verification": "OFFICIAL_BUT_RECHECK"})
            clean = raw.strip()
            if (number, heading) == ("05", "القنوات المنشورة"):
                clean = "يعرض موقع بلدية جنين رابط «تقديم شكوى عاجلة أو اقتراح»."
                clean += " لم يتأكد محتوى النموذج أو مدة الرد أو آلية التتبع."
            if (number, heading) == ("07", "احترام متلقي الخدمة"):
                clean = clean.split(" يجب أن تكون إجابات المساعد", 1)[0]
            if heading != "أسئلة شائعة":
                sentences = re.split(r"(?<=\.)[ \t]+", clean)
                clean = " ".join(
                    sentence
                    for sentence in sentences
                    if not any(
                        term in sentence
                        for term in (
                            "RAG",
                            "لا يخترع المساعد",
                            "لا تخترع",
                            "لا تقل إن",
                            "لم يُستخرج كامل",
                        )
                    )
                )
            if clean:
                blocks.append(Block(f"{title} › {heading}", clean, citation))
        if not blocks:
            raise ValueError(f"Source {number} has no eligible public sections.")
        documents.append(Document(f"jenin-{stem.replace('_', '-')}", title, blocks))
    return documents
