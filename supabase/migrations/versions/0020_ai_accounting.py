"""Durable operation receipts and shared municipal Groq budgets."""

from alembic import op

revision = "0020"
down_revision = "0019"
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
             jsonb_build_object('revision','0020','deployer',CAST(:deployer AS text),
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
    op.execute("""CREATE TABLE public.ai_executions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        municipality_id uuid NOT NULL REFERENCES public.municipalities(id),
        subject_id uuid NOT NULL,
        operation text NOT NULL CHECK (operation IN ('speech','vision','triage','priority',
            'citizen','employee','index','policy','semantic','citizen_query','employee_query')),
        provider text NOT NULL CHECK (provider IN ('groq','local')),
        model varchar(100) NOT NULL,
        started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        finished_at timestamptz,
        outcome text NOT NULL CHECK(outcome IN ('RUNNING','SUCCEEDED','FAILED','BLOCKED')),
        error_code varchar(60),
        tokens integer CHECK(tokens>=0),
        CHECK ((outcome='RUNNING')=(finished_at IS NULL))
    )""")
    op.execute("""CREATE INDEX ai_executions_period ON public.ai_executions
        (municipality_id,provider,started_at)""")
    op.execute("""CREATE INDEX ai_executions_subject ON public.ai_executions
        (municipality_id,subject_id,started_at DESC)""")
    op.execute("ALTER TABLE public.ai_executions ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON public.ai_executions FROM PUBLIC")
    op.execute("""DO $$ DECLARE r text; BEGIN FOREACH r IN ARRAY
        ARRAY['anon','authenticated','service_role'] LOOP
        IF EXISTS(SELECT FROM pg_roles WHERE rolname=r) THEN
        EXECUTE format('REVOKE ALL ON public.ai_executions FROM %I',r); END IF;
        END LOOP; END $$""")
    for role, condition in (
        ("balagh_api", "operation='speech'"),
        ("balagh_worker", "operation<>'speech'"),
    ):
        op.execute(f"""GRANT SELECT, INSERT(municipality_id,subject_id,operation,
            provider,model,outcome,error_code,finished_at),
            UPDATE(outcome,error_code,tokens,finished_at) ON public.ai_executions TO {role}""")
        op.execute(f"""CREATE POLICY {role}_insert ON public.ai_executions FOR INSERT
            TO {role} WITH CHECK (({condition}) AND outcome IN ('RUNNING','BLOCKED'))""")
        op.execute(f"""CREATE POLICY {role}_finish ON public.ai_executions FOR UPDATE
            TO {role} USING (({condition}) AND outcome='RUNNING')
            WITH CHECK (outcome IN ('SUCCEEDED','FAILED'))""")
    op.execute("""CREATE POLICY receipts ON public.ai_executions FOR SELECT
        TO balagh_api, balagh_worker USING (true)""")
    op.execute("""CREATE POLICY provider_create ON public.app_config FOR INSERT TO balagh_api
        WITH CHECK(key='ai_controls' AND jsonb_typeof(value)='object')""")
    op.execute("""CREATE POLICY provider_change ON public.app_config FOR UPDATE TO balagh_api
        USING(key='ai_controls') WITH CHECK(key='ai_controls' AND jsonb_typeof(value)='object')""")
    op.execute("""ALTER TABLE public.worker_health ADD COLUMN capabilities jsonb
        NOT NULL DEFAULT '{}'::jsonb""")


def downgrade() -> None:
    record("downgrade")
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT FROM public.ai_executions)
        OR EXISTS(SELECT FROM public.app_config WHERE key='ai_controls') THEN
        RAISE EXCEPTION 'Retain AI execution records and controls'; END IF; END $$""")
    op.execute("DROP POLICY provider_create ON public.app_config")
    op.execute("DROP POLICY provider_change ON public.app_config")
    op.execute("ALTER TABLE public.worker_health DROP COLUMN capabilities")
    op.execute("DROP TABLE public.ai_executions")
