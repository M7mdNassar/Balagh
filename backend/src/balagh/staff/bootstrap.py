"""Create the first municipal administrator from a trusted shell."""

import argparse
import asyncio
from getpass import getpass
from uuid import UUID

from psycopg import Error as DatabaseError
from pydantic import BaseModel, Field

from balagh.core.config import Settings
from balagh.processing.database import Database
from balagh.staff.auth import PASSWORDS, Username


class Admin(BaseModel):
    municipality_id: UUID
    username: Username
    name: str = Field(min_length=1, max_length=128)


async def create_admin(database: Database, admin: Admin, password: str) -> None:
    if not 12 <= len(password) <= 256:
        raise ValueError("Use a password of 12 to 256 characters.")
    hashed = await asyncio.to_thread(PASSWORDS.hash, password)
    async with database.transaction() as connection:
        municipality = await (
            await connection.execute(
                "SELECT id FROM municipalities WHERE id=%s AND is_active FOR UPDATE",
                (admin.municipality_id,),
            )
        ).fetchone()
        if municipality is None:
            raise ValueError("Active municipality required.")
        existing = await (
            await connection.execute(
                "SELECT 1 FROM staff_accounts WHERE municipality_id=%s AND role='ADMIN' LIMIT 1",
                (admin.municipality_id,),
            )
        ).fetchone()
        if existing:
            raise ValueError("This municipality already has an administrator.")
        created = await (
            await connection.execute(
                """
                INSERT INTO staff_accounts (municipality_id,username,full_name,password_hash,role)
                VALUES (%s,%s,%s,%s,'ADMIN') RETURNING id
                """,
                (admin.municipality_id, admin.username, admin.name, hashed),
            )
        ).fetchone()
        assert created is not None
        await connection.execute(
            """
            INSERT INTO audit_logs (municipality_id,actor_type,action,entity_type,entity_id)
            VALUES (%s,'SYSTEM','STAFF_BOOTSTRAP','STAFF_ACCOUNT',%s)
            """,
            (admin.municipality_id, created["id"]),
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("municipality_id", type=UUID)
    parser.add_argument("username")
    parser.add_argument("name")
    arguments = parser.parse_args()
    try:
        admin = Admin.model_validate(vars(arguments))
        dsn = Settings().processing_database_url
        if not dsn:
            parser.error("Set PROCESSING_DATABASE_URL explicitly for the target database.")
        if not input(
            f"Type {admin.municipality_id} to confirm the target municipality: "
        ).strip() == str(admin.municipality_id):
            parser.error("Target confirmation failed.")
        password = getpass("New administrator password: ")
        if not password == getpass("Confirm password: "):
            parser.error("Passwords do not match.")
        asyncio.run(create_admin(Database(dsn.get_secret_value()), admin, password))
    except ValueError:
        parser.exit(1, "Check the account fields, password and municipality bootstrap state.\n")
    except DatabaseError:
        parser.exit(
            1, "Administrator creation failed. Check the database and account uniqueness.\n"
        )
    print("Administrator created.")


if __name__ == "__main__":
    main()
