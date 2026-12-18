"""Account for optional staff analytics tool selection on the API."""

from alembic import op

revision = "0022"
down_revision = "0021"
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
             jsonb_build_object('revision','0022','deployer',CAST(:deployer AS text),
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


def _policy(enabled: bool) -> None:
    operations = """'speech','vision','triage','priority','citizen','employee','index',
        'policy','semantic','citizen_query','employee_query'"""
    api = "'speech'"
    if enabled:
        operations += ",'analytics'"
        api += ",'analytics'"
    op.execute(f"""ALTER TABLE public.ai_executions
        DROP CONSTRAINT ai_executions_operation_check,
        ADD CONSTRAINT ai_executions_operation_check CHECK (operation IN ({operations}))""")
    for role, condition in (
        ("balagh_api", f"operation IN ({api})"),
        ("balagh_worker", f"operation NOT IN ({api})"),
    ):
        op.execute(f"""ALTER POLICY {role}_insert ON public.ai_executions
            WITH CHECK (({condition}) AND outcome IN ('RUNNING','BLOCKED'))""")
        op.execute(f"""ALTER POLICY {role}_finish ON public.ai_executions
            USING (({condition}) AND outcome='RUNNING')""")


def upgrade() -> None:
    record("upgrade")
    _policy(True)


def downgrade() -> None:
    record("downgrade")
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT FROM public.ai_executions
        WHERE operation='analytics') OR EXISTS (SELECT FROM public.app_config
        WHERE key='ai_controls' AND value->'disabled' ? 'analytics') THEN
        RAISE EXCEPTION 'Retain analytics execution records and controls'; END IF; END $$""")
    _policy(False)
