-- Navnidhi — shared PostgreSQL tables in the public schema (idempotent; applied at startup).
-- Stock data (RM register, work orders, FG, dispatch …) lives in one schema per work session: see schema_ws.sql.

CREATE TABLE IF NOT EXISTS app_meta (
    key   text PRIMARY KEY,
    value text NOT NULL
);

-- ---------------------------------------------------------------- users & roles
CREATE TABLE IF NOT EXISTS users (
    id            serial PRIMARY KEY,
    username      text NOT NULL,
    full_name     text NOT NULL DEFAULT '',
    role          text NOT NULL CHECK (role IN ('admin', 'user')),
    password_hash text NOT NULL,
    must_change   boolean NOT NULL DEFAULT false,
    active        boolean NOT NULL DEFAULT true,
    created_at    timestamptz NOT NULL DEFAULT now(),
    last_login    timestamptz
);
-- upgrade from the earlier PIN / three-role scheme (operator, supervisor, admin)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='users' AND column_name='pin_hash') THEN
        ALTER TABLE users RENAME COLUMN pin_hash TO password_hash;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='users'::regclass AND conname='users_role_check'
               AND pg_get_constraintdef(oid) LIKE '%operator%') THEN
        ALTER TABLE users DROP CONSTRAINT users_role_check;
        UPDATE users SET role='user' WHERE role IN ('operator', 'supervisor');
        ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role IN ('admin', 'user'));
    END IF;
END $$;
ALTER TABLE users ADD COLUMN IF NOT EXISTS from_env   boolean NOT NULL DEFAULT false;  -- the .env admin
ALTER TABLE users ADD COLUMN IF NOT EXISTS created_by int REFERENCES users(id);
ALTER TABLE users ADD COLUMN IF NOT EXISTS updated_at timestamptz;
ALTER TABLE users ADD COLUMN IF NOT EXISTS deleted_at timestamptz;              -- soft delete (history keeps the name)
ALTER TABLE users ADD COLUMN IF NOT EXISTS pw_changed_at timestamptz;
-- usernames are unique among users that are not deleted, so a deleted name can be reused
DROP INDEX IF EXISTS ux_users_username;
CREATE UNIQUE INDEX IF NOT EXISTS ux_users_username_live ON users (lower(username)) WHERE deleted_at IS NULL;
-- the shared "RM Desk" account of the old open-access mode is retired
UPDATE users SET active=false, deleted_at=coalesce(deleted_at, now()) WHERE username='rm.desk' AND deleted_at IS NULL;

-- ---------------------------------------------------------------- customers & detected templates
CREATE TABLE IF NOT EXISTS customers (
    code         text PRIMARY KEY,
    name         text NOT NULL,
    has_parties  boolean NOT NULL DEFAULT false,      -- MARKET: rows carry a "J/W Customer"
    active       boolean NOT NULL DEFAULT true,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

-- customer registry managed by the admin (file-name aliases, processing-file names, catch-all)
ALTER TABLE customers ADD COLUMN IF NOT EXISTS aliases    text[] NOT NULL DEFAULT '{}';
ALTER TABLE customers ADD COLUMN IF NOT EXISTS proc_names text[] NOT NULL DEFAULT '{}';
ALTER TABLE customers ADD COLUMN IF NOT EXISTS catch_all  boolean NOT NULL DEFAULT false;
ALTER TABLE customers ADD COLUMN IF NOT EXISTS sort_order int NOT NULL DEFAULT 100;
ALTER TABLE customers ADD COLUMN IF NOT EXISTS in_registry boolean NOT NULL DEFAULT false;  -- false = not yet seeded from config
ALTER TABLE customers ADD COLUMN IF NOT EXISTS deleted_at timestamptz;

-- ---------------------------------------------------------------- audit history (sign-ins, users, customers)
CREATE TABLE IF NOT EXISTS audit_log (
    id             bigserial PRIMARY KEY,
    at             timestamptz NOT NULL DEFAULT now(),
    user_id        int REFERENCES users(id),
    username       text,
    action         text NOT NULL,
    entity         text NOT NULL,
    entity_id      text,
    customer_code  text,
    before         jsonb,
    after          jsonb,
    diff           jsonb,
    reason         text,
    ip             text
);
CREATE INDEX IF NOT EXISTS ix_audit_entity ON audit_log (entity, entity_id, id);
CREATE INDEX IF NOT EXISTS ix_audit_at ON audit_log (at DESC);

-- user activity history (History page): every action with who / when / where
CREATE TABLE IF NOT EXISTS activity_log (
    id             bigserial PRIMARY KEY,
    at             timestamptz NOT NULL DEFAULT now(),
    user_id        int,
    username       text NOT NULL DEFAULT 'system',
    category       text NOT NULL,
    action         text NOT NULL,
    summary        text NOT NULL,
    customer_code  text,
    entity         text,
    entity_id      text,
    details        jsonb,
    ip             text,
    device         text,
    method         text,
    path           text,
    status         int,
    audit_id       bigint UNIQUE
);
CREATE INDEX IF NOT EXISTS ix_activity_at ON activity_log (at DESC);
CREATE INDEX IF NOT EXISTS ix_activity_cat ON activity_log (category, id DESC);
CREATE INDEX IF NOT EXISTS ix_activity_user ON activity_log (username, id DESC);

ALTER TABLE activity_log DROP CONSTRAINT IF EXISTS activity_log_audit_id_key;   -- audit ids repeat across sessions
ALTER TABLE activity_log ADD COLUMN IF NOT EXISTS session_id text DEFAULT nullif(current_setting('navnidhi.session', true), '');
CREATE INDEX IF NOT EXISTS ix_activity_audit ON activity_log (session_id, audit_id) WHERE audit_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_activity_session ON activity_log (session_id, id DESC);

-- ---------------------------------------------------------------- presence (admin: active time per user)
-- One row per user per minute in which the app was open; `active` = keyboard / mouse use in that minute.
CREATE TABLE IF NOT EXISTS user_presence (
    user_id   int NOT NULL,
    username  text NOT NULL,
    minute    timestamptz NOT NULL,
    active    boolean NOT NULL DEFAULT false,
    page      text,
    PRIMARY KEY (user_id, minute)
);
CREATE INDEX IF NOT EXISTS ix_presence_minute ON user_presence (minute);
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_seen timestamptz;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_logout timestamptz;     -- set by sign-out: shows the user as signed out at once

-- ---------------------------------------------------------------- work sessions (one per user per working day)
-- Every session has its own PostgreSQL schema ws_<id> (schema_ws.sql) and its own folder backend/data/sessions/<id>/
-- with the uploaded files, the live workbooks, work orders and billing tables.
CREATE TABLE IF NOT EXISTS work_sessions (
    id           text PRIMARY KEY,
    user_id      int NOT NULL REFERENCES users(id),
    day          date NOT NULL,
    status       text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed', 'discarded', 'archived')),
    origin       text NOT NULL DEFAULT 'fresh' CHECK (origin IN ('fresh', 'copy', 'import')),
    copied_from  text REFERENCES work_sessions(id),
    created_at   timestamptz NOT NULL DEFAULT now(),
    closed_at    timestamptz,
    last_seen    timestamptz,
    note         text
);
CREATE INDEX IF NOT EXISTS ix_ws_user ON work_sessions (user_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS ux_ws_open ON work_sessions (user_id) WHERE status = 'open';

CREATE TABLE IF NOT EXISTS mail_folders (
    account         text NOT NULL,
    folder          text NOT NULL,
    uidvalidity     bigint,
    last_uid        bigint NOT NULL DEFAULT 0,
    synced_at       timestamptz,
    PRIMARY KEY (account, folder)
);

CREATE TABLE IF NOT EXISTS mail_messages (
    id              bigserial PRIMARY KEY,
    account         text NOT NULL,
    folder          text NOT NULL,
    uidvalidity     bigint,
    uid             bigint,                        -- NULL for messages sent from the app
    direction       text NOT NULL DEFAULT 'in' CHECK (direction IN ('in', 'out')),
    message_id      text,
    in_reply_to     text,
    refs            text,
    thread_key      text,
    subject         text NOT NULL DEFAULT '',
    from_name       text,
    from_addr       text,
    to_addrs        jsonb NOT NULL DEFAULT '[]',
    cc_addrs        jsonb NOT NULL DEFAULT '[]',
    reply_to        text,
    sent_at         timestamptz,
    received_at     timestamptz NOT NULL DEFAULT now(),
    snippet         text NOT NULL DEFAULT '',
    body_text       text,
    body_html       text,
    seen            boolean NOT NULL DEFAULT false,
    flagged         boolean NOT NULL DEFAULT false,
    answered        boolean NOT NULL DEFAULT false,
    has_attachments boolean NOT NULL DEFAULT false,
    size            int,
    customer_code   text,
    category        text NOT NULL DEFAULT 'other',
    confidence      int NOT NULL DEFAULT 0,
    reasons         jsonb NOT NULL DEFAULT '[]',
    manual          boolean NOT NULL DEFAULT false,   -- customer / category set by a user
    extra           jsonb
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_mail_uid ON mail_messages (account, folder, uidvalidity, uid) WHERE uid IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_mail_list ON mail_messages (account, folder, sent_at DESC);
CREATE INDEX IF NOT EXISTS ix_mail_cust ON mail_messages (customer_code, category, sent_at DESC);
CREATE INDEX IF NOT EXISTS ix_mail_msgid ON mail_messages (message_id);
CREATE INDEX IF NOT EXISTS ix_mail_thread ON mail_messages (thread_key);

CREATE TABLE IF NOT EXISTS mail_attachments (
    id              bigserial PRIMARY KEY,
    message_id      bigint NOT NULL REFERENCES mail_messages(id) ON DELETE CASCADE,
    part_no         int NOT NULL,                  -- index among the message's attachment parts
    filename        text NOT NULL,
    content_type    text,
    size            int,
    content_id      text,
    inline          boolean NOT NULL DEFAULT false,
    kind            text,                          -- work_order / billing / stock / processing / other
    info            jsonb
);
CREATE INDEX IF NOT EXISTS ix_mail_att ON mail_attachments (message_id);

-- Gmail-style mailbox (Task 51): where a message lives, labels, Gmail ids, extracted data, drafts
ALTER TABLE mail_messages ADD COLUMN IF NOT EXISTS box        text NOT NULL DEFAULT 'inbox';   -- inbox / archive / spam / trash / drafts
ALTER TABLE mail_messages ADD COLUMN IF NOT EXISTS labels     jsonb NOT NULL DEFAULT '[]';     -- Gmail user labels (or the IMAP folder)
ALTER TABLE mail_messages ADD COLUMN IF NOT EXISTS important  boolean NOT NULL DEFAULT false;
ALTER TABLE mail_messages ADD COLUMN IF NOT EXISTS gm_msgid   text;                            -- Gmail X-GM-MSGID (same in every folder)
ALTER TABLE mail_messages ADD COLUMN IF NOT EXISTS gm_thrid   text;
ALTER TABLE mail_messages ADD COLUMN IF NOT EXISTS extracted  jsonb;                           -- data the mail brain pulled out
ALTER TABLE mail_messages ADD COLUMN IF NOT EXISTS ai_summary text;
CREATE INDEX IF NOT EXISTS ix_mail_box ON mail_messages (account, box, sent_at DESC);
CREATE INDEX IF NOT EXISTS ix_mail_gm ON mail_messages (account, gm_msgid) WHERE gm_msgid IS NOT NULL;
ALTER TABLE mail_folders ADD COLUMN IF NOT EXISTS role text;
-- which stock an email is about (work orders / billing): lodha = company's Lodha stock, jobwork = customers' coils
ALTER TABLE mail_messages ADD COLUMN IF NOT EXISTS stock        text;                          -- lodha / jobwork / NULL
ALTER TABLE mail_messages ADD COLUMN IF NOT EXISTS stock_why    jsonb;                         -- reasons shown under "Why?"
ALTER TABLE mail_messages ADD COLUMN IF NOT EXISTS stock_manual boolean NOT NULL DEFAULT false; -- set by hand: never re-sorted
ALTER TABLE mail_messages ADD COLUMN IF NOT EXISTS stock_v      int NOT NULL DEFAULT 0;         -- rules version (re-run when it changes)
CREATE INDEX IF NOT EXISTS ix_mail_stock ON mail_messages (account, stock, sent_at DESC);

CREATE TABLE IF NOT EXISTS mail_drafts (
    id                  bigserial PRIMARY KEY,
    account             text NOT NULL,
    user_id             int,
    mode                text NOT NULL DEFAULT 'new',
    reply_to_id         bigint,
    to_addrs            text NOT NULL DEFAULT '',
    cc_addrs            text NOT NULL DEFAULT '',
    bcc_addrs           text NOT NULL DEFAULT '',
    subject             text NOT NULL DEFAULT '',
    body                text NOT NULL DEFAULT '',
    forward_attachments jsonb NOT NULL DEFAULT '[]',
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_mail_drafts ON mail_drafts (account, updated_at DESC);
-- one time: mail stored by the earlier version (INBOX only) gets its Gmail-style place
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM app_meta WHERE key = 'mail_box_v1') THEN
    UPDATE mail_messages SET box = 'archive' WHERE direction = 'out';
    UPDATE mail_messages SET box = 'archive', labels = jsonb_build_array(folder)
     WHERE direction = 'in' AND upper(folder) <> 'INBOX' AND folder <> '__sent__';
    INSERT INTO app_meta(key, value) VALUES ('mail_box_v1', '1');
  END IF;
END $$;
