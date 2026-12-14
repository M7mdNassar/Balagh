"""Expose bounded notification diagnostics and transitions from DEAD only."""

from alembic import op

revision = "0019"
down_revision = "0018"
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
             jsonb_build_object('revision','0019','deployer',CAST(:deployer AS text),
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


def upgrade() -> None:
    record("upgrade")
    op.execute("""ALTER TABLE public.notification_jobs
        DROP CONSTRAINT notification_jobs_status_check,
        ADD CONSTRAINT notification_jobs_status_check
        CHECK (status IN ('PENDING','SENT','FAILED','DEAD','ARCHIVED'))""")
    op.execute("""GRANT SELECT(id,municipality_id,created_at,status,notification_type,
        attempt_count,max_attempts,last_error),
        UPDATE(status,max_attempts,next_attempt_at,last_error)
        ON public.notification_jobs TO balagh_api""")
    op.execute("""CREATE POLICY recover_dead ON public.notification_jobs
        FOR UPDATE TO balagh_api USING (status='DEAD')
        WITH CHECK ((status='PENDING'
           AND max_attempts=attempt_count+3 AND last_error IS NULL)
           OR (status='ARCHIVED'))""")


def downgrade() -> None:
    record("downgrade")
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT FROM public.notification_jobs
        WHERE status='ARCHIVED') THEN
        RAISE EXCEPTION 'Archived notification history must be retained';
        END IF; END $$""")
    op.execute("DROP POLICY recover_dead ON public.notification_jobs")
    op.execute("""REVOKE SELECT(id,municipality_id,created_at,status,notification_type,
        attempt_count,max_attempts,last_error),
        UPDATE(status,max_attempts,next_attempt_at,last_error)
        ON public.notification_jobs FROM balagh_api""")
    op.execute("""ALTER TABLE public.notification_jobs
        DROP CONSTRAINT notification_jobs_status_check,
        ADD CONSTRAINT notification_jobs_status_check
        CHECK (status IN ('PENDING','SENT','FAILED','DEAD'))""")
