"""report creation audit."""

from alembic import op

revision = "0009"
down_revision = "0008"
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
             jsonb_build_object('revision','0009','deployer',CAST(:deployer AS text),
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
    op.execute("""ALTER POLICY balagh_api_insert ON public.audit_logs WITH CHECK (
 actor_type='STAFF' OR (actor_type='SYSTEM' AND entity_type='REPORT'
 AND action IN ('INFO_PROVIDED','REPORT_CREATED') AND actor_id IS NULL))""")
    op.execute("""CREATE FUNCTION public.balagh_created() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 INSERT INTO public.audit_logs(municipality_id,actor_type,entity_type,entity_id,action,metadata)
 VALUES(NEW.municipality_id,'SYSTEM','REPORT',NEW.id,'REPORT_CREATED',
        jsonb_build_object('status',NEW.status));
 RETURN NEW;
END $$""")
    op.execute("""REVOKE ALL ON FUNCTION public.balagh_created() FROM PUBLIC""")
    op.execute("""CREATE TRIGGER balagh_created AFTER INSERT ON public.reports
 FOR EACH ROW EXECUTE FUNCTION public.balagh_created()""")


def downgrade() -> None:
    record("downgrade")
    op.execute("""DROP TRIGGER balagh_created ON public.reports""")
    op.execute("""DROP FUNCTION public.balagh_created()""")
    op.execute("""ALTER POLICY balagh_api_insert ON public.audit_logs WITH CHECK (
 actor_type='STAFF' OR (actor_type='SYSTEM' AND entity_type='REPORT'
 AND action='INFO_PROVIDED'))""")
