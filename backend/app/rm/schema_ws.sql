-- Navnidhi — tables of ONE work session (applied inside the session's own schema ws_<id>, idempotent).
-- search_path is "ws_<id>, public": users and customers resolve to the shared tables in public.

CREATE TABLE IF NOT EXISTS app_meta (
    key   text PRIMARY KEY,
    value text NOT NULL
);

-- ---------------------------------------------------------------- detected templates
CREATE TABLE IF NOT EXISTS customer_templates (
    id               serial PRIMARY KEY,
    customer_code    text NOT NULL REFERENCES customers(code),
    version          int  NOT NULL,
    is_current       boolean NOT NULL DEFAULT true,
    source_file      text NOT NULL,
    snapshot_date    date,
    sheet            text NOT NULL,
    header_row       int  NOT NULL,
    fields           jsonb NOT NULL,     -- ordered list, one per Excel column
    formulas         jsonb NOT NULL,     -- canonical derived-value formulas found in the sheet
    numbering        jsonb NOT NULL,     -- coil-number scheme inferred from the coil column
    rules            jsonb NOT NULL,     -- verified business rules (receipt rule, ledger identity …)
    detected_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (customer_code, version)
);
CREATE INDEX IF NOT EXISTS ix_tpl_current ON customer_templates (customer_code) WHERE is_current;

-- Market sub-customers ("J/W Customer")
CREATE TABLE IF NOT EXISTS parties (
    id             serial PRIMARY KEY,
    customer_code  text NOT NULL REFERENCES customers(code),
    name           text NOT NULL,
    prefix         text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (customer_code, name)
);

-- Coil-number sequences (one row per prefix). Locked FOR UPDATE while an entry is committed.
CREATE TABLE IF NOT EXISTS coil_sequences (
    prefix         text PRIMARY KEY,
    customer_code  text NOT NULL REFERENCES customers(code),
    party_id       int REFERENCES parties(id),
    pad            int  NOT NULL DEFAULT 2,
    style          text NOT NULL DEFAULT 'lead' CHECK (style IN ('lead', 'tail')),
    last_num       int  NOT NULL DEFAULT 0,
    updated_at     timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- RM register
CREATE TABLE IF NOT EXISTS rm_coils (
    id             bigserial PRIMARY KEY,
    customer_code  text NOT NULL REFERENCES customers(code),
    party_id       int REFERENCES parties(id),
    party_name     text,
    coil_no        text NOT NULL,
    coil_norm      text NOT NULL,
    serial_key     text,                         -- e.g. NG-1515 / M-72-I
    prefix         text,
    seq_num        int,
    batch_no       text,                         -- mill coil / heat / batch number
    batch_norm     text,
    mother_coil    text,
    challan_no     text,
    recv_date      date,
    grade          text,
    thick          numeric(8, 3),
    width          numeric(9, 2),
    length         text,                         -- 'COIL' or sheet length (mm)
    finish         text,
    edge           text,
    nos            numeric(10, 2),
    net_wt         numeric(12, 3) NOT NULL,
    dispatched     numeric(12, 3) NOT NULL DEFAULT 0,
    avail_rm       numeric(12, 3) NOT NULL DEFAULT 0,
    wip            numeric(12, 3) NOT NULL DEFAULT 0,
    avail_fg       numeric(12, 3) NOT NULL DEFAULT 0,
    scrap          numeric(12, 3) NOT NULL DEFAULT 0,
    scrap_adjust   numeric(12, 3),
    bal_scrap      numeric(12, 3),
    location       text,
    remarks        text,
    extra          jsonb NOT NULL DEFAULT '{}'::jsonb,   -- customer-specific columns
    source         text NOT NULL CHECK (source IN ('excel', 'entry')),
    source_file    text,
    source_row     int,
    snapshot_date  date,
    status         text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'reversed', 'reconciled')),
    legacy_dup     boolean NOT NULL DEFAULT false,       -- duplicate already present in the Excel ledger
    version        int NOT NULL DEFAULT 1,
    created_by     int REFERENCES users(id),
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_by     int REFERENCES users(id),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    reversed_by    int REFERENCES users(id),
    reversed_at    timestamptz,
    reversal_reason text,
    CONSTRAINT ck_net_positive CHECK (net_wt > 0 OR source = 'excel')
);
-- duplicate prevention (reversed rows and legacy Excel duplicates are excluded)
CREATE UNIQUE INDEX IF NOT EXISTS ux_rm_coil_norm ON rm_coils (coil_norm)
    WHERE status <> 'reversed' AND NOT legacy_dup;
CREATE UNIQUE INDEX IF NOT EXISTS ux_rm_serial ON rm_coils (customer_code, serial_key)
    WHERE status <> 'reversed' AND NOT legacy_dup AND serial_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_rm_customer ON rm_coils (customer_code, recv_date DESC);
CREATE INDEX IF NOT EXISTS ix_rm_batch ON rm_coils (batch_norm);
CREATE INDEX IF NOT EXISTS ix_rm_live ON rm_coils (customer_code) WHERE source = 'entry' AND status = 'active';

-- ---------------------------------------------------------------- stock movement ledger
CREATE TABLE IF NOT EXISTS stock_ledger (
    id             bigserial PRIMARY KEY,
    coil_id        bigint NOT NULL REFERENCES rm_coils(id),
    customer_code  text NOT NULL,
    movement       text NOT NULL CHECK (movement IN ('OPENING', 'RECEIPT', 'ADJUST', 'REVERSAL', 'EXCEL_SYNC')),
    d_net          numeric(12, 3) NOT NULL DEFAULT 0,
    d_rm           numeric(12, 3) NOT NULL DEFAULT 0,
    d_wip          numeric(12, 3) NOT NULL DEFAULT 0,
    d_fg           numeric(12, 3) NOT NULL DEFAULT 0,
    d_disp         numeric(12, 3) NOT NULL DEFAULT 0,
    d_scrap        numeric(12, 3) NOT NULL DEFAULT 0,
    ref            text,
    note           text,
    created_by     int REFERENCES users(id),
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_ledger_coil ON stock_ledger (coil_id, id);
CREATE INDEX IF NOT EXISTS ix_ledger_customer ON stock_ledger (customer_code, created_at DESC);

-- ---------------------------------------------------------------- audit history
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

-- idempotency keys for create requests (protects against double-submit)
CREATE TABLE IF NOT EXISTS idempotency (
    key        text PRIMARY KEY,
    coil_id    bigint REFERENCES rm_coils(id),
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Excel write-back: where an app entry lives in the customer's stored workbook
ALTER TABLE rm_coils ADD COLUMN IF NOT EXISTS wb_file text;
ALTER TABLE rm_coils ADD COLUMN IF NOT EXISTS wb_row  integer;

-- ---------------------------------------------------------------- work orders → processing entries
-- A posted job work order: its lines are appended to the processing file (live copy) and every input coil's
-- RM row moves RM (and FG on a re-plan) into WIP with remark "PLAN dd.mm.yyyy".
CREATE TABLE IF NOT EXISTS work_orders (
    id              bigserial PRIMARY KEY,
    wo_key          text NOT NULL,                 -- NSL-1247/26-27
    wo_num          int,
    fy              text,
    wo_text         text NOT NULL,                 -- as written: JOB WORK ORDER NSL- 1247/ 26-27
    customer_ref    text,                          -- WORK ORDER NO. : NGI/26-27/322
    customer_code   text REFERENCES customers(code),
    customer_text   text,
    wo_date         date NOT NULL,
    process_centre  text,
    cutter          text,
    instructions    text,
    filename        text,
    file_sha        text,
    file_path       text,
    parsed          jsonb NOT NULL,
    totals          jsonb NOT NULL,
    status          text NOT NULL DEFAULT 'posted' CHECK (status IN ('posted', 'reversed')),
    proc_file       text,                          -- processing workbook (store id) the lines were written to
    created_by      int REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    reversed_by     int REFERENCES users(id),
    reversed_at     timestamptz,
    reversal_reason text
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_wo_key ON work_orders (wo_key) WHERE status = 'posted';
CREATE INDEX IF NOT EXISTS ix_wo_date ON work_orders (wo_date DESC, id DESC);

CREATE TABLE IF NOT EXISTS work_order_coils (
    id              bigserial PRIMARY KEY,
    wo_id           bigint NOT NULL REFERENCES work_orders(id),
    coil_id         bigint NOT NULL REFERENCES rm_coils(id),
    coil_text       text NOT NULL,                 -- coil as written in the work order
    customer_code   text NOT NULL,
    input_wt        numeric(12, 3) NOT NULL,
    outputs_total   numeric(12, 3) NOT NULL,
    scrap_total     numeric(12, 3) NOT NULL,
    take_rm         numeric(12, 3) NOT NULL DEFAULT 0,
    take_fg         numeric(12, 3) NOT NULL DEFAULT 0,
    remark          text NOT NULL,                 -- PLAN dd.mm.yyyy
    before          jsonb NOT NULL,
    after           jsonb NOT NULL,
    wb_file         text,
    wb_row          int
);
CREATE INDEX IF NOT EXISTS ix_woc_wo ON work_order_coils (wo_id);
CREATE INDEX IF NOT EXISTS ix_woc_coil ON work_order_coils (coil_id);

CREATE TABLE IF NOT EXISTS processing_lines (
    id              bigserial PRIMARY KEY,
    wo_id           bigint NOT NULL REFERENCES work_orders(id),
    wo_coil_id      bigint REFERENCES work_order_coils(id),
    coil_id         bigint REFERENCES rm_coils(id),
    line_no         int NOT NULL,
    plan_date       date NOT NULL,
    cust_wo         text,
    wo_text         text,
    coil_no         text NOT NULL,
    input_wt        numeric(12, 3),
    grade           text,
    thick           numeric(8, 3),
    width           text,
    length          text,
    nos             numeric(10, 2),
    planned         numeric(12, 3) NOT NULL,
    wip             numeric(12, 3) NOT NULL,
    cus_name        text,
    location        text,
    condition       text,
    pvc_remarks     text,
    status          text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'reversed')),
    wb_file         text,
    wb_row          int
);
CREATE INDEX IF NOT EXISTS ix_pl_wo ON processing_lines (wo_id, line_no);
CREATE INDEX IF NOT EXISTS ix_pl_coil ON processing_lines (coil_id);

ALTER TABLE stock_ledger DROP CONSTRAINT IF EXISTS stock_ledger_movement_check;
ALTER TABLE stock_ledger ADD CONSTRAINT stock_ledger_movement_check
    CHECK (movement IN ('OPENING', 'RECEIPT', 'ADJUST', 'REVERSAL', 'EXCEL_SYNC', 'PLAN', 'PLAN_REVERSAL',
                        'FG', 'FG_REVERSAL', 'DISPATCH', 'DISPATCH_REVERSAL'));

-- ---------------------------------------------------------------- FG entry (WIP -> finished goods)
-- One posted FG entry = one coil's finished sizes: rows appended to the customer's FG sheet, the processing rows'
-- WIP set to 0, and the RM row's WIP -> Available Qty FG (the planned-vs-actual difference falls into scrap).
CREATE TABLE IF NOT EXISTS fg_batches (
    id              bigserial PRIMARY KEY,
    customer_code   text NOT NULL REFERENCES customers(code),
    coil_id         bigint NOT NULL REFERENCES rm_coils(id),
    coil_no         text NOT NULL,
    process_date    date NOT NULL,
    planned         numeric(12, 3) NOT NULL DEFAULT 0,     -- WIP closed (processing rows' WIP)
    actual          numeric(12, 3) NOT NULL DEFAULT 0,     -- finished goods weighed
    rows_count      int NOT NULL DEFAULT 0,
    note            text,
    before          jsonb NOT NULL,
    after           jsonb NOT NULL,
    wb_file         text,
    rm_row          int,
    status          text NOT NULL DEFAULT 'posted' CHECK (status IN ('posted', 'reversed')),
    created_by      int REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    reversed_by     int REFERENCES users(id),
    reversed_at     timestamptz,
    reversal_reason text
);
CREATE INDEX IF NOT EXISTS ix_fgb_coil ON fg_batches (coil_id, id);
CREATE INDEX IF NOT EXISTS ix_fgb_customer ON fg_batches (customer_code, created_at DESC);

CREATE TABLE IF NOT EXISTS fg_rows (
    id              bigserial PRIMARY KEY,
    batch_id        bigint NOT NULL REFERENCES fg_batches(id),
    customer_code   text NOT NULL,
    line_no         int NOT NULL,
    coil_no         text NOT NULL,
    process_date    date NOT NULL,
    grade           text,
    thick           numeric(8, 3),
    width           text,
    length          text,
    nos             numeric(10, 2),
    qty             numeric(12, 3) NOT NULL,
    cus             text,
    process         text,
    packing         text,
    remarks         text,
    proc_row        int,
    wb_file         text,
    wb_row          int,
    status          text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'dispatched', 'reversed')),
    dispatch_id     bigint
);
CREATE INDEX IF NOT EXISTS ix_fgr_batch ON fg_rows (batch_id, line_no);
CREATE INDEX IF NOT EXISTS ix_fgr_row ON fg_rows (customer_code, wb_row);

-- processing rows closed by an FG entry (their WIP before, so a reversal can put it back)
CREATE TABLE IF NOT EXISTS fg_proc_lines (
    id              bigserial PRIMARY KEY,
    batch_id        bigint NOT NULL REFERENCES fg_batches(id),
    wb_file         text,
    wb_row          int,
    coil_text       text,
    width           text,
    planned         numeric(12, 3),
    wip_before      numeric(12, 3) NOT NULL,
    status          text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'reversed'))
);
CREATE INDEX IF NOT EXISTS ix_fgp_batch ON fg_proc_lines (batch_id);
ALTER TABLE fg_proc_lines ADD COLUMN IF NOT EXISTS wip_after numeric(12, 3);   -- open WIP left (0 = line finished)

-- ---------------------------------------------------------------- dispatch (invoice)
CREATE TABLE IF NOT EXISTS dispatches (
    id              bigserial PRIMARY KEY,
    customer_code   text NOT NULL REFERENCES customers(code),
    invoice_no      int NOT NULL,
    fy              text NOT NULL,
    invoice_text    text NOT NULL,                 -- NS/JW/26-27/507 as written in the FG sheet
    dispatch_date   date NOT NULL,
    source          text NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'billing')),
    billing         jsonb,                         -- billing block the dispatch was prepared from
    totals          jsonb NOT NULL,
    note            text,
    wb_file         text,
    status          text NOT NULL DEFAULT 'posted' CHECK (status IN ('posted', 'reversed')),
    created_by      int REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    reversed_by     int REFERENCES users(id),
    reversed_at     timestamptz,
    reversal_reason text
);
CREATE INDEX IF NOT EXISTS ix_disp_inv ON dispatches (fy, invoice_no);
CREATE INDEX IF NOT EXISTS ix_disp_customer ON dispatches (customer_code, created_at DESC);

CREATE TABLE IF NOT EXISTS dispatch_lines (
    id              bigserial PRIMARY KEY,
    dispatch_id     bigint NOT NULL REFERENCES dispatches(id),
    customer_code   text NOT NULL,
    coil_id         bigint REFERENCES rm_coils(id),
    coil_no         text NOT NULL,
    fg_row          int NOT NULL,                  -- FG sheet row that carries the invoice
    fg_row_id       bigint REFERENCES fg_rows(id), -- when the FG row was made in the app
    width           text,
    length          text,
    nos             numeric(10, 2),
    qty             numeric(12, 3) NOT NULL,
    orig_nos        numeric(10, 2),
    orig_qty        numeric(12, 3),
    full_row        boolean NOT NULL DEFAULT true,
    remainder_row   int,                           -- partial dispatch: the balance row appended to the FG sheet
    prev            jsonb NOT NULL,                -- FG cells before (dispatch date, invoice, nos, qty)
    proc_row        int,
    proc_prev       jsonb,
    billing         jsonb
);
CREATE INDEX IF NOT EXISTS ix_dl_dispatch ON dispatch_lines (dispatch_id);
CREATE INDEX IF NOT EXISTS ix_dl_row ON dispatch_lines (customer_code, fg_row);

CREATE TABLE IF NOT EXISTS dispatch_coils (
    id              bigserial PRIMARY KEY,
    dispatch_id     bigint NOT NULL REFERENCES dispatches(id),
    coil_id         bigint NOT NULL REFERENCES rm_coils(id),
    coil_no         text NOT NULL,
    qty             numeric(12, 3) NOT NULL,
    before          jsonb NOT NULL,
    after           jsonb NOT NULL,
    rm_row          int
);
CREATE INDEX IF NOT EXISTS ix_dc_dispatch ON dispatch_coils (dispatch_id);
CREATE INDEX IF NOT EXISTS ix_dc_coil ON dispatch_coils (coil_id);

ALTER TABLE stock_ledger DROP CONSTRAINT IF EXISTS stock_ledger_movement_check;
ALTER TABLE stock_ledger ADD CONSTRAINT stock_ledger_movement_check
    CHECK (movement IN ('OPENING', 'RECEIPT', 'ADJUST', 'REVERSAL', 'EXCEL_SYNC', 'PLAN', 'PLAN_REVERSAL',
                        'FG', 'FG_REVERSAL', 'DISPATCH', 'DISPATCH_REVERSAL'));

-- ------------------------------------------------------------------ company email (app/mail)

-- free cell edits made in the Excel editor (also listed in History)
CREATE TABLE IF NOT EXISTS sheet_edits (
    id          bigserial PRIMARY KEY,
    at          timestamptz NOT NULL DEFAULT now(),
    user_id     int REFERENCES users(id),
    username    text,
    workbook    text NOT NULL,          -- customer code or _PROCESSING
    file_name   text NOT NULL,
    sheet       text NOT NULL,
    cell        text NOT NULL,
    old_value   text,
    new_value   text,
    batch       text
);
CREATE INDEX IF NOT EXISTS ix_sheet_edits ON sheet_edits (workbook, id DESC);

-- Persistent backup of session files (uploaded workbooks, parsed JSON, live workbooks, manifest.json).
-- Lets work sessions rebuild backend/data/sessions/<id>/ after an ephemeral host disk is wiped (e.g. Render Free).
CREATE TABLE IF NOT EXISTS session_file_backups (
    relpath     text PRIMARY KEY,
    content_gz  bytea NOT NULL,
    size        integer NOT NULL,
    sha256      text NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now()
);

-- production reports → FG was removed; drop its table from sessions created while it existed
DROP TABLE IF EXISTS prod_reports;
