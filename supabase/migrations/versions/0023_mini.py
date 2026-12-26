"""Telegram Mini App sessions, draft edits and short-lived answers."""

from alembic import op

revision = "0023"
down_revision = "0022"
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
             jsonb_build_object('revision','0023','deployer',CAST(:deployer AS text),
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
    op.execute("""CREATE TABLE public.mini_sessions (
        launch_hash text PRIMARY KEY, session_hash text NOT NULL UNIQUE,
        municipality_id uuid NOT NULL, citizen_id uuid NOT NULL,
        expires_at timestamptz NOT NULL,
        FOREIGN KEY (municipality_id,citizen_id)
            REFERENCES public.citizen_accounts(municipality_id,id))""")
    op.execute("CREATE INDEX mini_expiry ON public.mini_sessions(expires_at)")
    op.execute("ALTER TABLE public.mini_sessions ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON public.mini_sessions FROM PUBLIC")
    op.execute("""DO $$ DECLARE r text; BEGIN
        FOR r IN SELECT rolname FROM pg_roles
            WHERE rolname IN ('anon','authenticated','service_role')
        LOOP EXECUTE format('REVOKE ALL ON public.mini_sessions FROM %I',r); END LOOP;
        END $$""")
    op.execute("GRANT SELECT,INSERT,DELETE ON public.mini_sessions TO balagh_api")
    op.execute(
        "CREATE POLICY mini_api ON public.mini_sessions TO balagh_api USING(true) WITH CHECK(true)"
    )
    op.execute(
        "ALTER TABLE public.report_drafts ADD COLUMN mini_edit text, ADD COLUMN edit_step text"
    )
    op.execute("GRANT UPDATE(display_order) ON public.draft_attachments TO balagh_api")
    op.execute(
        "CREATE POLICY mini_order ON public.draft_attachments FOR UPDATE TO balagh_api "
        "USING(true) WITH CHECK(true)"
    )
    op.execute("""ALTER TABLE public.knowledge_questions ALTER COLUMN update_id DROP NOT NULL,
        ADD COLUMN mini_key uuid, ADD COLUMN mini_answer text,
        ADD CONSTRAINT one_source CHECK ((mini_key IS NULL) <> (update_id IS NULL)),
        ADD UNIQUE(municipality_id,citizen_id,mini_key)""")
    op.execute("""GRANT INSERT(mini_key),SELECT(municipality_id,citizen_id,mini_key,mini_answer,
        cited_document_ids,finished_at,outcome,created_at)
            ON public.knowledge_questions TO balagh_api""")
    op.execute("""CREATE POLICY mini_read ON public.knowledge_questions FOR SELECT TO balagh_api
        USING(mini_key IS NOT NULL AND (finished_at IS NULL
            OR finished_at>now()-interval '10 minutes'))""")
    op.execute("GRANT UPDATE(mini_answer) ON public.knowledge_questions TO balagh_worker")
    op.execute(
        "CREATE INDEX mini_answer_expiry ON public.knowledge_questions(finished_at) "
        "WHERE mini_answer IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT FROM public.knowledge_questions
            WHERE mini_key IS NOT NULL)
        OR EXISTS(SELECT FROM public.report_drafts WHERE mini_edit IS NOT NULL AND ended_at IS NULL)
        THEN RAISE EXCEPTION 'Mini App records exist'; END IF; END $$""")
    op.execute("DROP POLICY mini_read ON public.knowledge_questions")
    op.execute("""REVOKE SELECT(municipality_id,citizen_id,
            cited_document_ids,finished_at,outcome,created_at)
        ON public.knowledge_questions FROM balagh_api""")
    op.execute("""ALTER TABLE public.knowledge_questions DROP COLUMN mini_answer,
        DROP COLUMN mini_key, ALTER COLUMN update_id SET NOT NULL""")
    op.execute("DROP POLICY mini_order ON public.draft_attachments")
    op.execute("REVOKE UPDATE(display_order) ON public.draft_attachments FROM balagh_api")
    op.execute("ALTER TABLE public.report_drafts DROP COLUMN mini_edit,DROP COLUMN edit_step")
    op.execute("DROP TABLE public.mini_sessions")
    record("downgrade")
