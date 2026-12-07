"""Provision the approved pilot catalog or change its analysis setting from a trusted shell."""

import argparse
import asyncio
import os
from pathlib import Path
from typing import Annotated
from uuid import UUID

from psycopg import AsyncConnection
from psycopg import Error as DatabaseError
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from balagh.processing.database import Database

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Code = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,31}$")]
CATEGORIES = {"roads", "water", "waste", "street-lighting"}


class Category(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    review_target_hours: int = Field(gt=0, le=8760)
    resolution_target_hours: int = Field(gt=0, le=8760)
    departments: list[Name] = Field(min_length=1, max_length=20)
    requires_evidence: bool = False


class Pilot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Code
    name: Name
    categories: dict[str, Category]

    @model_validator(mode="after")
    def check_categories(self) -> "Pilot":
        if self.categories.keys() != CATEGORIES:
            raise ValueError("Configure roads, water, waste, and street-lighting.")
        return self


async def audit(
    connection: AsyncConnection[DictRow], tenant: UUID, action: str, metadata: dict[str, object]
) -> None:
    await connection.execute(
        """
        INSERT INTO audit_logs (municipality_id,actor_type,action,entity_type,entity_id,metadata)
        VALUES (%s,'SYSTEM',%s,'MUNICIPALITY',%s,%s)
        """,
        (tenant, action, tenant, Jsonb(metadata)),
    )


async def bootstrap(database: Database, pilot: Pilot, operator: str) -> UUID:
    async with database.transaction() as connection:
        created = await connection.execute(
            "INSERT INTO municipalities (code,name) VALUES (%s,%s) ON CONFLICT (code) DO NOTHING",
            (pilot.code, pilot.name),
        )
        municipality = await (
            await connection.execute(
                "SELECT id,name,is_active FROM municipalities WHERE code=%s FOR UPDATE",
                (pilot.code,),
            )
        ).fetchone()
        assert municipality is not None
        if municipality["name"] != pilot.name or not municipality["is_active"]:
            raise ValueError("The existing municipality differs from the approved configuration.")
        tenant: UUID = municipality["id"]
        existing = await (
            await connection.execute(
                """
                SELECT c.slug,c.name,c.review_target_hours,c.resolution_target_hours,
                       c.requires_evidence,c.is_active,
                       ARRAY(SELECT d.name FROM category_department_mappings m
                             JOIN departments d ON d.id=m.department_id
                             WHERE m.category_id=c.id AND d.is_active) AS departments
                FROM issue_categories c WHERE c.municipality_id=%s AND c.is_active
                """,
                (tenant,),
            )
        ).fetchall()
        if not created.rowcount:
            actual = {
                row["slug"]: Category.model_validate(
                    {key: value for key, value in row.items() if key not in {"slug", "is_active"}}
                ).model_copy(update={"departments": sorted(row["departments"])})
                for row in existing
            }
            intended = {
                slug: category.model_copy(update={"departments": sorted(set(category.departments))})
                for slug, category in pilot.categories.items()
            }
            if actual != intended:
                raise ValueError(
                    "The existing municipal catalog differs from the approved configuration."
                )
            return tenant

        department_ids = {}
        for name in sorted(
            {name for category in pilot.categories.values() for name in category.departments}
        ):
            department = await (
                await connection.execute(
                    "INSERT INTO departments (municipality_id,name) VALUES (%s,%s) RETURNING id",
                    (tenant, name),
                )
            ).fetchone()
            assert department is not None
            department_ids[name] = department["id"]
        for slug, category in pilot.categories.items():
            record = await (
                await connection.execute(
                    """
                    INSERT INTO issue_categories (municipality_id,slug,name,review_target_hours,
                                                  resolution_target_hours,requires_evidence)
                    VALUES (%s,%s,%s,%s,%s,%s) RETURNING id
                    """,
                    (
                        tenant,
                        slug,
                        category.name,
                        category.review_target_hours,
                        category.resolution_target_hours,
                        category.requires_evidence,
                    ),
                )
            ).fetchone()
            assert record is not None
            async with connection.cursor() as cursor:
                await cursor.executemany(
                    """
                    INSERT INTO category_department_mappings
                        (municipality_id,category_id,department_id)
                    VALUES (%s,%s,%s)
                    """,
                    [
                        (tenant, record["id"], department_ids[name])
                        for name in sorted(set(category.departments))
                    ],
                )
        await audit(connection, tenant, "PILOT_BOOTSTRAPPED", {"operator": operator})
        return tenant


async def set_analysis(database: Database, code: str, operator: str, enabled: bool) -> UUID:
    async with database.transaction() as connection:
        row = await (
            await connection.execute(
                "SELECT id FROM municipalities WHERE code=%s AND is_active FOR UPDATE", (code,)
            )
        ).fetchone()
        if row is None:
            raise ValueError("An active municipality is required.")
        tenant: UUID = row["id"]
        changed = await connection.execute(
            """
            INSERT INTO app_config (municipality_id,key,value,category)
            VALUES (%s,'report_analysis_enabled',%s,'ai')
            ON CONFLICT (municipality_id,key) DO UPDATE SET value=EXCLUDED.value
            WHERE app_config.value IS DISTINCT FROM EXCLUDED.value
            """,
            (tenant, Jsonb(enabled)),
        )
        if changed.rowcount:
            await audit(
                connection,
                tenant,
                "PILOT_ANALYSIS_CONFIGURED",
                {"operator": operator, "enabled": enabled},
            )
        return tenant


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operator", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("bootstrap").add_argument("configuration", type=Path)
    analysis = commands.add_parser("set-analysis")
    analysis.add_argument("municipality_code")
    analysis.add_argument("state", choices=("enabled", "disabled"))
    args = parser.parse_args()
    dsn = os.environ.get("PROCESSING_DATABASE_URL")
    if not dsn or not 1 <= len(args.operator.strip()) <= 128:
        parser.error("Set an explicit operator DSN and an operator identifier.")
    database = Database(dsn)
    try:
        pilot = (
            Pilot.model_validate_json(args.configuration.read_bytes())
            if (args.command == "bootstrap")
            else None
        )
        code = pilot.code if pilot else args.municipality_code
        if input(f"Type the approved municipality code ({code}) to confirm: ").strip() != code:
            parser.error("Target confirmation failed.")
        if pilot:
            tenant = asyncio.run(bootstrap(database, pilot, args.operator.strip()))
        else:
            tenant = asyncio.run(
                set_analysis(database, code, args.operator.strip(), args.state == "enabled")
            )
    except (DatabaseError, ValueError, OSError, EOFError):
        parser.exit(1, "Operation failed. Verify the target, config, and operator permissions.\n")
    print(f"INTAKE_MUNICIPALITY_ID={tenant}")


if __name__ == "__main__":
    main()
