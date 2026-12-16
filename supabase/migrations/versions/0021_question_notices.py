"""Deliver terminal citizen question failures via the notification queue."""

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def record(direction: str) -> None:
    # Keep migration audit independent of the application package.
    from alembic import context
    from sqlalchemy import text

    deployer = context.get_x_argument(as_dictionary=True).get("deployer", "").strip()
    if not deployer or len(deployer) > 128:
        raise ValueError("Pass -x deployer=<operator identifier> (1–128 characters).")
    statement = text(
        """INSERT INTO public.audit_logs (actor_type,action,entity_type,metadata)
           VALUES ('DEPLOYER','MIGRATION_APPLIED','MIGRATION',
             jsonb_build_object('revision','0021','deployer',CAST(:deployer AS text),
                 'direction',CAST(:direction AS text),'database_role',current_user))"""
    )
    if context.is_offline_mode():
        import sqlalchemy as sa

        statement = statement.bindparams(
            sa.bindparam("deployer", deployer, type_=sa.String()),
            sa.bindparam("direction", direction, type_=sa.String()),
        )
        op.execute(statement)
    else:
        op.get_bind().execute(statement, {"deployer": deployer, "direction": direction})


def _types(allow_questions: bool) -> None:
    kinds = "'SUBMITTED','REPORT_STATUS','DRAFT_EXPIRED'"
    if allow_questions:
        kinds += ",'QUESTION_FAILED'"
    op.execute(f"""ALTER TABLE public.notification_jobs
        DROP CONSTRAINT notification_jobs_notification_type_check,
        DROP CONSTRAINT notification_jobs_check3,
        ADD CONSTRAINT notification_jobs_notification_type_check
            CHECK (notification_type IN ({kinds})),
        ADD CONSTRAINT notification_jobs_check3
            CHECK ((notification_type IN ('SUBMITTED','REPORT_STATUS')) =
                   (report_id IS NOT NULL))""")


def upgrade() -> None:
    record("upgrade")
    _types(True)


def downgrade() -> None:
    record("downgrade")
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT FROM public.notification_jobs
        WHERE notification_type='QUESTION_FAILED') THEN
        RAISE EXCEPTION 'Retained question notices prevent downgrade';
        END IF; END $$""")
    _types(False)
