"""Durable Telegram notifications, intake claims and image analysis."""

import sqlalchemy as sa
from alembic import context, op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLES = (
    "draft_upload_intents",
    "ai_jobs",
    "image_analyses",
    "notification_jobs",
    "notification_logs",
)

SCHEMA = """
ALTER TABLE public.telegram_updates ADD COLUMN claim_token uuid;
ALTER TABLE public.telegram_updates ADD COLUMN lease_expires_at timestamptz;
ALTER TABLE public.telegram_updates ADD CONSTRAINT telegram_update_lease_pair
    CHECK ((claim_token IS NULL) = (lease_expires_at IS NULL));

ALTER TABLE public.report_drafts ADD COLUMN asr_provider text;
ALTER TABLE public.report_drafts ADD COLUMN asr_model text;
ALTER TABLE public.report_drafts ADD COLUMN asr_duration_ms integer CHECK (asr_duration_ms >= 0);
ALTER TABLE public.report_drafts ADD COLUMN asr_outcome text
    CHECK (asr_outcome IN ('SUCCEEDED','FAILED'));
ALTER TABLE public.report_drafts ADD COLUMN voice_file_id text;
ALTER TABLE public.reports ADD COLUMN asr_provider text;
ALTER TABLE public.reports ADD COLUMN asr_model text;
ALTER TABLE public.reports ADD COLUMN asr_duration_ms integer CHECK (asr_duration_ms >= 0);
CREATE INDEX report_drafts_active_expiry_idx ON public.report_drafts (expires_at)
    WHERE ended_at IS NULL;
ALTER TABLE public.report_attachments ADD CONSTRAINT report_attachment_owned_identity
    UNIQUE (municipality_id, report_id, id);
CREATE INDEX report_attachments_images_idx ON public.report_attachments (id)
    WHERE media_type = 'IMAGE';

CREATE TABLE public.draft_upload_intents (
    storage_path text PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL REFERENCES public.municipalities
);
CREATE INDEX draft_upload_intents_created_idx ON public.draft_upload_intents (created_at);

CREATE TABLE public.ai_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    report_id uuid NOT NULL,
    attachment_id uuid NOT NULL UNIQUE,
    job_type text NOT NULL DEFAULT 'VLM' CHECK (job_type = 'VLM'),
    idempotency_key text NOT NULL UNIQUE,
    status text NOT NULL DEFAULT 'PENDING' CHECK (
        status IN ('PENDING','RUNNING','RETRY_PENDING','SUCCEEDED','FAILED','CANCELLED')
    ),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
    run_after timestamptz NOT NULL DEFAULT now(),
    lease_owner uuid,
    lease_expires_at timestamptz,
    last_error text,
    last_duration_ms integer CHECK (last_duration_ms >= 0),
    started_at timestamptz,
    finished_at timestamptz,
    CHECK ((lease_owner IS NULL) = (lease_expires_at IS NULL)),
    CHECK ((status = 'RUNNING') = (lease_owner IS NOT NULL)),
    FOREIGN KEY (municipality_id, report_id, attachment_id)
        REFERENCES public.report_attachments(municipality_id, report_id, id)
);
CREATE INDEX ai_jobs_due_idx ON public.ai_jobs (run_after,id)
    WHERE status IN ('PENDING','RETRY_PENDING');
CREATE INDEX ai_jobs_lease_idx ON public.ai_jobs (lease_expires_at) WHERE status = 'RUNNING';

CREATE TABLE public.image_analyses (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    report_id uuid NOT NULL,
    attachment_id uuid NOT NULL UNIQUE,
    description text NOT NULL CHECK (char_length(btrim(description)) BETWEEN 1 AND 1000),
    provider text NOT NULL,
    model text NOT NULL,
    duration_ms integer NOT NULL CHECK (duration_ms >= 0),
    FOREIGN KEY (municipality_id, report_id, attachment_id)
        REFERENCES public.report_attachments(municipality_id, report_id, id)
);

CREATE TABLE public.notification_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL REFERENCES public.municipalities,
    report_id uuid,
    recipient_citizen_id uuid NOT NULL,
    notification_type text NOT NULL CHECK (notification_type IN ('SUBMITTED','DRAFT_EXPIRED')),
    idempotency_key text NOT NULL UNIQUE,
    payload jsonb NOT NULL DEFAULT '{}',
    status text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','SENT','FAILED','DEAD')),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    lease_owner uuid,
    lease_expires_at timestamptz,
    last_error text,
    sent_at timestamptz,
    UNIQUE (municipality_id,id),
    CHECK ((lease_owner IS NULL) = (lease_expires_at IS NULL)),
    CHECK (lease_owner IS NULL OR status IN ('PENDING','FAILED')),
    CHECK ((status = 'SENT') = (sent_at IS NOT NULL)),
    CHECK ((notification_type = 'SUBMITTED') = (report_id IS NOT NULL)),
    FOREIGN KEY (municipality_id,recipient_citizen_id)
        REFERENCES public.citizen_accounts(municipality_id,id),
    FOREIGN KEY (municipality_id,recipient_citizen_id,report_id)
        REFERENCES public.reports(municipality_id,citizen_id,id)
);
CREATE INDEX notification_jobs_due_idx ON public.notification_jobs (next_attempt_at,id)
    WHERE status IN ('PENDING','FAILED') AND lease_owner IS NULL;
CREATE INDEX notification_jobs_lease_idx ON public.notification_jobs (lease_expires_at)
    WHERE lease_owner IS NOT NULL;

CREATE TABLE public.notification_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    job_id uuid NOT NULL,
    attempt integer NOT NULL CHECK (attempt > 0),
    delivery_result text NOT NULL CHECK (
        delivery_result IN ('STARTED','SENT','FAILED','LEASE_EXPIRED')
    ),
    error_class text,
    telegram_message_id bigint,
    finished_at timestamptz,
    UNIQUE (job_id,attempt),
    FOREIGN KEY (municipality_id,job_id) REFERENCES public.notification_jobs(municipality_id,id)
);
"""


def _deployer() -> str:
    deployer = context.get_x_argument(as_dictionary=True).get("deployer", "").strip()
    if not deployer or len(deployer) > 128:
        raise ValueError("Pass -x deployer=<operator identifier> (1–128 characters).")
    return deployer


def upgrade() -> None:
    deployer = _deployer()
    op.execute(SCHEMA)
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
    _record_migration(deployer, direction="upgrade")


def _record_migration(deployer: str, *, direction: str) -> None:
    audit = sa.table(
        "audit_logs",
        sa.column("actor_type"),
        sa.column("action"),
        sa.column("entity_type"),
        sa.column("metadata"),
        schema="public",
    )
    op.execute(
        audit.insert().values(
            actor_type=op.inline_literal("DEPLOYER"),
            action=op.inline_literal("MIGRATION_APPLIED"),
            entity_type=op.inline_literal("MIGRATION"),
            metadata=sa.func.jsonb_build_object(
                op.inline_literal("revision"),
                op.inline_literal(revision),
                op.inline_literal("deployer"),
                op.inline_literal(deployer),
                op.inline_literal("direction"),
                op.inline_literal(direction),
                op.inline_literal("database_role"),
                sa.literal_column("current_user"),
            ),
        )
    )


def downgrade() -> None:
    deployer = _deployer()
    tables = ", ".join(f"public.{table}" for table in TABLES)
    op.execute(
        f"LOCK TABLE {tables}, public.report_drafts, public.reports, "
        "public.telegram_updates IN ACCESS EXCLUSIVE MODE"
    )
    populated = " OR ".join(f"EXISTS (SELECT FROM public.{table})" for table in TABLES)
    op.execute(f"""
        DO $$
        BEGIN
            IF {populated}
                OR EXISTS (SELECT FROM public.telegram_updates WHERE claim_token IS NOT NULL)
                OR EXISTS (SELECT FROM public.report_drafts
                           WHERE num_nonnulls(asr_provider, asr_model, asr_duration_ms,
                                              asr_outcome, voice_file_id) > 0)
                OR EXISTS (SELECT FROM public.reports
                           WHERE num_nonnulls(asr_provider, asr_model, asr_duration_ms) > 0)
            THEN
                RAISE EXCEPTION 'Refusing to remove populated durable processing state';
            END IF;
        END
        $$
    """)
    for table in reversed(TABLES):
        op.drop_table(table, schema="public")
    op.execute("""
        DROP INDEX public.report_attachments_images_idx;
        DROP INDEX public.report_drafts_active_expiry_idx;
        ALTER TABLE public.report_attachments DROP CONSTRAINT report_attachment_owned_identity;
        ALTER TABLE public.reports
            DROP COLUMN asr_provider, DROP COLUMN asr_model, DROP COLUMN asr_duration_ms;
        ALTER TABLE public.report_drafts
            DROP COLUMN asr_provider, DROP COLUMN asr_model, DROP COLUMN asr_duration_ms,
            DROP COLUMN asr_outcome, DROP COLUMN voice_file_id;
        ALTER TABLE public.telegram_updates DROP CONSTRAINT telegram_update_lease_pair,
            DROP COLUMN claim_token, DROP COLUMN lease_expires_at;
    """)
    _record_migration(deployer, direction="downgrade")
