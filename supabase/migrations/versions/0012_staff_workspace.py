"""staff workspace."""

from alembic import op

revision = "0012"
down_revision = "0011"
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
             jsonb_build_object('revision','0012','deployer',CAST(:deployer AS text),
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
        """GRANT INSERT(municipality_id,report_id,author_id,body) ON
            public.report_internal_notes TO balagh_api"""
    )
    op.execute(
        """CREATE POLICY staff_notes ON public.report_internal_notes FOR INSERT TO
            balagh_api WITH CHECK(true)"""
    )
    op.execute(
        """CREATE INDEX reports_queue_order ON public.reports(municipality_id,received_at
            DESC,id)"""
    )


def downgrade() -> None:
    record("downgrade")
    op.execute("""DROP INDEX public.reports_queue_order""")
    op.execute("""DROP POLICY staff_notes ON public.report_internal_notes""")
    op.execute(
        """REVOKE INSERT(municipality_id,report_id,author_id,body) ON
            public.report_internal_notes FROM balagh_api"""
    )
