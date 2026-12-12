"""Add versioned public municipal knowledge and durable citizen questions."""

from alembic import op

revision = "0008"
down_revision = "0007"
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
             jsonb_build_object('revision','0008','deployer',CAST(:deployer AS text),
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
    op.execute("CREATE SCHEMA IF NOT EXISTS extensions")
    op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions")
    op.execute("SET LOCAL search_path TO pg_catalog, public, extensions")
    op.execute("""CREATE TABLE public.knowledge_documents (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        municipality_id uuid NOT NULL REFERENCES public.municipalities(id),
        source_key text NOT NULL, title text NOT NULL, source_url text,
        content_hash char(64) NOT NULL, embedding_version text NOT NULL,
        visibility text NOT NULL DEFAULT 'PUBLIC' CHECK (visibility = 'PUBLIC'),
        active boolean NOT NULL DEFAULT false, approved_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (municipality_id,id)
    )""")
    op.execute("""CREATE UNIQUE INDEX knowledge_one_active_version
        ON public.knowledge_documents(municipality_id,source_key) WHERE active""")
    op.execute("""CREATE TABLE public.knowledge_chunks (
        municipality_id uuid NOT NULL, document_id uuid NOT NULL,
        ordinal integer NOT NULL CHECK (ordinal >= 0), content text NOT NULL,
        embedding vector(384) NOT NULL,
        lexical tsvector GENERATED ALWAYS AS (to_tsvector('simple',content)) STORED,
        PRIMARY KEY (document_id,ordinal),
        FOREIGN KEY (municipality_id,document_id)
            REFERENCES public.knowledge_documents(municipality_id,id)
    )""")
    op.execute(
        "CREATE INDEX knowledge_chunks_lexical ON public.knowledge_chunks USING gin(lexical)"
    )
    op.execute("""CREATE TABLE public.knowledge_questions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        municipality_id uuid NOT NULL, citizen_id uuid NOT NULL, update_id bigint NOT NULL,
        question text NOT NULL CHECK (length(question) <= 400),
        created_at timestamptz NOT NULL DEFAULT now(), due_at timestamptz NOT NULL DEFAULT now(),
        attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
        lease_owner uuid, lease_until timestamptz, finished_at timestamptz,
        answer text, cited_document_ids uuid[] NOT NULL DEFAULT '{}',
        CHECK ((lease_owner IS NULL) = (lease_until IS NULL)),
        UNIQUE (municipality_id,update_id),
        FOREIGN KEY (municipality_id,citizen_id)
            REFERENCES public.citizen_accounts(municipality_id,id)
    )""")
    op.execute("""CREATE UNIQUE INDEX knowledge_one_pending
                   ON public.knowledge_questions(municipality_id,citizen_id)
                   WHERE finished_at IS NULL""")
    op.execute("""CREATE INDEX knowledge_due
                   ON public.knowledge_questions(due_at,id) WHERE finished_at IS NULL""")
    for table in ("knowledge_documents", "knowledge_chunks", "knowledge_questions"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON public.{table} FROM PUBLIC")
        for role in ("anon", "authenticated", "service_role"):
            op.execute(f"""DO $$ BEGIN
                IF EXISTS (SELECT FROM pg_roles WHERE rolname='{role}') THEN
                    REVOKE ALL ON public.{table} FROM {role};
                END IF;
            END $$""")
    op.execute("GRANT USAGE ON SCHEMA extensions TO balagh_worker")
    op.execute(
        "GRANT SELECT ON public.knowledge_documents,public.knowledge_chunks TO balagh_worker"
    )
    op.execute("""CREATE POLICY worker_public_active ON public.knowledge_documents
                   FOR SELECT TO balagh_worker USING (active AND visibility='PUBLIC')""")
    op.execute("""CREATE POLICY worker_public_chunks ON public.knowledge_chunks
                   FOR SELECT TO balagh_worker USING (EXISTS (
                    SELECT FROM public.knowledge_documents d
                    WHERE (d.municipality_id,d.id)=(knowledge_chunks.municipality_id,document_id)
                      AND d.active AND d.visibility='PUBLIC'))""")
    op.execute("""GRANT INSERT (municipality_id,citizen_id,update_id,question)
                   ON public.knowledge_questions TO balagh_api""")
    op.execute("""CREATE POLICY api_questions ON public.knowledge_questions
                   FOR INSERT TO balagh_api WITH CHECK (true)""")
    op.execute("""GRANT SELECT, UPDATE
                   (question,due_at,attempts,lease_owner,lease_until,
                    finished_at,answer,cited_document_ids)
                   ON public.knowledge_questions TO balagh_worker""")
    op.execute("""CREATE POLICY worker_questions ON public.knowledge_questions
                   FOR ALL TO balagh_worker USING (true) WITH CHECK (true)""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT FROM public.knowledge_documents)
            OR EXISTS (SELECT FROM public.knowledge_questions)
        THEN RAISE EXCEPTION 'Knowledge data exists. Use a forward repair.';
        END IF;
    END $$""")
    record("downgrade")
    op.execute("REVOKE USAGE ON SCHEMA extensions FROM balagh_worker")
    op.execute(
        "DROP TABLE public.knowledge_questions,public.knowledge_chunks,public.knowledge_documents"
    )
