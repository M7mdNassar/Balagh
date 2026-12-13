"""read only metrics."""

from alembic import op

revision = "0016"
down_revision = "0015"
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
             jsonb_build_object('revision','0016','deployer',CAST(:deployer AS text),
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
    op.execute("""CREATE ROLE balagh_analytics NOLOGIN NOINHERIT""")
    op.execute("""GRANT USAGE ON SCHEMA public TO balagh_analytics""")
    op.execute("""GRANT balagh_analytics TO balagh_api WITH INHERIT FALSE, SET TRUE""")
    op.execute(
        """GRANT SELECT(municipality_id,id,category_id,received_at,current_department_id,
        current_employee_id,status,review_due_at,resolution_due_at,accepted_at,resolved_at,
        latitude,longitude) ON public.reports TO balagh_analytics"""
    )
    op.execute(
        """CREATE POLICY metrics ON public.reports FOR SELECT TO balagh_analytics USING(true)"""
    )
    op.execute("""GRANT SELECT(id,name) ON public.departments TO balagh_analytics""")
    op.execute(
        """CREATE POLICY metrics ON public.departments FOR SELECT TO balagh_analytics USING(true)"""
    )
    op.execute(
        """GRANT SELECT(id,name) ON public.issue_categories TO balagh_analytics"""
    )
    op.execute(
        """CREATE POLICY metrics ON public.issue_categories FOR SELECT TO balagh_analytics
            USING(true)"""
    )
    op.execute(
        """GRANT SELECT(id,full_name) ON public.staff_accounts TO balagh_analytics"""
    )
    op.execute(
        """CREATE POLICY metrics ON public.staff_accounts FOR SELECT TO balagh_analytics
            USING(true)"""
    )
    op.execute(
        """GRANT SELECT(report_id,previous_employee_id,previous_department_id,
        new_department_id) ON public.report_assignments TO balagh_analytics"""
    )
    op.execute(
        """CREATE POLICY metrics ON public.report_assignments FOR SELECT TO
            balagh_analytics USING(true)"""
    )
    op.execute(
        """GRANT SELECT(report_id,new_status,created_at) ON public.report_status_history TO
            balagh_analytics"""
    )
    op.execute(
        """CREATE POLICY metrics ON public.report_status_history FOR SELECT TO
            balagh_analytics USING(true)"""
    )
    op.execute(
        """GRANT SELECT(report_id,rating,comment) ON public.report_feedback TO balagh_analytics"""
    )
    op.execute(
        """CREATE POLICY metrics ON public.report_feedback FOR SELECT TO balagh_analytics
            USING(true)"""
    )
    op.execute(
        """GRANT SELECT(report_id) ON public.report_reopen_requests TO balagh_analytics"""
    )
    op.execute(
        """CREATE POLICY metrics ON public.report_reopen_requests FOR SELECT TO
            balagh_analytics USING(true)"""
    )
    op.execute(
        """GRANT SELECT(report_id,status,agent_name,duration_ms) ON public.ai_agent_runs TO
            balagh_analytics"""
    )
    op.execute(
        """CREATE POLICY metrics ON public.ai_agent_runs FOR SELECT TO balagh_analytics
            USING(true)"""
    )
    op.execute(
        """GRANT SELECT(report_id,status) ON public.ai_suggestions TO balagh_analytics"""
    )
    op.execute(
        """CREATE POLICY metrics ON public.ai_suggestions FOR SELECT TO balagh_analytics
            USING(true)"""
    )


def downgrade() -> None:
    record("downgrade")
    op.execute("""DROP POLICY metrics ON public.reports""")
    op.execute(
        """REVOKE SELECT(municipality_id,id,category_id,received_at,current_department_id,
        current_employee_id,status,review_due_at,resolution_due_at,accepted_at,resolved_at,
        latitude,longitude) ON public.reports FROM balagh_analytics"""
    )
    op.execute("""DROP POLICY metrics ON public.departments""")
    op.execute("""REVOKE SELECT(id,name) ON public.departments FROM balagh_analytics""")
    op.execute("""DROP POLICY metrics ON public.issue_categories""")
    op.execute(
        """REVOKE SELECT(id,name) ON public.issue_categories FROM balagh_analytics"""
    )
    op.execute("""DROP POLICY metrics ON public.staff_accounts""")
    op.execute(
        """REVOKE SELECT(id,full_name) ON public.staff_accounts FROM balagh_analytics"""
    )
    op.execute("""DROP POLICY metrics ON public.report_assignments""")
    op.execute(
        """REVOKE SELECT(report_id,previous_employee_id,previous_department_id,
        new_department_id) ON public.report_assignments FROM balagh_analytics"""
    )
    op.execute("""DROP POLICY metrics ON public.report_status_history""")
    op.execute(
        """REVOKE SELECT(report_id,new_status,created_at) ON public.report_status_history
            FROM balagh_analytics"""
    )
    op.execute("""DROP POLICY metrics ON public.report_feedback""")
    op.execute(
        """REVOKE SELECT(report_id,rating,comment) ON public.report_feedback FROM
            balagh_analytics"""
    )
    op.execute("""DROP POLICY metrics ON public.report_reopen_requests""")
    op.execute(
        """REVOKE SELECT(report_id) ON public.report_reopen_requests FROM balagh_analytics"""
    )
    op.execute("""DROP POLICY metrics ON public.ai_agent_runs""")
    op.execute(
        """REVOKE SELECT(report_id,status,agent_name,duration_ms) ON public.ai_agent_runs
            FROM balagh_analytics"""
    )
    op.execute("""DROP POLICY metrics ON public.ai_suggestions""")
    op.execute(
        """REVOKE SELECT(report_id,status) ON public.ai_suggestions FROM balagh_analytics"""
    )
    op.execute("""REVOKE balagh_analytics FROM balagh_api""")
    op.execute("""REVOKE USAGE ON SCHEMA public FROM balagh_analytics""")
    op.execute("""DROP ROLE balagh_analytics""")
