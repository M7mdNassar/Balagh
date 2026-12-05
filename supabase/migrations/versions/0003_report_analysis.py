"""Versioned report analysis and append-only staff decisions."""

import sqlalchemy as sa
from alembic import context, op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TABLES = ("ai_analyses", "ai_agent_runs", "ai_suggestions", "ai_suggestion_decisions")

DDL = """
CREATE TABLE public.ai_analyses (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    report_id uuid NOT NULL,
    analysis_version integer NOT NULL CHECK (analysis_version > 0),
    status text NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING','COMPLETE','PARTIAL','FAILED')),
    summary_text text,
    requested_by uuid,
    request_key uuid,
    snapshot jsonb,
    finished_at timestamptz,
    UNIQUE (report_id,analysis_version),
    UNIQUE (municipality_id,report_id,id),
    UNIQUE (report_id,requested_by,request_key),
    CHECK ((requested_by IS NULL) = (request_key IS NULL)),
    CHECK ((status = 'PENDING') = (finished_at IS NULL)),
    FOREIGN KEY (municipality_id,report_id) REFERENCES public.reports(municipality_id,id),
    FOREIGN KEY (municipality_id,requested_by) REFERENCES public.staff_accounts(municipality_id,id)
);
CREATE UNIQUE INDEX ai_analyses_one_pending ON public.ai_analyses (report_id)
    WHERE status='PENDING';

ALTER TABLE public.ai_jobs ALTER COLUMN attachment_id DROP NOT NULL;
ALTER TABLE public.ai_jobs DROP CONSTRAINT ai_jobs_job_type_check;
ALTER TABLE public.ai_jobs ADD COLUMN analysis_id uuid UNIQUE;
ALTER TABLE public.ai_jobs ADD COLUMN provider_metadata jsonb;
ALTER TABLE public.ai_jobs ADD CONSTRAINT ai_jobs_subject_check CHECK (
    (job_type='VLM' AND attachment_id IS NOT NULL AND analysis_id IS NULL)
    OR (job_type='ORCHESTRATION' AND attachment_id IS NULL AND analysis_id IS NOT NULL)
);
ALTER TABLE public.ai_jobs ADD CONSTRAINT ai_jobs_owned_analysis_fk
    FOREIGN KEY (municipality_id,report_id,analysis_id)
    REFERENCES public.ai_analyses(municipality_id,report_id,id);

CREATE TABLE public.ai_agent_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    report_id uuid NOT NULL,
    analysis_id uuid NOT NULL,
    agent_name text NOT NULL CHECK (agent_name IN ('triage','priority','location')),
    agent_version text NOT NULL DEFAULT '1',
    status text NOT NULL CHECK (status IN ('RUNNING','RETRY_PENDING','SUCCEEDED','FAILED')),
    attempt_count integer NOT NULL CHECK (attempt_count BETWEEN 1 AND 3),
    structured_result jsonb,
    error_code text,
    duration_ms integer CHECK (duration_ms >= 0),
    UNIQUE (analysis_id,agent_name),
    UNIQUE (municipality_id,report_id,analysis_id,id),
    FOREIGN KEY (municipality_id,report_id,analysis_id)
        REFERENCES public.ai_analyses(municipality_id,report_id,id)
);
CREATE TABLE public.ai_suggestions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    report_id uuid NOT NULL,
    analysis_id uuid NOT NULL,
    agent_run_id uuid NOT NULL,
    suggestion_type text NOT NULL CHECK (
        suggestion_type IN ('CATEGORY_CHECK','DEPARTMENT','PRIORITY','LOCATION')
    ),
    value text NOT NULL,
    expected_value text,
    reason text NOT NULL,
    evidence jsonb NOT NULL,
    uncertainty text NOT NULL CHECK (uncertainty IN ('LOW','MEDIUM','HIGH')),
    provider text NOT NULL,
    model text NOT NULL,
    status text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','APPLIED','DISMISSED')),
    UNIQUE (analysis_id,suggestion_type),
    UNIQUE (municipality_id,report_id,id),
    FOREIGN KEY (municipality_id,report_id,analysis_id,agent_run_id)
        REFERENCES public.ai_agent_runs(municipality_id,report_id,analysis_id,id)
);
CREATE INDEX ai_suggestions_report_idx ON public.ai_suggestions (report_id,analysis_id);
CREATE TABLE public.ai_suggestion_decisions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    report_id uuid NOT NULL,
    suggestion_id uuid NOT NULL UNIQUE,
    staff_id uuid NOT NULL,
    decision text NOT NULL CHECK (decision IN ('APPLIED','DISMISSED')),
    previous_value text,
    new_value text,
    reason text,
    FOREIGN KEY (municipality_id,report_id,suggestion_id)
        REFERENCES public.ai_suggestions(municipality_id,report_id,id),
    FOREIGN KEY (municipality_id,staff_id) REFERENCES public.staff_accounts(municipality_id,id)
);
CREATE TRIGGER balagh_reject_history_mutation
BEFORE UPDATE OR DELETE OR TRUNCATE ON public.ai_suggestion_decisions
FOR EACH STATEMENT EXECUTE FUNCTION public.balagh_reject_history_mutation();
"""


def deployer() -> str:
    value = context.get_x_argument(as_dictionary=True).get("deployer", "").strip()
    if not value or len(value) > 128:
        raise ValueError("Pass -x deployer=<operator identifier> (1–128 characters).")
    return value


def audit(actor: str, direction: str) -> None:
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
                op.inline_literal("revision"),
                op.inline_literal(revision),
                op.inline_literal("deployer"),
                op.inline_literal(actor),
                op.inline_literal("direction"),
                op.inline_literal(direction),
                op.inline_literal("database_role"),
                sa.literal_column("current_user"),
            ),
        )
    )


def upgrade() -> None:
    actor = deployer()
    op.execute(DDL)
    for table in TABLES:
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON public.{table} FROM PUBLIC")
        op.execute(f"""
            DO $$
            BEGIN
                IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'anon') THEN
                    REVOKE ALL ON public.{table} FROM anon;
                END IF;
                IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'authenticated') THEN
                    REVOKE ALL ON public.{table} FROM authenticated;
                END IF;
            END
            $$
        """)
    audit(actor, "upgrade")


def downgrade() -> None:
    actor = deployer()
    tables = ", ".join(f"public.{table}" for table in TABLES)
    op.execute(f"LOCK TABLE public.ai_jobs, {tables} IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM public.ai_analyses)
                OR EXISTS (SELECT FROM public.ai_jobs WHERE job_type <> 'VLM'
                           OR provider_metadata IS NOT NULL)
            THEN
                RAISE EXCEPTION 'Refusing to remove populated report analysis state';
            END IF;
        END
        $$
    """)
    op.execute("""
        ALTER TABLE public.ai_jobs DROP CONSTRAINT ai_jobs_owned_analysis_fk;
        ALTER TABLE public.ai_jobs DROP CONSTRAINT ai_jobs_subject_check;
        ALTER TABLE public.ai_jobs DROP COLUMN analysis_id, DROP COLUMN provider_metadata;
        ALTER TABLE public.ai_jobs ALTER COLUMN attachment_id SET NOT NULL;
        ALTER TABLE public.ai_jobs ADD CONSTRAINT ai_jobs_job_type_check CHECK (job_type='VLM');
    """)
    for table in reversed(TABLES):
        op.drop_table(table, schema="public")
    audit(actor, "downgrade")
