"""staff search."""

from alembic import op

revision = "0017"
down_revision = "0016"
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
             jsonb_build_object('revision','0017','deployer',CAST(:deployer AS text),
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
    op.execute("""CREATE TABLE public.staff_searches(
 staff_id uuid PRIMARY KEY,municipality_id uuid NOT NULL,request_id uuid NOT NULL UNIQUE,
 department_id uuid,admin boolean NOT NULL,question text NOT NULL CHECK(length(question)<=400),
 expires_at timestamptz NOT NULL DEFAULT now()+interval '10 minutes',
 due_at timestamptz NOT NULL DEFAULT now(),token uuid,
 attempts int NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 3),
 matches jsonb,FOREIGN KEY(municipality_id,staff_id)
 REFERENCES public.staff_accounts(municipality_id,id),
 FOREIGN KEY(municipality_id,department_id) REFERENCES public.departments(municipality_id,id))""")
    op.execute("""ALTER TABLE public.staff_searches ENABLE ROW LEVEL SECURITY""")
    op.execute("""REVOKE ALL ON public.staff_searches FROM PUBLIC""")
    op.execute("""DO $$ DECLARE r text; BEGIN
 FOR r IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role')
 LOOP EXECUTE format('REVOKE ALL ON public.staff_searches FROM %I',r); END LOOP;
END $$""")
    op.execute(
        """CREATE POLICY staff_searches ON public.staff_searches TO balagh_api,balagh_worker
        USING(true)"""
    )
    op.execute("""GRANT INSERT,SELECT,UPDATE ON public.staff_searches TO balagh_api""")
    op.execute("""GRANT SELECT,UPDATE(token,attempts,question,due_at,matches),DELETE
 ON public.staff_searches TO balagh_worker""")


def downgrade() -> None:
    record("downgrade")
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT FROM public.staff_searches WHERE expires_at>now())
 THEN RAISE EXCEPTION 'Wait for the short search window to expire'; END IF; END $$""")
    op.execute("""DROP TABLE public.staff_searches""")
