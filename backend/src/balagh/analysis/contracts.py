from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

AgentName = Literal["triage", "priority", "location"]
AGENTS: tuple[AgentName, ...] = ("triage", "priority", "location")
Kind = Literal["CATEGORY_CHECK", "DEPARTMENT", "PRIORITY", "LOCATION"]
Priority = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]


class Category(BaseModel):
    id: UUID
    name: str
    departments: dict[UUID, str]


class ImageEvidence(BaseModel):
    id: UUID
    description: str


class Snapshot(BaseModel):
    report_id: UUID
    municipality_id: UUID
    description: str
    category_id: UUID
    priority: Priority | None
    area: str | None
    location_text: str | None
    location_confidence: str | None
    latitude: float | None
    longitude: float | None
    categories: list[Category]
    images: list[ImageEvidence]
    missing_images: int = 0
    current_department_id: UUID | None = None

    def evidence(self) -> set[str]:
        items = {"description", "category"}
        if self.location_text or self.area or self.latitude is not None:
            items.add("location")
        return items | {f"image:{image.id}" for image in self.images}


class Suggestion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Kind
    value: str = Field(min_length=1, max_length=320)
    reason: str = Field(min_length=1, max_length=800)
    evidence: list[str] = Field(min_length=1, max_length=8)
    uncertainty: Literal["LOW", "MEDIUM", "HIGH"]

    @field_validator("value", "reason")
    @classmethod
    def no_null_bytes(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Null byte in provider result")
        return value


class Result(BaseModel):
    model_config = ConfigDict(extra="forbid")
    suggestions: list[Suggestion] = Field(max_length=2)
    summary: str | None = Field(default=None, max_length=320, pattern=r"^[^\x00]*$")
    provider: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    model: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_./:-]+$")


class Model(Protocol):
    async def triage(self, snapshot: Snapshot) -> Result: ...
    async def priority(self, snapshot: Snapshot) -> Result: ...


def validate(agent: AgentName, snapshot: Snapshot, result: Result) -> Result:
    allowed = {
        "triage": {"CATEGORY_CHECK", "DEPARTMENT"},
        "priority": {"PRIORITY"},
        "location": {"LOCATION"},
    }
    kinds = {item.kind for item in result.suggestions}
    if len(kinds) != len(result.suggestions) or not kinds <= allowed[agent]:
        raise ValueError("Unexpected suggestion types")
    categories = {str(category.id): category for category in snapshot.categories}
    proposed_category = next(
        (item.value for item in result.suggestions if item.kind == "CATEGORY_CHECK"),
        str(snapshot.category_id),
    )
    for item in result.suggestions:
        if not set(item.evidence) <= snapshot.evidence():
            raise ValueError("Unavailable evidence")
        if item.kind == "CATEGORY_CHECK" and item.value not in categories:
            raise ValueError("Unknown category")
        if item.kind == "DEPARTMENT":
            selected = categories.get(proposed_category)
            if not selected or item.value not in {str(value) for value in selected.departments}:
                raise ValueError("Department outside category mapping")
        if item.kind == "PRIORITY" and item.value not in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
            raise ValueError("Unknown priority")
    return result


class FixtureModel:
    """Predictable synthetic adapter used for local demonstrations and tests."""

    async def triage(self, snapshot: Snapshot) -> Result:
        suggestions = []
        selected = next(
            (category for category in snapshot.categories if category.name in snapshot.description),
            next((item for item in snapshot.categories if item.id == snapshot.category_id), None),
        )
        if selected:
            if selected.id != snapshot.category_id:
                suggestions.append(
                    Suggestion(
                        kind="CATEGORY_CHECK",
                        value=str(selected.id),
                        reason="التصنيف يطابق نص البلاغ",
                        evidence=["description"],
                        uncertainty="MEDIUM",
                    )
                )
            if len(selected.departments) == 1:
                suggestions.append(
                    Suggestion(
                        kind="DEPARTMENT",
                        value=str(next(iter(selected.departments))),
                        reason="القسم مرتبط بالتصنيف في إعدادات البلدية",
                        evidence=["category"],
                        uncertainty="LOW",
                    )
                )
        return Result(suggestions=suggestions, provider="fixture", model="triage-v1")

    async def priority(self, snapshot: Snapshot) -> Result:
        urgent = any(word in snapshot.description for word in ("خطر", "عاجل"))
        return Result(
            suggestions=[
                Suggestion(
                    kind="PRIORITY",
                    value="HIGH" if urgent else "MEDIUM",
                    reason="تقدير تجريبي مبني على صياغة وصف البلاغ",
                    evidence=["description"],
                    uncertainty="HIGH",
                )
            ],
            provider="fixture",
            model="priority-v1",
        )


def location(snapshot: Snapshot) -> Result:
    uncertainty: Literal["LOW", "MEDIUM", "HIGH"]
    if snapshot.latitude is not None and snapshot.longitude is not None:
        value, reason, evidence, uncertainty = (
            "EXACT",
            "البلاغ يتضمن نقطة موقع قدّمها المواطن",
            ["location"],
            "LOW",
        )
    elif snapshot.location_confidence == "APPROXIMATE" and snapshot.area:
        value, reason, evidence, uncertainty = (
            "APPROXIMATE",
            "وصف نصي تقريبي يحتاج إلى مراجعة",
            ["location"],
            "MEDIUM",
        )
    else:
        value, reason, evidence, uncertainty = (
            "UNKNOWN",
            "الموقع غير مؤكد",
            ["description"],
            "HIGH",
        )
    return Result(
        suggestions=[
            Suggestion(
                kind="LOCATION",
                value=value,
                reason=reason,
                evidence=evidence,
                uncertainty=uncertainty,
            )
        ],
        provider="local",
        model="location-v1",
    )
