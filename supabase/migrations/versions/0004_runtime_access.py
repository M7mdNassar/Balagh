"""Grant the production API and worker access to the application tables they use."""

import sqlalchemy as sa
from alembic import context, op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

# Passwordless group roles. An operator provisions and rotates the login roles
# separately. FastAPI still owns municipal and staff authorization.
ACCESS = {
    "balagh_api": {
        "alembic_version": ("SELECT",),
        "municipalities": ("SELECT",),
        "departments": ("SELECT",),
        "issue_categories": ("SELECT", "LOCK"),
        "citizen_accounts": ("SELECT", "INSERT", "UPDATE (last_seen_at)"),
        "staff_accounts": ("SELECT", "LOCK"),
        "staff_sessions": ("SELECT", "INSERT", "UPDATE (revoked_at)"),
        "app_config": ("SELECT",),
        "reports": ("SELECT", "INSERT", "UPDATE (category_id, priority, version)"),
        "report_status_history": ("SELECT", "INSERT"),
        "report_internal_notes": ("SELECT",),
        "report_attachments": ("SELECT", "INSERT"),
        "telegram_updates": ("SELECT", "INSERT", "UPDATE"),
        "telegram_conversations": ("SELECT", "INSERT", "UPDATE"),
        "report_drafts": ("SELECT", "INSERT", "UPDATE", "DELETE"),
        "draft_attachments": ("SELECT", "INSERT", "DELETE"),
        "draft_upload_intents": ("INSERT", "DELETE", "SELECT (storage_path)"),
        "notification_jobs": ("SELECT (idempotency_key)", "INSERT"),
        "ai_jobs": ("SELECT", "INSERT"),
        "ai_analyses": ("SELECT", "INSERT"),
        "ai_agent_runs": ("SELECT",),
        "ai_suggestions": ("SELECT", "UPDATE (status)"),
        "ai_suggestion_decisions": ("SELECT", "INSERT"),
        "audit_logs": ("INSERT",),
    },
    "balagh_worker": {
        "alembic_version": ("SELECT",),
        "municipalities": ("SELECT",),
        "departments": ("SELECT",),
        "issue_categories": ("SELECT",),
        "category_department_mappings": ("SELECT",),
        "app_config": ("SELECT",),
        "citizen_accounts": ("SELECT (id, municipality_id, telegram_user_id, is_blocked)",),
        "reports": ("SELECT", "LOCK"),
        "report_attachments": ("SELECT",),
        "telegram_conversations": (
            "SELECT",
            "UPDATE (active_draft_id, state, updated_at)",
        ),
        "report_drafts": ("SELECT", "UPDATE (ended_at, voice_file_id)", "DELETE"),
        "draft_attachments": ("SELECT", "DELETE"),
        "draft_upload_intents": ("SELECT", "DELETE"),
        "notification_jobs": ("SELECT", "INSERT", "UPDATE"),
        "notification_logs": ("SELECT", "INSERT", "UPDATE", "DELETE"),
        "ai_jobs": ("SELECT", "INSERT", "UPDATE"),
        "image_analyses": ("SELECT", "INSERT", "UPDATE"),
        "ai_analyses": ("SELECT", "INSERT", "UPDATE"),
        "ai_agent_runs": ("SELECT", "INSERT", "UPDATE"),
        "ai_suggestions": ("INSERT",),
    },
}

POLICY_CONDITIONS = {
    "SELECT": "USING (true)",
    "INSERT": "WITH CHECK (true)",
    "UPDATE": "USING (true) WITH CHECK (true)",
    "DELETE": "USING (true)",
    "LOCK": "USING (true) WITH CHECK (false)",
}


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
    for role, tables in ACCESS.items():
        # Reserved names. An unexpected existing role must abort the rollout.
        op.execute(f"CREATE ROLE {role} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB")
        op.execute(f"GRANT USAGE ON SCHEMA public TO {role}")
        for table, privileges in tables.items():
            for privilege in privileges:
                kind = privilege.split()[0]
                # Row locks require UPDATE privilege and an UPDATE policy. The
                # false WITH CHECK makes the lock-only grant unusable for writes.
                command = "UPDATE" if kind == "LOCK" else kind
                grant = "UPDATE (id)" if kind == "LOCK" else privilege
                op.execute(f"GRANT {grant} ON TABLE public.{table} TO {role}")
                condition = POLICY_CONDITIONS[kind]
                if table == "audit_logs":
                    condition = "WITH CHECK (actor_type = 'STAFF')"
                op.execute(
                    f"CREATE POLICY {role}_{command.lower()} ON public.{table} "
                    f"FOR {command} TO {role} {condition}"
                )


def downgrade() -> None:
    audit("downgrade")
    for role, tables in ACCESS.items():
        for table, privileges in tables.items():
            for privilege in privileges:
                kind = privilege.split()[0]
                command = "UPDATE" if kind == "LOCK" else kind
                grant = "UPDATE (id)" if kind == "LOCK" else privilege
                op.execute(f"DROP POLICY {role}_{command.lower()} ON public.{table}")
                op.execute(f"REVOKE {grant} ON TABLE public.{table} FROM {role}")
        op.execute(f"REVOKE USAGE ON SCHEMA public FROM {role}")
        op.execute(f"DROP ROLE {role}")
