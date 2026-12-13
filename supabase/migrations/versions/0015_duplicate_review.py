"""duplicate review."""

from alembic import op

revision = "0015"
down_revision = "0014"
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
             jsonb_build_object('revision','0015','deployer',CAST(:deployer AS text),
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
    op.execute("""SET LOCAL search_path TO pg_catalog,public,extensions""")
    op.execute("""CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA extensions""")
    op.execute("""GRANT USAGE ON SCHEMA extensions TO balagh_api""")
    op.execute("""ALTER TABLE public.report_relationships ADD COLUMN evidence jsonb""")
    op.execute("""GRANT SELECT, INSERT(municipality_id,primary_report_id,
        secondary_report_id,relationship_type,
 confirmed_by,evidence) ON public.report_relationships TO balagh_api""")
    op.execute("""CREATE POLICY review_relationship ON public.report_relationships
 TO balagh_api USING(true) WITH CHECK(evidence IS NOT NULL)""")
    op.execute("""ALTER TABLE public.ai_suggestion_decisions ALTER COLUMN suggestion_id
        DROP NOT NULL,
 ADD COLUMN dismissed_report_id uuid, ADD CHECK((suggestion_id IS NOT NULL
 AND dismissed_report_id IS NULL) OR (suggestion_id IS NULL AND dismissed_report_id IS NOT NULL
 AND decision='DISMISSED' AND report_id<>dismissed_report_id)),
 ADD FOREIGN KEY(municipality_id,dismissed_report_id) REFERENCES public.reports(municipality_id,id),
 ADD UNIQUE(report_id,dismissed_report_id)""")
    op.execute("""CREATE TABLE public.report_embeddings(
 report_id uuid PRIMARY KEY,municipality_id uuid NOT NULL, embedding vector(384), model text,
 due_at timestamptz NOT NULL DEFAULT now(),attempts int NOT NULL DEFAULT 0,
 token uuid, last_error text, scanned_at timestamptz, candidates jsonb,
 CHECK(attempts BETWEEN 0 AND 3),CHECK((embedding IS NULL)=(model IS NULL)),
 FOREIGN KEY(municipality_id,report_id) REFERENCES public.reports(municipality_id,id))""")
    op.execute("""ALTER TABLE public.report_embeddings ENABLE ROW LEVEL SECURITY""")
    op.execute("""REVOKE ALL ON public.report_embeddings FROM PUBLIC""")
    op.execute("""DO $$ DECLARE r text; BEGIN
 FOR r IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role')
 LOOP EXECUTE format('REVOKE ALL ON public.report_embeddings FROM %I',r); END LOOP;
END $$""")
    op.execute("""CREATE INDEX embedding_due ON public.report_embeddings(due_at)
 WHERE embedding IS NULL AND attempts<3""")
    op.execute("""GRANT SELECT,INSERT(municipality_id,report_id),UPDATE(scanned_at)
 ON public.report_embeddings TO balagh_api""")
    op.execute("""GRANT SELECT,INSERT(municipality_id,report_id),UPDATE(scanned_at,
        candidates,embedding,model,
 due_at,attempts,token,last_error) ON public.report_embeddings TO balagh_worker""")
    op.execute(
        """CREATE POLICY embeddings ON public.report_embeddings TO balagh_worker,balagh_api
            USING(true)"""
    )
    op.execute("""CREATE FUNCTION public.queue_scan() RETURNS trigger LANGUAGE plpgsql
        SECURITY INVOKER
 SET search_path=pg_catalog AS $$ BEGIN
 IF TG_TABLE_NAME='reports' THEN
 INSERT INTO public.report_embeddings(municipality_id,report_id) VALUES(NEW.municipality_id,NEW.id);
 ELSE
 INSERT INTO public.report_embeddings(municipality_id,report_id)
 VALUES(NEW.municipality_id,NEW.report_id) ON CONFLICT(report_id) DO UPDATE SET scanned_at=NULL;
 END IF;
 RETURN NEW; END $$""")
    op.execute("""REVOKE ALL ON FUNCTION public.queue_scan() FROM PUBLIC""")
    op.execute("""CREATE TRIGGER queue_scan AFTER INSERT ON public.reports
 FOR EACH ROW EXECUTE FUNCTION public.queue_scan()""")
    op.execute("""CREATE TRIGGER queue_scan AFTER INSERT ON public.ai_analyses
 FOR EACH ROW EXECUTE FUNCTION public.queue_scan()""")


def downgrade() -> None:
    record("downgrade")
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT FROM public.report_relationships WHERE
        evidence IS NOT NULL)
 OR EXISTS(SELECT FROM public.ai_suggestion_decisions WHERE dismissed_report_id IS NOT NULL)
 OR EXISTS(SELECT FROM public.report_embeddings)
 THEN RAISE EXCEPTION 'Preserve report decisions and jobs with a forward repair'; END IF; END $$""")
    op.execute("""DROP TRIGGER queue_scan ON public.reports""")
    op.execute("""DROP TRIGGER queue_scan ON public.ai_analyses""")
    op.execute("""DROP FUNCTION public.queue_scan()""")
    op.execute("""DROP TABLE public.report_embeddings""")
    op.execute("""ALTER TABLE public.ai_suggestion_decisions DROP COLUMN dismissed_report_id,
 ALTER COLUMN suggestion_id SET NOT NULL""")
    op.execute("""DROP POLICY review_relationship ON public.report_relationships""")
    op.execute("""REVOKE SELECT,INSERT(municipality_id,primary_report_id,
        secondary_report_id,relationship_type,
 confirmed_by,evidence) ON public.report_relationships FROM balagh_api""")
    op.execute("""ALTER TABLE public.report_relationships DROP COLUMN evidence""")
    op.execute("""REVOKE USAGE ON SCHEMA extensions FROM balagh_api""")
