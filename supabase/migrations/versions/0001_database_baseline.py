"""Establish the D1–D2 Balagh database baseline."""

import sqlalchemy as sa
from alembic import context, op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TABLES = (
    "municipalities",
    "departments",
    "issue_categories",
    "citizen_accounts",
    "staff_accounts",
    "category_department_mappings",
    "app_config",
    "reports",
    "report_drafts",
    "draft_attachments",
    "report_attachments",
    "report_status_history",
    "report_assignments",
    "report_internal_notes",
    "report_feedback",
    "report_relationships",
    "telegram_updates",
    "telegram_conversations",
    "website_login_tokens",
    "citizen_sessions",
    "staff_sessions",
    "audit_logs",
)

STATUSES = """
    'SUBMITTED', 'NEEDS_INFORMATION', 'UNDER_REVIEW', 'ACCEPTED',
    'IN_PROGRESS', 'RESOLVED', 'CLOSED', 'REJECTED'
"""

SCHEMA = f"""
CREATE TABLE public.municipalities (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    name text NOT NULL,
    code text NOT NULL UNIQUE,
    settings jsonb NOT NULL DEFAULT '{{}}',
    is_active boolean NOT NULL DEFAULT true
);
CREATE TABLE public.departments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL REFERENCES public.municipalities,
    name text NOT NULL,
    is_active boolean NOT NULL DEFAULT true,
    UNIQUE (municipality_id, id)
);
CREATE TABLE public.issue_categories (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL REFERENCES public.municipalities,
    name text NOT NULL,
    slug text NOT NULL,
    review_target_hours integer NOT NULL CHECK (review_target_hours > 0),
    resolution_target_hours integer NOT NULL CHECK (resolution_target_hours > 0),
    requires_evidence boolean NOT NULL DEFAULT false,
    is_active boolean NOT NULL DEFAULT true,
    UNIQUE (municipality_id, slug),
    UNIQUE (municipality_id, id)
);
CREATE TABLE public.citizen_accounts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL REFERENCES public.municipalities,
    telegram_user_id bigint NOT NULL UNIQUE,
    display_name text,
    language_code text,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    is_blocked boolean NOT NULL DEFAULT false,
    UNIQUE (municipality_id, id)
);
CREATE TABLE public.staff_accounts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL REFERENCES public.municipalities,
    username text NOT NULL UNIQUE,
    password_hash text NOT NULL CHECK (password_hash LIKE '$argon2id$%'),
    full_name text NOT NULL,
    role text NOT NULL CHECK (role IN ('EMPLOYEE', 'HEAD', 'ADMIN')),
    department_id uuid,
    is_active boolean NOT NULL DEFAULT true,
    CHECK (role = 'ADMIN' OR department_id IS NOT NULL),
    UNIQUE (municipality_id, id),
    FOREIGN KEY (municipality_id, department_id) REFERENCES public.departments(municipality_id,id)
);
CREATE TABLE public.category_department_mappings (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    category_id uuid NOT NULL,
    department_id uuid NOT NULL,
    UNIQUE (category_id, department_id),
    FOREIGN KEY (municipality_id, category_id)
        REFERENCES public.issue_categories(municipality_id,id),
    FOREIGN KEY (municipality_id, department_id) REFERENCES public.departments(municipality_id,id)
);
CREATE TABLE public.app_config (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL REFERENCES public.municipalities,
    key text NOT NULL,
    value jsonb NOT NULL,
    category text NOT NULL,
    description text,
    updated_by uuid,
    UNIQUE (municipality_id, key),
    FOREIGN KEY (municipality_id, updated_by) REFERENCES public.staff_accounts(municipality_id,id)
);
CREATE TABLE public.reports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    citizen_id uuid NOT NULL,
    category_id uuid NOT NULL,
    reference text NOT NULL UNIQUE,
    description text NOT NULL CHECK (btrim(description) <> ''),
    normalized_description text,
    input_method text NOT NULL CHECK (input_method IN ('TEXT', 'VOICE')),
    status text NOT NULL CHECK (status IN ({STATUSES})),
    priority text CHECK (priority IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    latitude double precision CHECK (latitude BETWEEN -90 AND 90),
    longitude double precision CHECK (longitude BETWEEN -180 AND 180),
    location_text text,
    area text,
    location_confidence text CHECK (location_confidence IN ('EXACT','APPROXIMATE','UNKNOWN')),
    current_department_id uuid,
    current_employee_id uuid,
    received_at timestamptz NOT NULL DEFAULT now(),
    review_due_at timestamptz,
    resolution_due_at timestamptz,
    accepted_at timestamptz,
    resolved_at timestamptz,
    closed_at timestamptz,
    closure_type text CHECK (
        closure_type IN ('VERIFIED','NO_RESPONSE','DUPLICATE_LINKED','ADMINISTRATIVE')
    ),
    client_nonce uuid NOT NULL UNIQUE,
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    CHECK ((latitude IS NULL) = (longitude IS NULL)),
    CHECK ((status = 'CLOSED') = (closure_type IS NOT NULL)),
    UNIQUE (municipality_id, id),
    UNIQUE (municipality_id, citizen_id, id),
    FOREIGN KEY (municipality_id, citizen_id)
        REFERENCES public.citizen_accounts(municipality_id,id),
    FOREIGN KEY (municipality_id, category_id)
        REFERENCES public.issue_categories(municipality_id,id),
    FOREIGN KEY (municipality_id, current_department_id)
        REFERENCES public.departments(municipality_id,id),
    FOREIGN KEY (municipality_id, current_employee_id)
        REFERENCES public.staff_accounts(municipality_id,id)
);
CREATE INDEX reports_municipality_status_idx ON public.reports (municipality_id,status);
CREATE INDEX reports_category_received_idx
    ON public.reports (municipality_id,category_id,received_at);
CREATE INDEX reports_department_idx ON public.reports (current_department_id);
CREATE INDEX reports_employee_idx ON public.reports (current_employee_id);
CREATE INDEX reports_review_due_idx ON public.reports (review_due_at);
CREATE INDEX reports_resolution_due_idx ON public.reports (resolution_due_at);
CREATE INDEX reports_coordinates_idx ON public.reports (latitude,longitude);
CREATE TABLE public.report_drafts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    citizen_id uuid NOT NULL,
    category_id uuid,
    description text,
    input_method text CHECK (input_method IN ('TEXT','VOICE')),
    media_count smallint NOT NULL DEFAULT 0 CHECK (media_count BETWEEN 0 AND 3),
    latitude double precision CHECK (latitude BETWEEN -90 AND 90),
    longitude double precision CHECK (longitude BETWEEN -180 AND 180),
    location_text text,
    area text,
    clarification_count smallint NOT NULL DEFAULT 0 CHECK (clarification_count BETWEEN 0 AND 2),
    location_clarified boolean NOT NULL DEFAULT false,
    client_nonce uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
    expires_at timestamptz NOT NULL,
    ended_at timestamptz,
    CHECK ((latitude IS NULL) = (longitude IS NULL)),
    UNIQUE (municipality_id,id),
    UNIQUE (municipality_id,citizen_id,id),
    FOREIGN KEY (municipality_id, citizen_id)
        REFERENCES public.citizen_accounts(municipality_id,id),
    FOREIGN KEY (municipality_id, category_id)
        REFERENCES public.issue_categories(municipality_id,id)
);
CREATE UNIQUE INDEX report_drafts_active_idx ON public.report_drafts (citizen_id)
    WHERE ended_at IS NULL;
CREATE TABLE public.draft_attachments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    draft_id uuid NOT NULL,
    storage_path text NOT NULL CHECK (btrim(storage_path) <> ''),
    media_type text NOT NULL CHECK (media_type IN ('IMAGE','AUDIO')),
    mime_type text NOT NULL,
    file_size bigint NOT NULL CHECK (file_size > 0),
    display_order smallint NOT NULL,
    CHECK (
        (media_type = 'IMAGE' AND display_order BETWEEN 1 AND 3)
        OR (media_type = 'AUDIO' AND display_order = 1)
    ),
    UNIQUE (draft_id,media_type,display_order),
    FOREIGN KEY (municipality_id,draft_id)
        REFERENCES public.report_drafts(municipality_id,id) ON DELETE CASCADE
);
CREATE TABLE public.report_attachments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    report_id uuid NOT NULL,
    storage_path text NOT NULL CHECK (btrim(storage_path) <> ''),
    media_type text NOT NULL CHECK (media_type IN ('IMAGE','AUDIO','EVIDENCE')),
    mime_type text NOT NULL,
    file_size bigint NOT NULL CHECK (file_size > 0),
    display_order smallint NOT NULL CHECK (display_order > 0),
    CHECK (media_type <> 'IMAGE' OR display_order <= 3),
    CHECK (media_type <> 'AUDIO' OR display_order = 1),
    UNIQUE (report_id,media_type,display_order),
    FOREIGN KEY (municipality_id,report_id) REFERENCES public.reports(municipality_id,id)
);
CREATE TABLE public.report_status_history (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    report_id uuid NOT NULL,
    previous_status text CHECK (previous_status IN ({STATUSES})),
    new_status text NOT NULL CHECK (new_status IN ({STATUSES})),
    actor_type text NOT NULL CHECK (actor_type IN ('STAFF','SYSTEM')),
    actor_id uuid,
    reason text,
    citizen_visible boolean NOT NULL DEFAULT false,
    CHECK ((actor_type = 'STAFF') = (actor_id IS NOT NULL)),
    FOREIGN KEY (municipality_id,report_id)
        REFERENCES public.reports(municipality_id,id) ON DELETE RESTRICT,
    FOREIGN KEY (municipality_id,actor_id) REFERENCES public.staff_accounts(municipality_id,id)
);
CREATE INDEX report_status_history_report_created_idx
    ON public.report_status_history (report_id,created_at);
CREATE TABLE public.report_assignments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    report_id uuid NOT NULL,
    previous_department_id uuid,
    new_department_id uuid,
    previous_employee_id uuid,
    new_employee_id uuid,
    assigned_by uuid NOT NULL,
    reason text,
    FOREIGN KEY (municipality_id,report_id)
        REFERENCES public.reports(municipality_id,id) ON DELETE RESTRICT,
    FOREIGN KEY (municipality_id,assigned_by) REFERENCES public.staff_accounts(municipality_id,id),
    FOREIGN KEY (municipality_id,previous_department_id)
        REFERENCES public.departments(municipality_id,id),
    FOREIGN KEY (municipality_id,new_department_id)
        REFERENCES public.departments(municipality_id,id),
    FOREIGN KEY (municipality_id,previous_employee_id)
        REFERENCES public.staff_accounts(municipality_id,id),
    FOREIGN KEY (municipality_id,new_employee_id)
        REFERENCES public.staff_accounts(municipality_id,id)
);
CREATE TABLE public.report_internal_notes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    report_id uuid NOT NULL,
    author_id uuid NOT NULL,
    body text NOT NULL,
    FOREIGN KEY (municipality_id,report_id) REFERENCES public.reports(municipality_id,id),
    FOREIGN KEY (municipality_id,author_id) REFERENCES public.staff_accounts(municipality_id,id)
);
CREATE TABLE public.report_feedback (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    report_id uuid NOT NULL UNIQUE,
    citizen_id uuid NOT NULL,
    rating smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comment text,
    FOREIGN KEY (municipality_id,citizen_id,report_id)
        REFERENCES public.reports(municipality_id,citizen_id,id)
);
CREATE TABLE public.report_relationships (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    primary_report_id uuid NOT NULL,
    secondary_report_id uuid NOT NULL,
    relationship_type text NOT NULL CHECK (relationship_type IN ('DUPLICATE_OF','RELATED_TO')),
    confirmed_by uuid NOT NULL,
    confirmed_at timestamptz NOT NULL DEFAULT now(),
    CHECK (primary_report_id <> secondary_report_id),
    UNIQUE (primary_report_id,secondary_report_id,relationship_type),
    FOREIGN KEY (municipality_id,primary_report_id) REFERENCES public.reports(municipality_id,id),
    FOREIGN KEY (municipality_id,secondary_report_id) REFERENCES public.reports(municipality_id,id),
    FOREIGN KEY (municipality_id,confirmed_by) REFERENCES public.staff_accounts(municipality_id,id)
);
CREATE UNIQUE INDEX reports_one_duplicate_target_idx
    ON public.report_relationships (secondary_report_id) WHERE relationship_type = 'DUPLICATE_OF';
CREATE TABLE public.telegram_updates (
    update_id bigint PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    received_at timestamptz NOT NULL DEFAULT now(),
    processing_status text NOT NULL CHECK (processing_status IN ('PROCESSING','PROCESSED','FAILED'))
);
CREATE TABLE public.telegram_conversations (
    citizen_id uuid PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    state text NOT NULL DEFAULT 'IDLE' CHECK (state IN (
        'IDLE','AWAITING_CATEGORY','AWAITING_DESCRIPTION','AWAITING_VOICE_CONFIRM',
        'AWAITING_MEDIA','AWAITING_LOCATION','AWAITING_CLARIFICATION','AWAITING_CONFIRM',
        'AWAITING_INFO_RESPONSE'
    )),
    active_draft_id uuid,
    awaiting_report_id uuid,
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (municipality_id,citizen_id) REFERENCES public.citizen_accounts(municipality_id,id),
    FOREIGN KEY (municipality_id,citizen_id,active_draft_id)
        REFERENCES public.report_drafts(municipality_id,citizen_id,id),
    FOREIGN KEY (municipality_id,citizen_id,awaiting_report_id)
        REFERENCES public.reports(municipality_id,citizen_id,id)
);
CREATE TABLE public.website_login_tokens (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    citizen_id uuid NOT NULL,
    token_hash text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    FOREIGN KEY (municipality_id,citizen_id) REFERENCES public.citizen_accounts(municipality_id,id)
);
CREATE TABLE public.citizen_sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    citizen_id uuid NOT NULL,
    session_hash text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    FOREIGN KEY (municipality_id,citizen_id) REFERENCES public.citizen_accounts(municipality_id,id)
);
CREATE TABLE public.staff_sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid NOT NULL,
    staff_id uuid NOT NULL,
    session_hash text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    FOREIGN KEY (municipality_id,staff_id) REFERENCES public.staff_accounts(municipality_id,id)
);
CREATE TABLE public.audit_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    municipality_id uuid REFERENCES public.municipalities,
    actor_type text NOT NULL CHECK (actor_type IN ('STAFF','SYSTEM','CITIZEN','DEPLOYER')),
    actor_id uuid,
    action text NOT NULL,
    entity_type text NOT NULL,
    entity_id uuid,
    metadata jsonb NOT NULL DEFAULT '{{}}',
    CHECK (
        municipality_id IS NOT NULL
        OR (actor_type = 'DEPLOYER' AND action = 'MIGRATION_APPLIED' AND entity_type = 'MIGRATION')
    )
);
"""

APPEND_ONLY = ("report_status_history", "report_assignments", "audit_logs")


def upgrade() -> None:
    deployer = context.get_x_argument(as_dictionary=True).get("deployer", "").strip()
    if not deployer or len(deployer) > 128:
        raise ValueError("Pass -x deployer=<operator identifier> (1–128 characters).")

    op.execute(SCHEMA)
    for table in (*TABLES, "alembic_version"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON public.{table} FROM PUBLIC")
        # These roles are provisioned by Supabase and absent in vanilla PostgreSQL.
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

    op.execute("""
        CREATE FUNCTION public.balagh_reject_history_mutation() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog AS $$
        BEGIN
            RAISE EXCEPTION 'Append-only relation: %', TG_TABLE_NAME USING ERRCODE = '55000';
        END
        $$
    """)
    for table in APPEND_ONLY:
        op.execute(f"""
            CREATE TRIGGER balagh_reject_history_mutation
            BEFORE UPDATE OR DELETE OR TRUNCATE ON public.{table}
            FOR EACH STATEMENT EXECUTE FUNCTION public.balagh_reject_history_mutation()
        """)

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
                op.inline_literal("database_role"),
                sa.literal_column("current_user"),
            ),
        )
    )


def downgrade() -> None:
    tables = ", ".join(f"public.{table}" for table in TABLES)
    op.execute(f"LOCK TABLE {tables} IN ACCESS EXCLUSIVE MODE")
    populated = " OR ".join(
        f"EXISTS (SELECT FROM public.{table})" for table in TABLES if table != "audit_logs"
    )
    op.execute(f"""
        DO $$
        BEGIN
            IF {populated}
                OR EXISTS (SELECT FROM public.audit_logs WHERE municipality_id IS NOT NULL)
            THEN
                RAISE EXCEPTION 'Refusing to remove a populated Balagh baseline';
            END IF;
        END
        $$
    """)
    for table in reversed(TABLES):
        op.drop_table(table, schema="public")
    op.execute("DROP FUNCTION public.balagh_reject_history_mutation()")
