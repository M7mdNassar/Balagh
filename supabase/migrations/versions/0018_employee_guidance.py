"""Extend internal scope for owner-reviewed staff guidance and cited answers."""

from alembic import op

revision = "0018"
down_revision = "0017"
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
             jsonb_build_object('revision','0018','deployer',CAST(:deployer AS text),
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
    # Preserve both original checks for ordinary editions. Only the operator
    # can supply the approval for an INTERNAL edition spanning departments.
    op.execute("""ALTER TABLE public.knowledge_editions
        ADD COLUMN operator_guidance text,
        ALTER COLUMN created_by DROP NOT NULL,
        DROP CONSTRAINT knowledge_editions_check,
        DROP CONSTRAINT knowledge_editions_check1,
        ADD CONSTRAINT approved_scope CHECK (
          (operator_guidance IS NULL AND created_by IS NOT NULL
            AND (department_id IS NULL)=(visibility='PUBLIC')
            AND (state IN ('DRAFT','ARCHIVED') OR
                (approved_at IS NOT NULL AND approved_by IS NOT NULL)))
          OR (operator_guidance IS NOT NULL AND length(btrim(operator_guidance))>0
            AND department_id IS NULL AND visibility='INTERNAL' AND approved_at IS NOT NULL
            AND state IN ('ACTIVE','RETIRED','ARCHIVED')) )""")
    op.execute("""ALTER TABLE public.staff_searches
       ADD COLUMN staff_role text CHECK(staff_role IN ('ADMIN','HEAD','EMPLOYEE')),
       ADD COLUMN locale text NOT NULL DEFAULT 'ar' CHECK(locale IN ('ar','en')),
       ADD COLUMN answer text CHECK(length(answer)<=1250)""")
    op.execute("GRANT UPDATE(answer) ON public.staff_searches TO balagh_worker")
    op.execute("GRANT SELECT(embedding_version) ON public.knowledge_documents TO balagh_api")
    op.execute("""GRANT SELECT(id,municipality_id,role,department_id,is_active)
        ON public.staff_accounts TO balagh_worker""")
    op.execute("""CREATE POLICY current_search_actor ON public.staff_accounts FOR SELECT
        TO balagh_worker USING(is_active AND EXISTS (
          SELECT FROM public.staff_searches s WHERE s.staff_id=staff_accounts.id
          AND s.municipality_id=staff_accounts.municipality_id AND s.expires_at>now()
          AND s.matches IS NULL))""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
       IF EXISTS(SELECT FROM public.knowledge_editions WHERE operator_guidance IS NOT NULL)
         OR EXISTS(SELECT FROM public.staff_searches WHERE expires_at>now())
       THEN RAISE EXCEPTION 'Preserve guidance and active searches with a forward repair';
       END IF; END $$""")
    record("downgrade")
    op.execute("DROP POLICY current_search_actor ON public.staff_accounts")
    op.execute("""REVOKE SELECT(id,municipality_id,role,department_id,is_active)
        ON public.staff_accounts FROM balagh_worker""")
    op.execute("REVOKE SELECT(embedding_version) ON public.knowledge_documents FROM balagh_api")
    op.execute("""ALTER TABLE public.staff_searches DROP COLUMN answer,
        DROP COLUMN locale,DROP COLUMN staff_role""")
    op.execute("""ALTER TABLE public.knowledge_editions
        DROP CONSTRAINT approved_scope, DROP COLUMN operator_guidance,
        ALTER COLUMN created_by SET NOT NULL,
        ADD CONSTRAINT knowledge_editions_check
          CHECK ((department_id IS NULL)=(visibility='PUBLIC')),
        ADD CONSTRAINT knowledge_editions_check1 CHECK (state IN ('DRAFT','ARCHIVED')
          OR (approved_at IS NOT NULL AND approved_by IS NOT NULL))""")
