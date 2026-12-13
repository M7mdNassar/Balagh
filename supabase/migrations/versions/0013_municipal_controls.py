"""municipal controls."""

from alembic import op

revision = "0013"
down_revision = "0012"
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
             jsonb_build_object('revision','0013','deployer',CAST(:deployer AS text),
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
    op.execute("""GRANT UPDATE(role) ON public.staff_accounts TO balagh_api""")
    op.execute("""GRANT UPDATE(name,is_active) ON public.departments TO balagh_api""")
    op.execute(
        """CREATE POLICY edit_dept ON public.departments FOR UPDATE TO balagh_api USING(true)"""
    )
    op.execute("""GRANT INSERT(municipality_id,name,slug,review_target_hours,
        resolution_target_hours,
 requires_evidence,is_active),UPDATE(name,review_target_hours,resolution_target_hours,
 requires_evidence,is_active) ON public.issue_categories TO balagh_api""")
    op.execute(
        """CREATE POLICY add_category ON public.issue_categories FOR INSERT TO balagh_api
            WITH CHECK(true)"""
    )
    op.execute(
        """CREATE POLICY edit_category ON public.issue_categories FOR UPDATE TO balagh_api
            USING(true)"""
    )
    op.execute(
        """GRANT INSERT,DELETE ON public.category_department_mappings TO balagh_api"""
    )
    op.execute(
        """CREATE POLICY map_insert ON public.category_department_mappings FOR INSERT TO
            balagh_api WITH CHECK(true)"""
    )
    op.execute(
        """CREATE POLICY map_delete ON public.category_department_mappings FOR DELETE TO
            balagh_api USING(true)"""
    )
    op.execute(
        """GRANT SELECT(municipality_id,created_at,action,entity_type,actor_type) ON
            public.audit_logs TO balagh_api"""
    )
    op.execute(
        """CREATE POLICY events ON public.audit_logs FOR SELECT TO balagh_api
            USING(municipality_id IS NOT NULL)"""
    )
    op.execute("""GRANT INSERT(municipality_id,key,value,category,updated_by),UPDATE(value,
        updated_by)
 ON public.app_config TO balagh_api""")
    op.execute("""CREATE POLICY feature_create ON public.app_config FOR INSERT TO balagh_api
 WITH CHECK(key='report_analysis_enabled' AND jsonb_typeof(value)='boolean')""")
    op.execute("""CREATE POLICY feature_change ON public.app_config FOR UPDATE TO balagh_api
 USING(key='report_analysis_enabled') WITH CHECK(key='report_analysis_enabled'
 AND jsonb_typeof(value)='boolean')""")
    op.execute("""CREATE TABLE public.worker_health(
 municipality_id uuid PRIMARY KEY REFERENCES public.municipalities,
 sampled_at timestamptz NOT NULL DEFAULT now(), due_notifications int NOT NULL,
 dead_notifications int NOT NULL, pending_questions int NOT NULL, failed_questions int NOT NULL,
 failed_jobs int NOT NULL, workflow boolean NOT NULL)""")
    op.execute("""ALTER TABLE public.worker_health ENABLE ROW LEVEL SECURITY""")
    op.execute("""REVOKE ALL ON public.worker_health FROM PUBLIC""")
    op.execute("""DO $$ DECLARE r text; BEGIN FOREACH r IN ARRAY
        ARRAY['anon','authenticated','service_role'] LOOP
 IF EXISTS(SELECT FROM pg_roles WHERE rolname=r) THEN
 EXECUTE format('REVOKE ALL ON public.worker_health FROM %I',r); END IF; END LOOP; END $$""")
    op.execute(
        """GRANT SELECT,INSERT,UPDATE ON public.worker_health TO balagh_worker"""
    )
    op.execute("""GRANT SELECT ON public.worker_health TO balagh_api""")
    op.execute(
        """CREATE POLICY read_health ON public.worker_health FOR SELECT TO balagh_api USING(true)"""
    )
    op.execute(
        """CREATE POLICY sample ON public.worker_health FOR ALL TO balagh_worker
            USING(true) WITH CHECK(true)"""
    )


def downgrade() -> None:
    record("downgrade")
    op.execute("""DROP TABLE public.worker_health""")
    op.execute("""DROP POLICY feature_change ON public.app_config""")
    op.execute("""DROP POLICY feature_create ON public.app_config""")
    op.execute("""REVOKE INSERT,UPDATE ON public.app_config FROM balagh_api""")
    op.execute("""DROP POLICY events ON public.audit_logs""")
    op.execute("""REVOKE SELECT ON public.audit_logs FROM balagh_api""")
    op.execute("""DROP POLICY map_delete ON public.category_department_mappings""")
    op.execute("""DROP POLICY map_insert ON public.category_department_mappings""")
    op.execute(
        """REVOKE INSERT,DELETE ON public.category_department_mappings FROM balagh_api"""
    )
    op.execute("""DROP POLICY edit_category ON public.issue_categories""")
    op.execute("""DROP POLICY add_category ON public.issue_categories""")
    op.execute("""REVOKE INSERT,UPDATE(name,review_target_hours,resolution_target_hours,
 requires_evidence,is_active) ON public.issue_categories FROM balagh_api""")
    op.execute("""DROP POLICY edit_dept ON public.departments""")
    op.execute(
        """REVOKE UPDATE(name,is_active) ON public.departments FROM balagh_api"""
    )
    op.execute("""REVOKE UPDATE(role) ON public.staff_accounts FROM balagh_api""")
