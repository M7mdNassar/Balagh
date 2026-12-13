"""municipal questions."""

from alembic import op

revision = "0010"
down_revision = "0009"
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
             jsonb_build_object('revision','0010','deployer',CAST(:deployer AS text),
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
    op.execute(
        """ALTER TABLE public.telegram_conversations ADD COLUMN question_until timestamptz"""
    )
    op.execute("""ALTER TABLE public.knowledge_questions ADD COLUMN outcome text
 CHECK(outcome IN ('ANSWERED','ABSTAINED','INELIGIBLE','DELIVERY_FAILED',
        'GENERATION_FAILED','INTERRUPTED'))""")
    op.execute(
        """GRANT UPDATE(outcome) ON public.knowledge_questions TO balagh_worker"""
    )


def downgrade() -> None:
    record("downgrade")
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT FROM public.knowledge_questions WHERE
        outcome IS NOT NULL)
 OR EXISTS(SELECT FROM public.telegram_conversations WHERE question_until>now())
 THEN RAISE EXCEPTION 'Question history exists'; END IF; END $$""")
    op.execute("""ALTER TABLE public.knowledge_questions DROP COLUMN outcome""")
    op.execute(
        """ALTER TABLE public.telegram_conversations DROP COLUMN question_until"""
    )
