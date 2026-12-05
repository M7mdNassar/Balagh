"""Server-operator command for requeueing a dead citizen notification."""

import argparse
import asyncio
from uuid import UUID

from psycopg import Error as DatabaseError

from balagh.core.config import Settings
from balagh.processing.database import Database
from balagh.processing.jobs import Jobs


async def requeue(job_id: UUID, operator: str) -> bool:
    settings = Settings()
    if not settings.durable_processing_enabled or settings.processing_database_url is None:
        raise ValueError("Configure and enable durable processing for the intended database.")
    database = Database(settings.processing_database_url.get_secret_value())
    return await Jobs(database).retry_dead_notification(job_id, operator)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job_id", type=UUID)
    parser.add_argument("--operator", required=True)
    args = parser.parse_args()
    try:
        changed = asyncio.run(requeue(args.job_id, args.operator))
    except DatabaseError as error:
        parser.exit(1, f"Database operation failed ({type(error).__name__}).\n")
    except ValueError:
        parser.exit(1, "Check the processing configuration and operator identifier.\n")
    if not changed:
        parser.exit(1, "No dead notification exists with that identifier.\n")
    print("Notification requeued.")


if __name__ == "__main__":
    main()
