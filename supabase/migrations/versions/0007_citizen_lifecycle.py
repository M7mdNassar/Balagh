"""Enable scoped citizen tracking, evidence, feedback and reopening."""

import sqlalchemy as sa
from alembic import context, op

revision = "0007"
down_revision = "0006"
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


ACCESS = {
    "website_login_tokens": ("SELECT", "INSERT", "UPDATE (used_at)"),
    "citizen_sessions": ("SELECT", "INSERT", "UPDATE (revoked_at)"),
    "report_feedback": ("SELECT", "INSERT"),
    "report_reopen_requests": ("SELECT", "INSERT", "UPDATE (decision, decided_at, decided_by)"),
}


def upgrade() -> None:
    audit("upgrade")
    op.execute("REVOKE UPDATE (id) ON public.staff_accounts FROM balagh_api")
    op.execute("GRANT INSERT (municipality_id,name) ON public.departments TO balagh_api")
    op.execute("""CREATE POLICY balagh_api_insert ON public.departments
                   FOR INSERT TO balagh_api WITH CHECK (true)""")
    op.execute("""GRANT INSERT
           (municipality_id,username,password_hash,full_name,role,department_id,is_active),
                   UPDATE (full_name,department_id,is_active)
           ON public.staff_accounts TO balagh_api""")
    op.execute("""CREATE POLICY balagh_api_insert ON public.staff_accounts
                   FOR INSERT TO balagh_api WITH CHECK (role IN ('HEAD','EMPLOYEE'))""")
    op.execute("""ALTER POLICY balagh_api_update ON public.staff_accounts
                   WITH CHECK (role IN ('HEAD','EMPLOYEE'))""")
    op.execute("""ALTER TABLE public.reports ADD COLUMN public_resolution text""")
    op.execute("GRANT UPDATE (public_resolution) ON public.reports TO balagh_api")
    op.execute("""CREATE TABLE public.report_reopen_requests (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        created_at timestamptz NOT NULL DEFAULT now(),
        municipality_id uuid NOT NULL, citizen_id uuid NOT NULL, report_id uuid NOT NULL,
        reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 600),
        decision text CHECK (decision IN ('APPROVED', 'DECLINED')),
        decided_at timestamptz, decided_by uuid,
        CHECK ((decision IS NULL AND decided_at IS NULL AND decided_by IS NULL)
            OR (decision IS NOT NULL AND decided_at IS NOT NULL AND decided_by IS NOT NULL)),
        FOREIGN KEY (municipality_id,citizen_id,report_id)
            REFERENCES public.reports(municipality_id,citizen_id,id),
        FOREIGN KEY (municipality_id,decided_by)
            REFERENCES public.staff_accounts(municipality_id,id)
    )""")
    op.execute("""CREATE UNIQUE INDEX report_one_pending_reopen ON public.report_reopen_requests
                   (report_id) WHERE decision IS NULL""")
    op.execute("ALTER TABLE public.report_reopen_requests ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON public.report_reopen_requests FROM PUBLIC")
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT FROM pg_roles WHERE rolname='anon') THEN
            REVOKE ALL ON public.report_reopen_requests FROM anon;
        END IF;
        IF EXISTS (SELECT FROM pg_roles WHERE rolname='authenticated') THEN
            REVOKE ALL ON public.report_reopen_requests FROM authenticated;
        END IF;
        IF EXISTS (SELECT FROM pg_roles WHERE rolname='service_role') THEN
            REVOKE ALL ON public.report_reopen_requests FROM service_role;
        END IF;
    END $$""")
    for table, grants in ACCESS.items():
        for grant in grants:
            action = grant.split()[0]
            check = "WITH CHECK (true)" if action == "INSERT" else "USING (true)"
            op.execute(f"GRANT {grant} ON public.{table} TO balagh_api")
            op.execute(
                f"CREATE POLICY balagh_api_{action.lower()} ON public.{table} "
                f"FOR {action} TO balagh_api {check}"
            )


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT FROM public.report_reopen_requests)
            OR EXISTS (SELECT FROM public.reports WHERE public_resolution IS NOT NULL)
            OR EXISTS (SELECT FROM public.report_feedback)
        THEN RAISE EXCEPTION 'Citizen lifecycle data exists. Use a forward repair.';
        END IF;
    END $$""")
    audit("downgrade")
    op.execute("DROP POLICY balagh_api_insert ON public.departments")
    op.execute("REVOKE INSERT (municipality_id,name) ON public.departments FROM balagh_api")
    op.execute("DROP POLICY balagh_api_insert ON public.staff_accounts")
    op.execute("""REVOKE INSERT
           (municipality_id,username,password_hash,full_name,role,department_id,is_active),
                   UPDATE (full_name,department_id,is_active)
           ON public.staff_accounts FROM balagh_api""")
    op.execute("ALTER POLICY balagh_api_update ON public.staff_accounts WITH CHECK (false)")
    op.execute("GRANT UPDATE (id) ON public.staff_accounts TO balagh_api")
    for table, grants in ACCESS.items():
        for grant in grants:
            action = grant.split()[0]
            op.execute(f"DROP POLICY balagh_api_{action.lower()} ON public.{table}")
            op.execute(f"REVOKE {grant} ON public.{table} FROM balagh_api")
    op.execute("DROP TABLE public.report_reopen_requests")
    op.execute("ALTER TABLE public.reports DROP COLUMN public_resolution")
