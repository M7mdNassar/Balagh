"""reviewed knowledge."""

from alembic import op

revision = "0014"
down_revision = "0013"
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
             jsonb_build_object('revision','0014','deployer',CAST(:deployer AS text),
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
    op.execute("""CREATE TABLE public.knowledge_editions(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),municipality_id uuid NOT NULL,
 series uuid NOT NULL, number integer NOT NULL CHECK(number>0),
 title text NOT NULL, markdown text NOT NULL CHECK(length(markdown) BETWEEN 1 AND 32000),
 department_id uuid, visibility text NOT NULL CHECK(visibility IN ('INTERNAL','PUBLIC')),
 valid_until date, created_by uuid NOT NULL, approved_by uuid, approved_at timestamptz,
 state text NOT NULL DEFAULT 'DRAFT' CHECK(state IN
 ('DRAFT','QUEUED','INDEXING','FAILED','ACTIVE','RETIRED','ARCHIVED')),
 attempts int NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 3),
 token uuid, due_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(municipality_id,id), UNIQUE(municipality_id,series,number),
 FOREIGN KEY(municipality_id,department_id) REFERENCES public.departments(municipality_id,id),
 FOREIGN KEY(municipality_id,created_by) REFERENCES public.staff_accounts(municipality_id,id),
 FOREIGN KEY(municipality_id,approved_by) REFERENCES public.staff_accounts(municipality_id,id),
 CHECK((department_id IS NULL)=(visibility='PUBLIC')),
 CHECK(state IN ('DRAFT','ARCHIVED') OR (approved_at IS NOT NULL AND approved_by IS NOT NULL)))""")
    op.execute("""CREATE UNIQUE INDEX edition_in_progress ON
        public.knowledge_editions(municipality_id,series)
 WHERE state IN ('QUEUED','INDEXING')""")
    op.execute("""CREATE UNIQUE INDEX edition_live ON
        public.knowledge_editions(municipality_id,series)
 WHERE state='ACTIVE'""")
    op.execute("""ALTER TABLE public.knowledge_editions ENABLE ROW LEVEL SECURITY""")
    op.execute("""REVOKE ALL ON public.knowledge_editions FROM PUBLIC""")
    op.execute("""DO $$ DECLARE r text; BEGIN
 FOR r IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role')
 LOOP EXECUTE format('REVOKE ALL ON public.knowledge_editions FROM %I',r); END LOOP;
END $$""")
    op.execute("""GRANT SELECT, INSERT(id,municipality_id,series,number,title,markdown,
        department_id,visibility,
 valid_until,created_by), UPDATE(state,approved_by,approved_at,attempts,due_at)
 ON public.knowledge_editions TO balagh_api""")
    op.execute(
        """GRANT SELECT,UPDATE(state,attempts,token,due_at) ON public.knowledge_editions TO
            balagh_worker"""
    )
    op.execute(
        """CREATE POLICY editions ON public.knowledge_editions TO balagh_api,balagh_worker
            USING(true)"""
    )
    op.execute("""ALTER TABLE public.knowledge_documents DROP CONSTRAINT
        knowledge_documents_visibility_check,
 ADD COLUMN edition_id uuid, ADD FOREIGN KEY(municipality_id,edition_id)
 REFERENCES public.knowledge_editions(municipality_id,id),
 ADD CHECK(visibility='PUBLIC' OR (visibility='INTERNAL' AND edition_id IS NOT NULL)),
 ADD CHECK(edition_id IS NULL OR id=edition_id)""")
    op.execute("""GRANT INSERT(id,municipality_id,source_key,title,content_hash,
        embedding_version,visibility,
 active,approved_at,edition_id), UPDATE(active) ON public.knowledge_documents TO balagh_worker""")
    op.execute("""CREATE POLICY managed_read ON public.knowledge_documents FOR SELECT TO
        balagh_worker
 USING(edition_id IS NOT NULL)""")
    op.execute("""CREATE POLICY managed_insert ON public.knowledge_documents FOR INSERT TO
        balagh_worker
 WITH CHECK(EXISTS(SELECT FROM public.knowledge_editions e WHERE e.id=edition_id
 AND e.state='INDEXING' AND e.visibility=knowledge_documents.visibility
 AND knowledge_documents.source_key='edition-'||e.series::text))""")
    op.execute("""CREATE POLICY managed_retire ON public.knowledge_documents FOR UPDATE TO
        balagh_worker
 USING(edition_id IS NOT NULL) WITH CHECK(NOT active)""")
    op.execute("""GRANT INSERT(municipality_id,document_id,ordinal,content,embedding)
 ON public.knowledge_chunks TO balagh_worker""")
    op.execute("""CREATE POLICY managed_chunks ON public.knowledge_chunks FOR SELECT TO
        balagh_worker
 USING(EXISTS(SELECT FROM public.knowledge_editions e WHERE e.id=document_id
 AND e.state='ACTIVE'))""")
    op.execute("""CREATE POLICY managed_index ON public.knowledge_chunks FOR INSERT TO balagh_worker
 WITH CHECK(EXISTS(SELECT FROM public.knowledge_editions e WHERE e.id=document_id
 AND e.state='INDEXING'))""")

    op.execute("""GRANT SELECT(id,municipality_id,approved_at,active,source_key,visibility,
       content_hash,edition_id) ON public.knowledge_documents TO balagh_api""")
    op.execute("""GRANT SELECT(municipality_id,document_id,ordinal,content,lexical)
       ON public.knowledge_chunks TO balagh_api""")
    op.execute("""CREATE POLICY staff_active ON public.knowledge_documents FOR SELECT
       TO balagh_api USING(active AND approved_at<=now() AND (edition_id IS NULL OR EXISTS(
       SELECT FROM public.knowledge_editions e WHERE e.id=edition_id AND e.state='ACTIVE')))""")
    op.execute("""CREATE POLICY staff_active_chunks ON public.knowledge_chunks FOR SELECT
       TO balagh_api USING(EXISTS(SELECT id FROM public.knowledge_documents WHERE
           id=document_id))""")


def downgrade() -> None:
    op.execute("DROP POLICY staff_active_chunks ON public.knowledge_chunks")
    op.execute("DROP POLICY staff_active ON public.knowledge_documents")
    op.execute("""REVOKE SELECT(id,municipality_id,approved_at,active,source_key,visibility,
       content_hash,edition_id) ON public.knowledge_documents FROM balagh_api""")
    op.execute("""REVOKE SELECT(municipality_id,document_id,ordinal,content,lexical)
       ON public.knowledge_chunks FROM balagh_api""")
    record("downgrade")
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT FROM public.knowledge_editions) THEN
 RAISE EXCEPTION 'Preserve managed editions with a forward repair'; END IF; END $$""")
    op.execute("""DROP POLICY managed_chunks ON public.knowledge_chunks""")
    op.execute("""DROP POLICY managed_index ON public.knowledge_chunks""")
    op.execute("""REVOKE INSERT(municipality_id,document_id,ordinal,content,embedding)
 ON public.knowledge_chunks FROM balagh_worker""")
    op.execute("""DROP POLICY managed_read ON public.knowledge_documents""")
    op.execute("""DROP POLICY managed_insert ON public.knowledge_documents""")
    op.execute("""DROP POLICY managed_retire ON public.knowledge_documents""")
    op.execute("""REVOKE INSERT(id,municipality_id,source_key,title,content_hash,
        embedding_version,visibility,
 active,approved_at,edition_id), UPDATE(active) ON public.knowledge_documents FROM balagh_worker""")
    op.execute("""ALTER TABLE public.knowledge_documents DROP COLUMN edition_id,
 ADD CONSTRAINT knowledge_documents_visibility_check CHECK(visibility='PUBLIC')""")
    op.execute("""DROP TABLE public.knowledge_editions""")
