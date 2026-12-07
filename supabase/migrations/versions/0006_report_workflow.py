"""Enable scoped staff lifecycle changes and durable citizen status notifications."""

import sqlalchemy as sa
from alembic import context, op

revision = "0006"
down_revision = "0005"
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


REPORT_FIELDS = (
    "status, current_department_id, current_employee_id, review_due_at, resolution_due_at, "
    "accepted_at, resolved_at, closed_at, closure_type, information_requested_at, "
    "information_due_at, information_prompt, latitude, longitude, location_text, area, "
    "location_confidence"
)
WORKER_FIELDS = "status, version, closed_at, closure_type"


def notification_checks(workflow: bool) -> None:
    kinds = (
        "'SUBMITTED','DRAFT_EXPIRED','REPORT_STATUS'" if workflow else "'SUBMITTED','DRAFT_EXPIRED'"
    )
    report_condition = (
        "notification_type <> 'DRAFT_EXPIRED'" if workflow else "notification_type = 'SUBMITTED'"
    )
    op.execute(
        "ALTER TABLE public.notification_jobs "
        "DROP CONSTRAINT notification_jobs_notification_type_check, "
        "DROP CONSTRAINT notification_jobs_check3"
    )
    op.execute(
        f"ALTER TABLE public.notification_jobs "
        f"ADD CONSTRAINT notification_jobs_notification_type_check "
        f"CHECK (notification_type IN ({kinds})), "
        f"ADD CONSTRAINT notification_jobs_check3 "
        f"CHECK (({report_condition}) = (report_id IS NOT NULL))"
    )


def upgrade() -> None:
    audit("upgrade")
    op.execute("""ALTER TABLE public.reports
                ADD COLUMN information_requested_at timestamptz,
                ADD COLUMN information_due_at timestamptz,
                ADD COLUMN information_prompt text""")
    op.execute("""CREATE INDEX reports_information_due_idx ON public.reports (information_due_at,id)
                  WHERE status='NEEDS_INFORMATION' AND information_due_at IS NOT NULL""")
    notification_checks(True)
    op.execute(f"GRANT UPDATE ({REPORT_FIELDS}) ON public.reports TO balagh_api")
    op.execute(f"GRANT UPDATE ({WORKER_FIELDS}) ON public.reports TO balagh_worker")
    op.execute("REVOKE UPDATE (id) ON public.reports FROM balagh_worker")
    op.execute("""ALTER POLICY balagh_worker_update ON public.reports
                  WITH CHECK (status='CLOSED' AND closure_type='NO_RESPONSE'
                              AND information_due_at <= now())""")
    op.execute("GRANT SELECT, INSERT ON public.report_assignments TO balagh_api")
    op.execute(
        "CREATE POLICY balagh_api_select ON public.report_assignments "
        "FOR SELECT TO balagh_api USING (true)"
    )
    op.execute(
        "CREATE POLICY balagh_api_insert ON public.report_assignments "
        "FOR INSERT TO balagh_api WITH CHECK (true)"
    )
    op.execute("GRANT SELECT ON public.category_department_mappings TO balagh_api")
    op.execute(
        "CREATE POLICY balagh_api_select ON public.category_department_mappings "
        "FOR SELECT TO balagh_api USING (true)"
    )
    op.execute("GRANT SELECT (id), INSERT ON public.report_status_history TO balagh_worker")
    op.execute(
        "CREATE POLICY balagh_worker_select ON public.report_status_history "
        "FOR SELECT TO balagh_worker USING (true)"
    )
    op.execute("""CREATE POLICY balagh_worker_insert ON public.report_status_history FOR INSERT
                  TO balagh_worker WITH CHECK (actor_type='SYSTEM' AND actor_id IS NULL
                  AND previous_status='NEEDS_INFORMATION' AND new_status='CLOSED')""")
    op.execute("GRANT INSERT ON public.audit_logs TO balagh_worker")
    op.execute("""CREATE POLICY balagh_worker_insert ON public.audit_logs FOR INSERT
                  TO balagh_worker WITH CHECK (actor_type='SYSTEM' AND entity_type='REPORT'
                  AND action='AUTO_CLOSED')""")
    op.execute("""ALTER POLICY balagh_api_insert ON public.audit_logs WITH CHECK (
        actor_type='STAFF' OR (actor_type='SYSTEM' AND entity_type='REPORT'
            AND action='INFO_PROVIDED')
    )""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT FROM public.notification_jobs WHERE notification_type='REPORT_STATUS')
            OR EXISTS (SELECT FROM public.reports WHERE information_requested_at IS NOT NULL)
        THEN RAISE EXCEPTION 'Report workflow state exists. Use a forward repair.';
        END IF;
    END $$""")
    audit("downgrade")
    op.execute(
        "ALTER POLICY balagh_api_insert ON public.audit_logs WITH CHECK (actor_type='STAFF')"
    )
    op.execute("DROP POLICY balagh_worker_insert ON public.audit_logs")
    op.execute("REVOKE INSERT ON public.audit_logs FROM balagh_worker")
    op.execute("DROP POLICY balagh_worker_insert ON public.report_status_history")
    op.execute("DROP POLICY balagh_worker_select ON public.report_status_history")
    op.execute("REVOKE SELECT (id), INSERT ON public.report_status_history FROM balagh_worker")
    op.execute("DROP POLICY balagh_api_select ON public.category_department_mappings")
    op.execute("REVOKE SELECT ON public.category_department_mappings FROM balagh_api")
    op.execute("DROP POLICY balagh_api_insert ON public.report_assignments")
    op.execute("DROP POLICY balagh_api_select ON public.report_assignments")
    op.execute("REVOKE SELECT, INSERT ON public.report_assignments FROM balagh_api")
    op.execute("ALTER POLICY balagh_worker_update ON public.reports WITH CHECK (false)")
    op.execute(f"REVOKE UPDATE ({WORKER_FIELDS}) ON public.reports FROM balagh_worker")
    op.execute("GRANT UPDATE (id) ON public.reports TO balagh_worker")
    op.execute(f"REVOKE UPDATE ({REPORT_FIELDS}) ON public.reports FROM balagh_api")
    notification_checks(False)
    op.execute("DROP INDEX public.reports_information_due_idx")
    op.execute("""ALTER TABLE public.reports DROP COLUMN information_requested_at,
                  DROP COLUMN information_due_at, DROP COLUMN information_prompt""")
