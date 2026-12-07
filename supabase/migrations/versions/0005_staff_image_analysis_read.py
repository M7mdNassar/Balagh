"""Allow the API role to read the image fields used by staff report details."""

import sqlalchemy as sa
from alembic import context, op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def audit(direction: str) -> None:
    deployer = context.get_x_argument(as_dictionary=True).get("deployer", "").strip()
    if not deployer or len(deployer) > 128:
        raise ValueError("Pass -x deployer=<operator identifier> (1–128 characters).")
    logs = sa.table(
        "audit_logs",
        sa.column("actor_type"),
        sa.column("action"),
        sa.column("entity_type"),
        sa.column("metadata"),
        schema="public",
    )
    op.execute(
        logs.insert().values(
            actor_type=op.inline_literal("DEPLOYER"),
            action=op.inline_literal("MIGRATION_APPLIED"),
            entity_type=op.inline_literal("MIGRATION"),
            metadata=sa.func.jsonb_build_object(
                "revision",
                op.inline_literal(revision),
                "deployer",
                op.inline_literal(deployer),
                "direction",
                op.inline_literal(direction),
                "database_role",
                sa.literal_column("current_user"),
            ),
        )
    )


def upgrade() -> None:
    audit("upgrade")
    op.execute("GRANT SELECT (attachment_id, description) ON public.image_analyses TO balagh_api")
    op.execute(
        "CREATE POLICY balagh_api_select ON public.image_analyses "
        "FOR SELECT TO balagh_api USING (true)"
    )


def downgrade() -> None:
    audit("downgrade")
    op.execute("DROP POLICY balagh_api_select ON public.image_analyses")
    op.execute(
        "REVOKE SELECT (attachment_id, description) ON public.image_analyses FROM balagh_api"
    )
