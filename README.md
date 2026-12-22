# Navnidhi · Stock Management Dashboard

Job-work stock dashboard for Navnidhi: customer KPIs (RM / WIP / FG / dispatch / scrap) and coil-level reconciliation of every customer stock file against the **JOB WORK PROCESSING FILE**.

- **Backend**: Python FastAPI (`backend/`). All parsing, KPI calculation and validation happens here.
- **Frontend**: React 18 + Tailwind CSS v4 + Recharts (`frontend/`). It only displays what the API returns.

> **Windows users:** follow [Setup on Windows (from scratch)](#setup-on-windows-from-scratch). In short: install Python, Node.js and PostgreSQL, then double-click `setup_windows.bat` and `start_windows.bat`.

## Run (Linux / macOS / developers)

```bash
# 1. Backend
cd backend
pip install -r requirements.txt
python3 scripts/set_admin.py      # admin sign-in, written to ../.env
bash scripts/setup_db.sh          # PostgreSQL for the RM module (installs PG if missing, idempotent)
python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000

# 2a. Production: build the UI once; FastAPI serves it at http://localhost:8000
cd frontend && npm install && npm run build      # then restart the backend

# 2b. Development: hot-reload UI on :5173 (proxies /api to :8000)
cd frontend && npm install && npm run dev
```

## Setup on Windows (from scratch)

This guide takes a clean Windows 10/11 PC to a running Navnidhi app at **http://localhost:8000**. It takes about 20 minutes, mostly installers. You need an internet connection for the setup only.

### Step 1: Install three programs (one time)

| Program | Version | Download | Important during install |
|---|---|---|---|
| **Python** | 3.12 (3.10 to 3.14 work), 64-bit | https://www.python.org/downloads/windows/ | Tick **"Add python.exe to PATH"** on the first screen |
| **Node.js** | LTS (20 or 22) | https://nodejs.org/ | Defaults are fine |
| **PostgreSQL** | 16 or 17 | https://www.postgresql.org/download/windows/ (EDB installer) | Keep port **5432**. Choose a password for the `postgres` user and **write it down**. Use letters and digits only. Skip Stack Builder at the end. |

To check, open **Command Prompt** (Win + R → `cmd` → Enter) and run:

```bat
python --version
node --version
npm --version
```

All three must print a version. If `python` opens the Microsoft Store, see *Troubleshooting* below.

PostgreSQL installs as a Windows service that starts automatically with the PC. You don't need to start it yourself.

### Step 2: Put the project on the PC

Copy (or unzip) the project folder to a **short path that is not synced by OneDrive**, for example:

```
C:\Navnidhi\navnidhi-dashboard\
    backend\    frontend\    docs\    README.md
    setup_windows.bat    start_windows.bat
```

> Avoid `Desktop`, `Documents` or `OneDrive` folders. OneDrive and long paths lock or break files while the app writes the Excel copies.

### Step 3: Run the setup (one time)

Double-click **`setup_windows.bat`**. It will:

1. Check Python, Node.js and PostgreSQL.
2. Ask for the `postgres` password from Step 1 and create the **`navnidhi`** database. The connection is saved in `backend\local_settings.bat`.
3. Create a private Python environment (`backend\.venv`) and install the backend packages.
4. Install and build the web interface (`frontend\dist`).
5. Create the settings file **`.env`** and ask for the **admin username and password** (typing is hidden). This is the account you sign in with; you add everybody else inside the app. See **Sign-in, roles and users** below.

When it finishes, the window says **Setup complete**. You can run it again at any time; it skips work that is already done.

### Step 4: Start the app

Double-click **`start_windows.bat`**. A black window opens (the server). The moment the server answers, **`open_app.bat`** opens Navnidhi in its own app window (Microsoft Edge, otherwise Google Chrome) at **http://localhost:8000**. Sign in with the admin username and password from Step 3.

> **Spoken greeting on start.** A normal browser tab does not let a page speak until you click once (browser autoplay rule), so the greeting would wait for your first click. The app window from `open_app.bat` is started with its own profile and the autoplay switch, so the greeting is heard the moment your name appears. In `backend\local_settings.bat`: `set NAVNIDHI_APP_WINDOW=0` opens a normal tab instead; `set NAVNIDHI_BROWSER=chrome` prefers Chrome. The app window has its own profile, so allow the microphone once there for "Hey Navnidhi".

- **Keep the black window open** while you use the app. Close it to stop the app.
- On first start the app creates all its database tables automatically.
- If Windows Firewall asks, click **Allow** on *Private networks* if other PCs in the office should use the app. They open `http://<this-PC-IP>:8000`; find the IP with `ipconfig`.

### Step 5: Load your Excel files (first use)

1. Open **Data Uploads** in the sidebar.
2. Drag in the latest files together, all with the same date in the name:
   - `JOB WORK PROCESSING FILE 14.11.2026.xlsx`
   - every customer stock file (`NG STOCK 14.11.2026.xlsx`, `UB STOCK …`, `LLABDHI MANUFACTURING …`, …)
3. Wait about a minute. The app reads every customer's sheet layout and fills the RM register. It also makes its own working copies of the files (`backend\data\rm_workbooks\`); your uploaded files are never changed.

Then everything is ready:
- **Overview / Customers**: the dashboard.
- **RM Entry**: add new coils.
- **Processing Entry**: upload a job work order. The processing rows, WIP, RM and PLAN remark are added automatically.
- **FG Entry**: when a coil comes off the line, type the weighed QTY per finished size. The FG rows, the RM sheet (WIP → FG) and the processing file (WIP = 0) are updated.
- **Dispatch**: pick the FG rows on an invoice, or load a table from BILLING DETAILS.xlsx (**Dispatch → Billing tables**). The FG sheet gets the dispatch date and invoice; RM Dispatched / FG and the processing DISPATCHED QTY are updated.
- **History**: everything that was done.

### Daily use

- Start: double-click `start_windows.bat`. Stop: close its window.
- **Each sign-in day is a work session** (see **Work sessions** below). The first sign-in of a new day opens a completely fresh session and asks whether to **copy yesterday's session** (all files, entries and edits) or start empty.
- New day's files: upload them on **Data Uploads**.
- End of the day: account menu (top right) → **End day & sign out** → **Download zip** gives every updated workbook, named with today's date. Then sign out.
- Add people under **Administration → Users** (admin only). Each person signs in with their own account, so History and every entry show who did what.
- Optional: connect the company mailbox. `setup_windows.bat` asks for the address and the Gmail App Password at the end; later use `change_email_windows.bat` or **Email → ⚙ → Account** (see **Email and Customer Mail** below). Customer emails then appear under **Email** and **Customer Mail**.
- **Do not open files inside `backend\data\` directly in Excel while the app runs.** Excel locks them and the app cannot save. Always use the download buttons.

### Manual setup (if you prefer typing commands)

These commands do the same as `setup_windows.bat` and `start_windows.bat`. Run them in **PowerShell** from the project folder:

```powershell
# 1. database (adjust 17 to your PostgreSQL version)
& "C:\Program Files\PostgreSQL\17\bin\psql.exe" -h 127.0.0.1 -U postgres -c "CREATE DATABASE navnidhi"

# 2. backend
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. frontend
cd ..\frontend
npm install
npm run build

# 4. admin sign-in (asks for username + password, writes .env)
cd ..\backend
.\.venv\Scripts\python.exe scripts\set_admin.py

# 5. run (the password goes inside the URL)
$env:NAVNIDHI_DB_URL = "postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/navnidhi"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

To keep the database setting permanently, run `setx NAVNIDHI_DB_URL "postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/navnidhi"` once, then open a new window.

**Settings** (environment variables, all optional except the database URL):

| Variable | Default | Meaning |
|---|---|---|
| `NAVNIDHI_DB_URL` | `postgresql://postgres@127.0.0.1:5432/navnidhi` | PostgreSQL connection (the setup script writes it to `backend\local_settings.bat`) |
| `NAVNIDHI_PORT` | `8000` | Port used by `start_windows.bat` |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | in `.env` | The first admin account (see **Sign-in, roles and users**) |

### Start automatically when the PC starts (optional)

1. Open **Task Scheduler** and choose **Create Task…**.
2. **General:** name it `Navnidhi`, and select *Run only when user is logged on*.
3. **Triggers:** *At log on*.
4. **Actions:** *Start a program*. Program: `C:\Navnidhi\navnidhi-dashboard\start_windows.bat`. Start in: `C:\Navnidhi\navnidhi-dashboard`.
5. Click OK. The server window appears after every log-on.

### Backup and moving to another PC

Everything the app knows is in two places: the **database** and the **`backend\data`** folder.

```bat
:: backup (Command Prompt, adjust the PostgreSQL version)
"C:\Program Files\PostgreSQL\17\bin\pg_dump.exe" -h 127.0.0.1 -U postgres -Fc navnidhi > C:\Backup\navnidhi.dump
robocopy C:\Navnidhi\navnidhi-dashboard\backend\data C:\Backup\data /E

:: restore on a new PC (after Steps 1-3, with the app stopped)
"C:\Program Files\PostgreSQL\17\bin\pg_restore.exe" -h 127.0.0.1 -U postgres -d navnidhi --clean --if-exists C:\Backup\navnidhi.dump
robocopy C:\Backup\data C:\Navnidhi\navnidhi-dashboard\backend\data /E
```

### Updating to a new version of the code

1. Stop the app.
2. Replace the `backend\app`, `frontend\src` and other code files. **Keep** `backend\data`, `backend\.venv`, `backend\local_settings.bat` and your `.env`.
3. Run `setup_windows.bat` again (it rebuilds the interface).
4. Start the app.

### Troubleshooting

| Symptom | Fix |
|---|---|
| `python` opens the Microsoft Store, or "Python was not found" | Reinstall Python with **"Add python.exe to PATH"** ticked. Or turn off the store alias: Settings → Apps → Advanced app settings → **App execution aliases** → switch off `python.exe` / `python3.exe`. Then open a new Command Prompt. |
| Setup says *Could not connect to PostgreSQL* | Win + R → `services.msc` → start **postgresql-x64-17**. If the password was wrong, delete `backend\local_settings.bat` and run setup again. |
| The password contains `@ : / % & ^` | Change it to letters and digits: `ALTER USER postgres PASSWORD 'NewPass123';` in *SQL Shell (psql)*. Then delete `backend\local_settings.bat` and rerun setup. |
| RM Entry / Processing Entry say *database unavailable* | PostgreSQL is not running or `NAVNIDHI_DB_URL` is wrong. Fix it as above and restart the app. |
| Browser shows *Not Found* or a blank page | The interface is not built. Run `setup_windows.bat` (or `npm run build` in `frontend`), then restart the app. |
| `[Errno 10048]` / address already in use | Port 8000 is taken (often the app is already running in another window). Close that window, or `set NAVNIDHI_PORT=8010` before starting. |
| `npm install` fails behind an office proxy | `npm config set proxy http://proxy:port` and `npm config set https-proxy http://proxy:port`. For pip, add `--proxy http://proxy:port`. |
| PowerShell: *running scripts is disabled* | Use the `.bat` files, or call `.venv\Scripts\python.exe` directly as shown above. Activating the venv is not needed. |
| Saving an entry fails with *permission denied* on an .xlsx | The file is open in Excel from `backend\data\…`. Close it, and use the download buttons instead. |
| Email: *the server rejected the user name / password* | Gmail / Google Workspace need an **App Password** (Google Account → Security → 2-Step Verification → App passwords) and IMAP turned on. Zoho: turn on IMAP access in Zoho Mail settings. Microsoft 365 / Outlook.com mailboxes cannot sign in with a password any more. |
| Email: *cannot find the server* / *no answer* | Check `MAIL_IMAP_HOST` / `MAIL_SMTP_HOST`, the ports and `..._SECURITY` (993 = ssl, 143 = starttls; 465 = ssl, 587 = starttls). An office firewall can block these ports. |
| Sign-in screen says *Admin sign-in is not set up* | `ADMIN_USERNAME` / `ADMIN_PASSWORD` are empty in `.env`. Fill them in with Notepad (or run `backend\.venv\Scripts\python.exe backend\scripts\set_admin.py`) and sign in. No restart needed. |
| Forgot the admin password | Set a new `ADMIN_PASSWORD` in `.env` and save. It works at once and signs out the old sessions. |
| A user forgot their password | An admin opens **Users → ⋯ → Reset password** and gives them the new temporary password. |
| *Too many failed attempts* | 5 wrong passwords for one username from one PC lock that sign-in for 10 minutes. |
| Other PCs cannot open the app | Allow Python in Windows Firewall (Private network) and use `http://<server-IP>:8000`. The server PC must stay on with the black window open. |

## Two stocks: Lodha stock (company main stock) and Job work stock

Right after signing in, the app asks **which stock to work on**:

* **Lodha stock** — Navnidhi's own material: the Lodha main stock book plus the LLP and PVT auto stock books
  (RM coils, WIP, FG, processing, aging). Opens at `/lodha`.
* **Job work stock** — the customers' material: everything that existed before (customer stock files,
  reconciliation, RM / FG / processing entry, dispatch, statements, AI assistant, day sessions).

Press **1** / **2** on the chooser for a quick pick. Switch at any time with the **stock button in the top bar**
(or Account menu → *Switch stock*). The choice is kept for the browser tab and asked again after every sign-in.
The Lodha dashboard does not use the job-work day sessions, so switching never disturbs job-work data.

**Lodha pages:** Overview (totals, books, aging, weekly movement, grade / make / thickness, FG by customer,
today's processing, reserved and oldest coils) · RM stock · FG stock · Processing & WIP · Coil search and the full
coil journey · Data checks · Upload files. Every list exports to Excel. The **book picker** scopes all pages to
All / Lodha / LLP / PVT and the **date picker** opens an older upload.

**Uploading:** on *Upload files* drop the four workbooks — `LODHA STOCK dd.mm.yyyy`, `AUTO STOCK LLP`,
`Auto Stocks PVT`, `LLP PROCESSING`. The type and stock date are detected (or set the date by hand);
re-uploading the same type for the same date replaces the older copy. Any signed-in user can upload; deleting
is admin-only. Files are stored in `backend/data/lodha/` (originals + a parsed cache).
API: `/api/lodha/...` (status, `{date}/summary|rm|fg|processing|coil|search|checks|export/{rm|fg|processing}`, upload, files).
The full analysis of the workbooks is in `docs/LODHA_ANALYSIS.md`.

## File naming (auto-detection)

`<CUSTOMER> [STOCK | JOB WORK STOCK | MANUFACTURING] DD.MM.YYYY.xlsx`, for example `NG STOCK 14.11.2026.xlsx`.
`JOB WORK PROCESSING FILE DD.MM.YYYY.xlsx` is the processing register. Files with the same date form one **snapshot**.
If you upload the same customer again for the same date, the older file is replaced. If a file name has no date, set the date-override field on the upload page.

## Pages

| Page | Shows |
|---|---|
| Overview | Total stock KPIs, reconciliation health, stock by customer, customer KPI table, monthly dispatch, processing status |
| Customers / detail | Per-customer KPIs, reconciliation table (WIP, FG ledger, FG vs processing, dispatch), aging, material flow, coil ledger, FG pending, WIP lines, exceptions |
| Customer analysis (**Detailed analysis** button on a customer page) | Long-horizon business view of one customer: headline KPIs, last 90 days vs the 90 before, auto-generated insights, monthly inward / processing / dispatch, inward lots with open balance, lots per month, work orders and invoices per month, lot-size profile, pending work by age (RM / WIP / FG) with oldest-item lists, grade / thickness / width mix, operations, output form and packing, turnaround (receipt → plan, process → dispatch), yield trend, dispatch weekday pattern, share of Navnidhi inward and an exceptions summary. Range switch: 12 months / 24 months / all history. API: `GET /api/snapshots/{date}/customers/{code}/analysis` |
| Market Job Work | Dashboard for the occasional / walk-in parties in the NAVNIDHI MARKET ledger: party mix (holding stock / recent / dormant, one-time / occasional / regular), new parties, aged stock, monthly activity, top parties, party directory |
| Market party | One party: KPIs, monthly business, inward lots, coils, FG rows, processing lines, exceptions |
| Coil Search (press / anywhere) | Universal coil lookup: type `l478`, `ng 456`, `n4654`, `478`, a mill batch or a challan number |
| Coil detail | Full history of one coil: ledger, where the weight went, reconciliation checks, receipt → plan → FG → dispatch timeline, FG rows, processing lines, exceptions, related coils |
| Reconciliation | Every exception (critical, warning, info) with filters, plus the rule definitions |
| Processing | WIP on the floor, undispatched lines, planned throughput, per-customer breakdown, latest plans |
| Data uploads | Drag-and-drop upload with detection preview, stored snapshots, download/delete |
| Export report | One Excel workbook with the KPIs, comparisons and every exception |
| **Navnidhi Assist** (floating bar, Ctrl K — in the Workbook Editor Ctrl K opens the file switcher instead) | Glowing AI bar at the bottom of every page. As you type it suggests coils, customers, parties and ready questions; press Enter to ask in plain words and get an answer that streams in word by word (click the answer or the stop button to show it at once) with coil cards, tables, bar charts, timelines and exceptions. Follow-ups such as “history of it” use the coil from the previous question |
| **Email** (Communication; admin only unless shared in Settings) | The company mailbox, working like Gmail: Inbox, Starred, Important, Sent, Drafts, All mail, Spam, Trash, labels and smart folders; Gmail search operators plus `wo:` `invoice:` `vehicle:` `coil:`; archive / delete / spam / labels with undo; drafts saved automatically; undo send; keyboard shortcuts; a built-in brain that pulls work orders, invoices, vehicles, coils and amounts out of every email; **Insights**; and **⚙ Settings** for page size, sync, deleting and who can do what |
| **Customer Mail** (Communication, admin only) | The same mail sorted by job-work customer (NG, UB, LLABDHI, …) with cards per customer and filters for Plans & work orders, Billing, Dispatch, Stock & RM and Other. Attached work orders open in Processing Entry; an attached BILLING DETAILS workbook can be used for Dispatch |
| **Users** (Administration, admin only) | Add, edit, reset password, make admin / user, disable, delete. See **Sign-in, roles and users** |
| **Customer setup** (Administration, admin only) | Add, edit, delete and restore job-work customers and the names used to recognise them in file names and in the processing file |
| **Workbook Editor** (Tools) | Open any stock workbook of your session and edit it like Excel: see **Workbook editor** below |
| **Customer Statement** (Tools) | FG / RM / WIP / scrap statement for a customer on the company letterhead, with section choice, filters, live preview and PDF / Excel download |
| **Work Sessions** (Tools) | Your day sessions: download a day's files, copy an earlier session into today, start a new session. Admins can see every user's sessions |
| **Team activity** (Administration, admin only) | Who is online / idle / signed out, live sign-in and sign-out notifications, active time and app-open time per user per day, first / last seen, work spans, an hour-by-hour strip, last 7 days, and the full day log of what each person did. See **Team activity** below |
| AI Assistant (admin) | Manage the intents behind the assistant: training phrases, keywords, action and parameters, response template, priority, on/off. Includes a test console showing entities and intent ranking, usage stats, and a list of unanswered questions you can attach to an intent |

See `docs/DATA_ANALYSIS.md` for how each file is parsed and the validation rules.

## Coil search: how numbers are normalised

`backend/app/coils.py → parse_coil()` finds the Navnidhi coil ID anywhere in the number and splits off the mill batch number:

| As written in file | Coil ID | Shown as |
|---|---|---|
| `L-478-XY260623901048-02-04` | L-478 | L-478-XY260623901048-02-04 |
| `XY260323900334-02-L-490` | L-490 | L-490-XY260323900334-02 |
| `WT84297902-N-4654` | N-4654 | N-4654-WT84297902 |
| `35-615009-M-029` | M-029 | M-029-35-615009 |
| `M-066-E` / `NG-14A` | M-66-E / NG-14-A | – |

Queries (`backend/app/search.py`) ignore case, spaces, dashes and leading zeros. You can type a customer name in place of the coil series (`llabdhi 478` finds L-478). A bare number searches every series. Anything else is matched against the batch, mother-coil and challan text.
Processing lines and FG rows that don't link to any customer coil are searchable too ("Processing only" / "FG sheet only").

API: `GET /api/snapshots/{date}/coils/search?q=&limit=&customer=&status=open|closed|flagged` and `GET /api/snapshots/{date}/coil?key=`.

## Market job work: how parties are assigned

`backend/app/market.py` uses the RM sheet's **J/W Customer** column as the master party name.
FG-register rows and processing lines are assigned through the coil link first. Only rows whose coil can't be linked fall back to name matching on FG "Cus" / processing "CUS NAME". That matching handles spelling variants (`KINGSTONE ALLOYS` → KINGSTON ALLOYS, `Choraria` → CHORARIA) and coil-series codes (`NP` → NAVPAD).
Visit frequency = number of distinct receipt dates (1 = one-time, 2–3 = occasional, 4+ = regular). A party is *dormant* when it holds no stock and has had no receipt, plan or dispatch in the last 90 days.

API: `GET /api/snapshots/{date}/market` and `GET /api/snapshots/{date}/market/party?name=`.

## Navnidhi Assist: the intent engine

There is no external AI service and no API key; everything runs inside the FastAPI backend (`app/assistant.py`):

1. **Entities.** The engine extracts the entities in a question. A coil (`l478`, `ng 1417`, a batch number, or “coil 478”, which asks you to choose when several coils match) goes through the same normaliser as coil search. It also finds customers and aliases, market parties (fuzzy), periods (*today, last month, last 30 days, in October, 1–15 Oct, this year*), thresholds (*older than 90 days*, *top 5*), metrics (*rm/wip/fg/dispatch/scrap*) and severity.
2. **Masking.** Each entity becomes a placeholder, so `dispatch of coil L-478` and `dispatch of NG-1417` look the same to the matcher: `dispatch of coil {coil}`.
3. **Matching.** The masked question is compared to every intent’s training phrases using synonym-aware weighted cosine similarity, plus keyword boosts, slot fit (a phrase that needs a coil scores higher when a coil was found) and priority. The best intent above the 34 % threshold wins. Below the threshold the assistant falls back to coil search or asks for help.
4. **Action.** The intent’s **action** (one of 22 built-in data functions such as coil dispatch, metric by customer, dispatch in a period, aged stock, market parties or reconciliation health) builds the answer from the current snapshot. An optional admin **response template** can rephrase it using variables like `{summary_line}`.

Intents are stored in `backend/data/intents.json`; **Reset to defaults** restores the built-in set from `app/intents_default.py`. Questions are logged to `backend/data/assistant_log.jsonl`, which feeds the stats and the unanswered list.

Regression check (51 phrasings): `cd backend && python3 -m tests.test_assistant`

| Endpoint | Purpose |
|---|---|
| `POST /api/snapshots/{date}/assistant/ask` `{q, context}` | Answer a question (returns `answer`, `blocks`, `suggestions`, `intent`, `confidence`, `context`) |
| `GET /api/snapshots/{date}/assistant/suggest?q=` | Live suggestions for the bar |
| `GET /api/admin/intents` | Intents, action catalogue, stats, threshold |
| `POST /api/admin/intents` · `PUT/DELETE /api/admin/intents/{id}` | Create / update / delete an intent |
| `POST /api/admin/intents/reset` | Restore the built-in intents |
| `POST /api/admin/intents/test` `{q, date}` | Full trace for the test console |
| `DELETE /api/admin/assistant/log` | Clear question log and stats |

## Raw Material (RM) entry module

**Pages:** `RM Entry` (`/rm/new`), `RM Register` (`/rm`), `Templates & Control` (`/rm/admin`).

### Storage: PostgreSQL
Set the connection with `NAVNIDHI_DB_URL` (default `postgresql://postgres@127.0.0.1:5432/navnidhi`). The schema is in `backend/app/rm/schema.sql` and is applied automatically on start.

| Table | Purpose |
|---|---|
| `rm_coils` | One row per coil: the Excel opening balance plus app entries. Holds status (`active` / `reversed` / `reconciled`) and a version number for optimistic locking. Partial unique indexes stop duplicate coil numbers. |
| `stock_ledger` | Append-only movements: `OPENING`, `RECEIPT`, `ADJUST`, `REVERSAL`, `EXCEL_SYNC`. The ledger always sums to the register. |
| `audit_log` | Append-only record of who did what, with the before/after diff and the reason. |
| `customer_templates` | The RM sheet structure detected per customer. Versioned, JSONB. |
| `coil_sequences`, `parties` | The coil-number series per prefix, plus the MARKET J/W parties. |
| `users`, `idempotency` | Accounts (admin / user, hashed passwords, soft delete); replay protection for double-clicks and retries. |

Each create, edit or reversal runs in **one transaction**: the coil row, its ledger movement, the sequence bump and the audit row are written together. A row-level lock (`FOR UPDATE`) stops two operators taking the same number.

### Nothing is hardcoded: templates come from the workbooks
On every upload (and at startup if the snapshot changed), `app/rm/template.py` re-reads each customer's RM sheet:

- **Sheet:** found by its headers, not its name.
- **Columns:** mapped to canonical fields by header synonyms. Unknown columns become custom `x_*` fields automatically.
- **Formulas:** read from the cells (aging, scrap, balance scrap, MARKET's theoretical weight) and evaluated in the backend with a safe evaluator.
- **Per-field statistics:** grade/finish/location options, thickness/width/net ranges, challan format, required-ness (taken from how often each column is filled in recent rows).
- **Coil-number scheme:** taken from the coil column. That gives the prefix, zero padding, batch-append practice, sub-letters (e.g. `NG-1219A`) and MARKET's party-wise prefixes. The shared supplier `N-####` series is never mistaken for a customer prefix.
- **Business rules:** receipt rule *Available RM = Net Wt* on untouched coils, and the ledger identity *Net = Dispatched + RM + WIP + FG + Scrap*. Both are measured, and their confidence is shown on Templates & Control.

### Entry flow
1. Pick a customer (Alt+1…9).
2. Type the mill batch. The next coil number is composed live, e.g. `NG-1515-H1A0822799`. You can switch to manual entry for out-of-series coils.
3. Fill the specification fields. Chips offer the most common values, and Enter moves to the next field.
4. The live summary shows the derived values, the effect on customer RM, total stock and open coils, plus errors and warnings.
5. Save with Ctrl+Enter, or Save & next with Ctrl+Shift+Enter (keeps the spec fields). Alt+R repeats the last entry; Alt+N clears the form.

Unusual values raise warnings that you must confirm before saving (e.g. weight outside the customer's p1–p99 range, a grade never used for that customer). Hard errors block the save: duplicate coil, missing required field, future date. As soon as an entry is saved it shows up in the dashboard KPIs, the customer pages and coil search.

### Excel write-back — live customer workbooks

Uploaded files in `backend/data/uploads/` are kept **unchanged** (original snapshots). Each customer has its own
**live workbook**: an exact copy of its latest uploaded file, which the app keeps updated:

```
backend/data/rm_workbooks/
├── manifest.json                     # source file, created_at, last write, number of writes
├── NG/NG STOCK 14.11.2026.xlsx
├── LLABDHI/LLABDHI MANUFACTURING 14.11.2026.xlsx
└── …                                 # one folder per customer; previous/ keeps replaced copies
```

| Action  | What happens in the live workbook's RM sheet |
|---------|----------------------------------------------|
| Save    | New row after the last data row, formatted like the row above. TODAY / Aging / Scrap / Bal-scrap use the sheet's own formulas for the new row. Text goes into the shared-strings table, as Excel writes it. Dates are stored as real dates. |
| Edit    | The same row is updated in place (it is found by coil number). |
| Reverse | The row is deleted, and rows below move up with their formulas re-pointed. |

* **Same transaction:** the workbook is written in the same transaction as the PostgreSQL insert. If either fails, both are rolled back.
* **New uploads:** when a newer workbook is uploaded, the live copy is re-created from it, and app entries not yet in it are re-applied automatically.
* **Download:** *Download live sheet* on RM Entry, *Live copy* on Data Uploads, or the link in the register / History (`GET /api/rm/customers/{code}/workbook`).
* **Recalculation:** Excel recalculates when the file is opened (`fullCalcOnLoad`). Cached values are also written, so viewers that don't recalculate still show numbers.

### History (activity log)

The History page (`/history`) lists every user action with the user, time (IST), device and IP:

* **RM entries:** saved, edited (with a before/after table) and reversed, including the Excel row each change touched.
* **Excel workbooks:** downloads of the live copies.
* **Data uploads:** uploads, rejected uploads, deletions, downloads and reports.
* **AI assistant:** questions asked.
* **Settings & admin:** intent changes and re-syncs.
* **Access & users:** sign-ins (and failed attempts), password changes, user changes and `.env` admin updates.
* **System:** syncs and template detection.
* **Page views:** optional, off by default.

How it works:

* **Storage:** events are stored in the PostgreSQL table `activity_log`. RM events are written in the same transaction as the change itself.
* **Coverage:** a middleware records any other state-changing request, including failures.
* **Page features:** filters by date range, category, user and search, live updates every 8 seconds, CSV export, and an expandable detail view.

### Access & roles
Every RM action is recorded against the signed-in user in the ledger and audit trail. Editing and reversing entries is admin-only (see **Sign-in, roles and users**). Coils loaded from Excel are read-only in the app: correct them in the workbook and re-upload.

## Processing Entry (work order → processing file + RM sheet)

Page: **Production → Processing Entry** (`/work-orders`). Upload one or more `JOB WORK ORDER NSL-xxxx.xlsx` files, review the preview and press **Post**. Nothing is written before Post.

**What one work order does.** These rules come from comparing the real work orders NSL-1247/1251/1252/1254/1277 with the processing file and the NG RM sheet:

| Where | Change |
|---|---|
| Processing file (`Sheet1`) | One row per finish size. SCRAP/TRIM lines are skipped and BAL lines are kept. Columns: A WO date · B customer ref · C WO no. · D full coil no. · E coil wt · F grade · G thick · H width · I length/COIL · J nos · K planned · **L WIP = K** · M blank · N customer · O NSL + location · P processing condition · Q PVC remarks (optional, entered in the preview) |
| Customer RM sheet, coil row | **Available RM → 0** for a full coil. A partial plan leaves the unplanned weight in RM. Re-plans take the weight from FG. **WIP += planned outputs**: an existing WIP becomes `=old+new` and a WIP formula gets `+new` appended. **Remarks += `PLAN dd.mm.yyyy`** (joined with " / "). The scrap and balance formulas are kept and only their cached values are refreshed. |
| PostgreSQL | `work_orders`, `work_order_coils` (before/after per coil), `processing_lines`, and one `PLAN` stock-ledger movement per coil, plus audit and History entries |

**How NOS (column J) is worked out.** Checked line by line against the register for NSL-1298, 1314 and 1317:

- **NOS = strips in the plan × equal parts.** The strips come from the cutting plan: `1280 > 155 (8) + BALANCE` gives 155 = 8 and the balance = 1.
- **Equal parts** come from the line's own condition (`… - 2 EQUAL PARTS`, `- 3 EQUAL PART`). If the line doesn't say, they come from the coil instruction written above the coil (`PROCESS IN SIX EQUAL PARTS`). The coil instruction applies to **every** output of that coil, including BAL. Numbers can be digits or words (TWO, THREE, SIX …).
  - Examples: `620 > 136 (4)` in TWO parts gives 136 = 8 and BAL-66 = 2. `620 > 435 + 136` in SIX parts gives 435 = 6, 136 = 6 and BAL-39 = 6.
- **Re-plans** (`REPLAN - 149 WIDTH - 2 PARTS`) give child strips × parent strips × parts.
- **Finished size** is read from the "Finish (Finish Size in mm.)" column, not from the surface "Finish" column (2B, N4).
- **PROCESSING CONDITION** is read from the "Details" column. If that column has no header, it is the column right of the finished size that holds text like `WSLT + METAL PACKING`.

**Blocking checks:**
- the WO is already posted;
- the WO number is already in the processing file;
- a coil is not found in the register, has no RM/FG, or appears twice;
- a coil has no finish sizes;
- the WO is dated in the future.

**Warnings** (Post needs a tick to confirm you checked them):
- thickness, grade or coil-wt differs from the register;
- the plan exceeds RM+FG;
- the same PLAN date is already in the remarks;
- the WO is more than 60 days old.

**Reverse** (needs a reason) removes the processing rows and restores each coil's RM/WIP/FG/remarks and formulas exactly. It writes a `PLAN_REVERSAL` ledger movement. It is refused if the coil has changed since then (a later plan, dispatch or edit).

**Files**
- Live processing copy: `backend/data/rm_workbooks/_PROCESSING/`. Download it from the page or from `GET /api/processing/workbook`; the upload in `data/uploads` stays pristine.
- Posted WO originals: `backend/data/work_orders/`.
- When a newer processing or customer file is uploaded, the live copies are re-seeded. Posted work orders the new file doesn't contain yet are re-applied automatically.
- The dashboards (KPIs, coil detail, reconciliation) show posted work orders immediately.

**API** (`/api/processing`)
- `POST work-orders/preview` (multipart `files`)
- `POST work-orders` `{token, overrides}`
- `GET work-orders`
- `GET work-orders/{id}`
- `GET work-orders/{id}/file`
- `POST work-orders/{id}/reverse` `{reason}`
- `GET workbook`
- `GET status`


## FG Entry (WIP → finished goods)

Page: **Production → FG Entry** (`/fg`). The *Waiting for FG* list shows every coil with processing lines whose WIP is still open (read live from the processing file). **Enter FG** opens the coil with one row per open processing line.

How the real sheets do it, and what the app writes:

| | Slitting | CTL |
|---|---|---|
| FG rows | one row per width, Length `COIL`, Nos 1; the edge strip as `40-BAL` | Length in mm, one row per packet (use the copy button to add packets) |
| FG sheet columns | PROCESS DATE, `=TODAY()` and the aging formula, COIL NO., Grade, Thick, Width, Length, Nos, QTY, Cus (+ PROCESS / PACKING / REMARKS when the sheet has them). Dispatch Date / Invoice stay empty = *pending*. | same |
| Customer RM sheet | WIP − planned weight of the closed lines, Available FG + FG weight; Scrap stays the sheet formula, so the process loss (planned − FG) goes to scrap | same |
| Processing file | WIP (column L) of each closed line → 0. *L = 0 and DISPATCHED QTY empty* means FG made, waiting for dispatch | same |

**Packet by packet.** All FG rows of one processing line are taken together off that line's *open* WIP. For example, on a 5.000 MT CTL plan, packet 1 of 2.500 leaves 2.500, and packet 2 of 2.480 leaves 0.020. The **Balance** column shows this after every row. Each line has a card showing Plan / Earlier FG / This entry / Scrap or Stays in WIP, with a switch:
- **More packets to come:** the processing WIP (column L) and the RM WIP drop only by the FG entered. The line stays in the *Waiting for FG* list with the rest, so the next entry starts from what is left.
- **Line finished:** WIP becomes 0 and the remainder goes to scrap.

A line is set to *finished* by default when the FG reaches its open WIP within 5 % (at least 0.020 MT). **Fill balance** puts the open balance into the first empty row of each line. The PROCESS column is filled from the processing file's condition column (P), and you can still edit it.

The preview shows WIP taken, FG made, the loss, what stays in WIP and RM before → after, plus warnings (FG weight more than planned, big loss, duplicate FG rows, date before plan). Every post goes in one PostgreSQL transaction with a stock-ledger line (`FG`) and an audit entry; **FG entries → Reverse** removes the FG rows and restores WIP, as long as none of the rows has been dispatched.

## Dispatch and billing tables

Page: **Production → Dispatch** (`/dispatch`).

**BILLING DETAILS.xlsx.** Upload it under *Billing tables*. Each sheet (NG, UB, LLABDHI, MARKET, NEXUS, BHULNI, TENNECO) holds one table per invoice. Column A of the header row is the invoice number (169 … 508, one series for all customers). Then come the `Batch no / COIL | Description | Thick | Width | Length | Nos | Packets | QTY | price | Challan | Date` lines, one per coil or packet, and a total row.

The app reads them as follows:
- A few early NG tables are in kg; these are converted to MT.
- Some UB tables have a grade typed under THICK; this is handled.
- `SCRAP` lines are billed scrap. They never touch the FG sheet.
- Heading spellings such as `QTY (MT)`, `Qty.`, `Coil No.` and `Challan Dt` are recognised.
- The invoice cell may be `572`, `INV 572` or `NS/JW/26-27/572`, or sit on its own line just above the heading.
- Tables placed side by side on one sheet are read as separate tables.

**Removing an upload.** **Remove** next to *Upload new version* deletes the uploaded billing details, after a confirm. Invoice PDFs can be removed the same way under *From invoices*: the bin icon on a row removes one invoice; **Remove upload** removes the whole batch; and the bin icon in *Earlier uploads* removes an old batch. Removing never changes posted dispatches, the FG sheets or the stock. Each removal is recorded in the activity history.

**Every table is listed.** The list opens on **All**, with a count bar (for example `6 billing tables · NG 5 · LLABDHI 1`). Open tables come first, then tables with no FG, then **Done** tables at the bottom.

A table is **Done** when it is already invoiced but still in the billing file:
- its invoice number is in the customer's FG sheet; or
- a dispatch with that number was posted in the app; or
- for a table with no invoice number, or none of whose lines match pending FG: every billed line is found in FG rows already dispatched (same coil and width, about the billed weight). The invoice it went on is shown ("as NS/JW/26-27/565").

**Entries** on a Done table opens a preview: the FG rows that carry the dispatch (row, coil, size, nos, qty, date, invoice), the billed lines, and billed vs FG with the difference.

Invoice *N* is written in the FG sheet as `NS/JW/26-27/N`. The financial year comes from the date, and the prefix and padding are copied from the sheet's own recent invoices.

Each table is matched to the customer's pending FG rows by coil number, width and length. It then gets one of these statuses:
- **Ready**: all lines are matched.
- **Partly matched**: only some lines are matched.
- **Waiting for FG**: the billed coils are still in WIP, so enter FG first.
- **Dispatched**: the invoice is already in an FG sheet.

**Prepare** loads a table into a new dispatch.

**Posting a dispatch** (manual or from a table) does the same as the sheets:
- **FG sheet:** Dispatch Date is filled in (a real date in NG, `dd.mm.yyyy` text elsewhere), along with Dispatch Invoice No.
- **Part dispatch:** the row keeps the dispatched quantity and the balance is appended as its own pending row.
- **RM sheet:** Dispatched Qty grows as a running sum (`=3.898+0.002+0.07`) and Available FG drops by the same amount.
- **Processing file:** DISPATCHED QTY (column M) of the line that produced the FG is filled in.
- **Excess:** the quantity may be more than the FG row (invoice weight above the FG weight). The FG row keeps its own QTY, while RM Dispatched gets the full quantity, so the extra comes out of the coil's scrap (shown as *+x from scrap*). The rules, per coil, include excess from earlier app invoices:
  - Coils under 10 MT net (e.g. 5 MT): a warning from 0.500 MT excess, never blocked.
  - Coils of 10 MT and more: up to 1.000 MT is accepted without a remark; more than 1.000 MT gives a warning (allowed, never blocked).
  - The thresholds are in `EXCESS_RULES` in `backend/app/rm/dispatch.py`.
- **Checks:**
  - The invoice number must not already belong to another customer.
  - The date cannot be in the future.
  - The suggested invoice number is the next free one across all FG sheets, billing tables and app dispatches.

Every dispatch is written to the stock ledger (`DISPATCH`) and the audit log, and appears in History. **Dispatch register → Reverse** clears the invoice, removes the balance rows and restores the RM and processing rows.

Dashboards (Overview, customer pages, Processing, Coil Search) read the live FG sheet and the register as soon as an FG entry or dispatch is posted.

## Email and Customer Mail

The app can show the company mailbox, so customer emails can be read and answered without opening another program.

### Connecting during setup (Windows)

`setup_windows.bat` asks for the company email at the end of the first setup:

1. Type the mailbox address (press Enter to skip and connect later).
2. Type the 16-letter Google **App Password**. Typing is hidden and spaces are allowed. Make one at
   myaccount.google.com/apppasswords; 2-Step Verification must be on.
3. The script signs in to IMAP and SMTP (nothing is sent). It saves to `.env` **only if the sign-in works**. If it fails
   it explains the usual reasons and offers **R** try again (the address is kept), **S** save anyway, or Enter to skip.

Running setup again does not ask a second time once a mailbox is saved. To connect another mailbox or change the
password later, double-click **`change_email_windows.bat`**; the running app picks the change up without a restart.
The same script can be run by hand: `backend\.venv\Scripts\python.exe backend\scripts\set_mail.py`.

### Connecting from the app (easiest)

Open **Email** (admin; from the Lodha dashboard use **Email** in the sidebar). Under **Connect from here** enter the
address and, for Gmail, a 16-letter **App Password** (myaccount.google.com/apppasswords; 2-Step Verification must be on —
the normal Gmail password does not work), pick the provider and press **Test & connect**. The app signs in to IMAP and
SMTP first and writes the settings to `.env` **only if sign-in works**; the first sync starts by itself.
Later: **⚙ → Change mailbox / password** or **Disconnect** (removes the password from `.env`; downloaded mail stays).
API: `POST /api/mail/connect {address, password, provider}`, `POST /api/mail/disconnect`.

### Setting it up by hand (`.env`)

1. Open `navnidhi-dashboard\.env` in Notepad. `setup_windows.bat` creates it from `.env.example`, which explains every setting and lists the server names for Gmail / Google Workspace, Zoho, Hostinger, GoDaddy and cPanel hosting.
2. Fill in at least `MAIL_ADDRESS`, `MAIL_PASSWORD`, `MAIL_IMAP_HOST` and `MAIL_SMTP_HOST`, then save. For Gmail the password must be a 16-letter **App Password**.
3. Open **Email** in the sidebar and press **Check again**, then **Test connection**. You do not need to restart: the app reads `.env` again whenever the file changes.

`.env` holds the mail password, so it stays on this PC. Do not share it or copy it to Drive. Settings you set as Windows environment variables override the file.

| Setting | Meaning |
|---|---|
| `MAIL_FOLDERS` | Folders to download, comma separated (default `INBOX`). |
| `MAIL_SENT_FOLDER` | Server folder for a copy of mail sent from the app. Leave it empty for Gmail, which saves sent mail itself. **Test connection** lists the folder names on your server. |
| `MAIL_SYNC_DAYS` / `MAIL_SYNC_LIMIT` | How far back the first download goes (default 90 days, at most 1000 mails per folder). After that, only new mail is downloaded. |
| `MAIL_SYNC_MINUTES` | Check for new mail automatically every N minutes (default 5; 0 means only when you press **Sync**). |
| `MAIL_CUSTOMER_DOMAINS` | `NG:ngdomain.com; UB:ubstainless.com`. Every mail from these domains goes to that customer. |
| `MAIL_CUSTOMER_ADDRESSES` | The same for single addresses, e.g. a customer who writes from Gmail. |
| `MAIL_CUSTOMER_KEYWORDS` | Extra words that identify a customer, e.g. `NG:NGI,NG INDUSTRIES`. |
| `MAIL_SIGNATURE` | Added under replies; use `\n` for a new line. |

### How mail is stored

- The app signs in over IMAP (SSL / STARTTLS) and copies the message text and headers into PostgreSQL (`mail_messages` and `mail_attachments` tables).
- For Gmail the app downloads **All Mail + Spam + Trash**, exactly like Gmail: *Archive* removes the Inbox label,
  *Delete* moves the mail to Trash, *Delete forever* removes it from the server. Labels, stars and *Important* come from
  Gmail and changes go back to Gmail. Other providers use their normal folders (Inbox, Sent, Junk, Trash, Archive).
- Attachments are **not** copied. They are fetched from the mail server when you download or open one, which keeps the database small.
- Read / unread and star changes are sent back to the server. Changes made in Gmail or Outlook are picked up on the next sync, and mail deleted on the server disappears from the app.
- Replies go out over SMTP with correct `In-Reply-To` / `References` headers, so they thread properly in the customer's mail program.
- Every sync, send, re-filing and attachment download is recorded in **History** (category *Email*).

### How Customer Mail sorts emails

Each email gets a **customer** and a **type**. **Why?** in the reader shows the reasons.

**Customer.** Evidence from these sources is added up. The customer with the clearly highest score wins; otherwise the email goes to *Not matched*.

| Evidence | Weight |
|---|---|
| Sender address / domain mapped in `.env` | strongest |
| An attached work order (`.xlsx`) whose header names the customer, read with the same parser as Processing Entry | very strong |
| An attached stock statement named like `NG STOCK 21.11.2026.xlsx` | strong |
| Coil numbers in the subject, body or file names that exist in the RM register | strong |
| Customer name or alias (NG, NGI, UB, UB STAINLESS, LLABDHI, …) in the sender name, subject, attachment names or body | medium to weak |
| A reply in a conversation that is already filed under a customer | medium |

Short codes such as NG and UB only count when written in capitals as a separate word. MARKET is never guessed from text; it is only set through `.env` mappings or by hand.

**Type.**

| Type | Typical evidence |
|---|---|
| Plans & work orders | an attached work order, or "job work order", "WO", "plan", "programme", "slitting", "cutting plan", "NSL-1247" |
| Billing | an attached BILLING DETAILS workbook or invoice, or "invoice", "bill", "NS/JW/26-27/…", "payment", "debit/credit note", "ledger" |
| Dispatch | "dispatch", "vehicle", "truck", "loading", "delivery challan", "LR", "packing list" |
| Stock & RM | an attached stock statement, or "stock statement", "material received", "inward", "GRN", "reconciliation" |

**Fixing a wrong match.** Use **Change** on any email to file it by hand; automatic sorting never overrides a hand-filed email. After editing the `MAIL_CUSTOMER_*` settings, use **⚙ → Re-sort by customer** to apply them to mail that was already downloaded.

### Lodha stock or Job work stock (work orders and billing)

Both kinds of work order arrive as "Job Work Order NSL-…", so every work-order and billing email is also sorted into
**Lodha stock** (the company's own coils) or **Job work stock** (customers' coils). They appear in the **Stock** section of
the sidebar. **Work orders & plans** and **Billing** have *All · Lodha stock · Job work stock* tabs, and each email shows a
**Lodha** or **Job work** chip.

| Email | Rule |
|---|---|
| Billing, subject contains **Job Work** ("Job Work Billing details for NG") | Job work |
| Billing, subject **Billing Details** without "Job Work" ("Billing Details for Genie") | Lodha |
| Work order: the attached workbook is opened and read | see below |

**Work orders.** The app reads every coil / batch number in the attached work order (and the mail text):

- **Job work** if the work order names a job-work customer (`CUSTOMER: NG`), has batch numbers of a job-work customer
  (`NG-1444-…`, `UB-234-…`, `…-L-486` LLABDHI, `BH-…`, `NEXUS-…`), has coils that are in the job-work RM register, or the
  email is filed under a job-work customer.
- **Lodha** if it has company coil numbers ending in **N-####** (`22-382016-N-7570`, `XY…-03-N-7664`, `N-5163`).
  *Process Centre: LODHA* counts a little. Job-work orders also show "LODHA" as the location, so the word alone never
  decides.
- If both appear, **job work wins**: some customer coils also carry an N- number (for example NG `VN…-N-1664`).
- Replies follow their conversation. Mails with no evidence are not given a stock.

**Why?** in the reader lists the coils or subject words that decided it. **Change** files an email and its conversation
under the other stock by hand; automatic sorting then leaves it alone. For a Lodha mail the brain's next step is
**Open in Lodha stock**, which switches to the Lodha dashboard at that coil (`/lodha/coils/N-7570`) instead of the
job-work Processing Entry. **Email** in the Lodha dashboard sidebar opens straight at the Lodha stock folder.
**Insights** has the same *All / Lodha / Job work* filter. Search with `stock:lodha` or `stock:jobwork`.

The rules live in `backend/app/mail/stock.py`. When they change, `VERSION` there is raised and stored mail is sorted again
on the next sync (work-order files already downloaded are read again from the mail server once).

### Work orders from email: Show and Add to processing

Hover over any email that carries a work order (or a conversation with one in it) and two buttons appear on the row.
The same two buttons are on the work-order attachment inside the email.

- **Show** opens the work order like Excel (the COIL sheet, with row numbers and column letters) without opening the email.
  From there you can **Download**, **Open email** or **Add to processing**.
- **Add to processing** downloads the file from the mail server and does **exactly what a manual upload in Processing Entry
  does**: the same checks (coil in the customer's RM register, available stock, already posted, already in the processing
  file, dates…). If everything passes, it posts straight away: the file is saved with the session's work orders, one row
  per finish size is appended to the processing file, and the customer RM sheet gets RM / WIP / `PLAN dd.mm.yyyy`. A
  message shows the rows written, with **View** to open the posted work order.
  - **Warnings** (old date, weight differs, …) open a dialog. Nothing is posted until you tick *I have checked N warnings*.
  - **Errors** (coil not in the register, already posted, …) mean nothing is posted. The dialog lists them, with
    *Open in Processing Entry* to fix or edit.
  - Once posted, the row shows **✓ In processing**, and the button opens the posted work order. This also covers work
    orders that were uploaded by hand.
  - **Lodha stock work orders** show *Add to processing* greyed out. Lodha processing comes from the Lodha stock files,
    not the job-work processing file.
- Needs the `rm.create` right (the same as Processing Entry). It is logged in activity as "Added work order … from an
  email". API: `GET /api/mail/attachments/{id}/sheet`, `POST /api/mail/attachments/{id}/add-to-processing`
  `{confirm}` → `{status: posted | check | blocked}`.

### Work order queue (Processing Entry → From email)

Every job-work work order that arrived by email in the last 120 days is listed here. Only the latest copy of each WO
number is shown: a revised WO replaces the earlier one. Open it from **Processing Entry → From email**, or **WOs to
process** in the Email sidebar (it shows how many are waiting).

- Each work order is checked automatically with Processing Entry's own checks. Nothing is posted by checking.
  - **Ready**: no problems.
  - **Needs check**: warnings.
  - **Blocked**: errors, such as a coil not in the RM register, already posted, or a future date. Click the badge to see
    why. *Open in Processing Entry to fix* opens it there.
- Tick several (or **Select all ready**) and press **Add N to processing**. They are posted one after another, so each
  one sees the stock left by the one before. A WO that would now take stock already used is stopped.
  - If any selected WO has warnings, a dialog lists them. Tick *I have checked N warnings* to add all, or choose
    **Add only the ready ones**.
  - A result card lists what was written (processing file rows) and what was stopped, with the reason.
- Filters: **To process · Added · Dismissed**. **Dismiss** (eye icon) hides a WO that will not be processed, for
  example one cancelled or entered another way. It can be restored.
- Lodha stock work orders are not listed; the page says how many were skipped.
- API: `GET /api/mail/wo-queue?show=open|done|dismissed|all&days=120`, `POST /api/mail/wo-queue/check {att_ids}`,
  `POST /api/mail/wo-queue/add {att_ids, confirm_warnings}`, `POST /api/mail/wo-queue/{att_id}/dismiss {on}`.

### Dispatch weight tolerance (billed weight vs FG weight)

FG weights are entered from the production reports, so they are estimates; the billed weight is the weighed one.
When a billing table / billing email is loaded, **every whole FG row now takes the billed weight** (e.g. NG-1173: FG 2.345 →
final 2.549). The difference is a **scrap adjustment = final dispatch qty − FG qty**, flagged per row:

| | Green (OK) | Yellow (warning) | Red (danger) |
|---|---|---|---|
| Billed **more** than FG: the extra comes out of the coil's scrap | up to +0.400 MT | +0.400 to +0.500 | above +0.500 |
| Billed **less** than FG: the difference goes back to scrap | down to −0.250 MT | −0.250 to −0.300 | below −0.300 |

* **Pending FG table:** each ticked row shows its scrap flag under the dispatch qty. When the qty is below FG, choose
  **part dispatch** (the balance stays as its own pending row; this is the default for manual entry) or **whole row** (the FG
  weight was too high and the rest goes to scrap; this is the default for billing rows).
* **Post dispatch… opens a confirmation prompt:**
  * per row: FG qty · Billing qty · **Final dispatch qty (editable)** · **Scrap flag** · how the row goes (whole row / part);
  * totals and the net scrap adjustment;
  * each coil's scrap before → after.

  Yellow rows need the tick "I checked the yellow warnings". Red rows need a separate "I checked the red rows" tick; the server
  also refuses red rows without it. **Confirm & post** makes the changes.
* **What gets written:** the FG sheet row's QTY becomes the final weight, together with the dispatch date and invoice. RM
  dispatched grows by the final weight, and RM FG drops by the row's old FG weight, so the scrap formula moves by the
  difference. The processing file's DISPATCHED QTY gets the final weight. **Reversing** the dispatch puts the old FG weight back.
* **Rules:** admins can change the four limits under Dispatch → Invoice card → **Rules**. They are stored for all sessions;
  API `GET/PUT /api/dispatch/rules`. The older per-coil excess check (coils of 10 MT and more) still runs, and shows as
  information when a row flag already covers it.

### Billing → FG matching by pieces (pcs spread)

Billed lines are matched to pending FG rows **per coil + width, by pieces** (not by weight). Every group shows how it went
under **Billing → FG by coil** on the New dispatch page:

| Mode | When | What is ticked |
|---|---|---|
| **Pcs match** | billed pcs = FG pcs | the FG rows, each at its billed weight |
| **Billed pcs + leftover** | fewer pcs billed than FG, and FG weight − billed weight ≤ **pcs spread** (0.200 MT) | every billed line at exactly its billed pcs and qty; the leftover pcs keep the remaining FG weight (FG − billed) |
| **Part of the FG** | fewer pcs billed and the weight gap is larger | the billed pcs; the rest stay pending at their FG weight |
| **More pcs billed** | billed pcs > FG pcs | all FG rows, the billed weight spread over their pcs |
| **By weight** | pcs missing in the billing or FG | rows filled by weight, as before |

Example (NG-1328 55.7, invoice 571): billed 1 + 5 + 5 = 11 pcs, 2.307 MT; FG has 6 + 6 = 12 pcs, 2.336 MT. Every coil,
pcs and qty goes **exactly as billed**: 1 pc 0.213 + 5 pcs 1.051 on row 5279 (whole row, 1.264 vs FG 1.274) and 5 pcs 1.043
on row 5280 (part). The **leftover 1 pc keeps the remaining 2.336 − 2.307 = 0.029 MT** as its own pending row, so the FG
balance and the scrap stay exact (row 5279 −0.010, row 5280 +0.010, net 0). Invoice 571 totals exactly the billed 5.510 MT.
Tick **Dispatch the leftover … too** (or press "send all?" under the row) to put the leftover on the same invoice; then the
whole FG weight 2.336 goes. "Dispatch all leftovers" does it for every group at once. If the billed weight is already as
heavy as the whole FG, the leftover pcs get the billed weight per pc instead. If the gap is larger than the pcs spread
limit, the leftover pcs stay pending at their FG weight per pc. Part rows that keep a balance show the scrap flag as
dispatched + balance − FG. Coil numbers like `NG 1615A` or `NG 1383 / NG 1385` and lengths written as "4 COIL" are
recognised. Admins change the **pcs spread** limit under Dispatch → Rules.

### Dark theme

The **sun / moon button** in the header switches between the light and the dark theme. The choice is saved per browser, and the app opens in it next time without a white flash.

The dark colours are generated, not hand-written: `frontend/scripts/gen_dark_theme.py` scans `src/` for the colour classes in use and writes `src/theme-dark.css`. After adding new colour classes, re-run `python3 scripts/gen_dark_theme.py` (from `frontend/`) and rebuild.

### Glass look

Cards, panels, menus, the top bar, the tab strip and the sidebar are frosted glass over a soft coloured backdrop, in both the light and the dark theme. Nothing moves — it is colour and blur only, so sizes and the responsive layout are unchanged.
- Menus and dialogs are less see-through so text stays easy to read.
- The blur on the top bar / tab strip sits on a `::before` layer, so right-click menus inside them still open at the mouse pointer.
- Older browsers without blur, or Windows / macOS set to "reduce transparency", get solid surfaces automatically.
- Code: the "glassmorphism" block at the end of `frontend/src/index.css` (tune `--gl-card`, `--gl-blur`, the backdrop gradients there).

Tab rows (the app tabs, page tabs like Dispatch → New dispatch / From email / …, the Workbook Editor sheet tabs) never show a scrollbar; when they don't fit they scroll by swipe, mouse wheel or touchpad.

### Works on every screen size

The app fits phones (320 px and up), tablets, laptops and big monitors without sideways scrolling.

- **Top bar fits itself.** It starts with everything shown and, when space runs out, steps down one level at a time: words next to icons are hidden first, then the clock, export and sound move into the **⋯ More** menu, the stock switch becomes an icon, then the session and snapshot pickers move into **More**, the coil search becomes a 🔍 button (press `/` to open it), and on the smallest phones the theme and upload buttons move into **More** too. Rotating a tablet or resizing the window re-fits it instantly.
- **Pages never push wider than the screen.** Grid cards shrink instead of stretching, long file names / paths wrap, and wide tables scroll inside their own box.
- Code: `frontend/src/components/TopBar.jsx` (levels) and the "Responsive top bar" block at the end of `frontend/src/index.css`.

### Tabs (multitasking)

The job-work app has tabs like Chrome, so you can work on several things at once. For example, keep the Workbook Editor in one tab
and do FG entry or Processing entry in another. Every tab keeps its page alive in the background: switching back finds it exactly
as you left it, with the same sheet, selected cell, search, scroll position and half-typed form, and nothing reloads.

| Key / action | What it does |
|---|---|
| **Alt+Q** | Switch tabs, like Windows Alt+Tab. A quick Alt+Q goes back to the previous tab. Hold **Alt** and press **Q** again to walk through the tabs (Shift+Q goes back), then release Alt to switch. Esc cancels. |
| **Alt+T** | New tab (a launcher with every page) |
| **Alt+W** | Close this tab · **Alt+Shift+T** reopens the last closed tab |
| Ctrl+click / middle-click a link or sidebar entry | Opens it in a new tab |
| Sidebar click | Opens the page in the current tab |
| Right-click a tab | New / duplicate / close / close other tabs · drag tabs to reorder · middle-click a tab to close it |
| Browser / mouse **Back** | Goes back inside the current tab |

Up to 8 tabs can be open at once, and they are remembered when the app is reopened. The app uses Alt because the browser keeps
Ctrl+T / Ctrl+W / Ctrl+Tab for itself.

### Workbook Editor: switching workbooks and sheets

- **Ctrl+F6** (Excel's "next workbook" key; Ctrl+Tab also works in full screen) opens the workbook switcher, with the workbooks
  on the left (Processing, NG, LLABDHI, UB …) and the highlighted workbook's sheets on the right.
  - Use ↑↓ to choose, → / ← to move between workbooks and sheets, and Enter to jump.
  - Press Ctrl+F6 again for the next workbook.
  - Or just type to search every sheet of every workbook, e.g. `ng rm` or `ub scrap`.
  - Clicking the workbook name in the toolbar opens the same switcher.
- **Every sheet keeps its own progress, as in Excel.** Search a coil on NG › RM, go to FG, come back, and RM is exactly as you left it:
  the selected cell, the scroll position, the Find box with its results, the filters and the undo history.
  This also holds after visiting another workbook. A workbook reopens on the sheet you last used in it.

### Voice view (the AI orb)

When you press the microphone in the AI bar or say "Hey Navnidhi", an animated orb floats in the bottom-right corner, like
ChatGPT's voice orb. The page stays fully visible and usable, and your words and the answer appear in the AI bar as usual.
- **Listening:** it breathes softly, and when you talk it swells and ripples with your real microphone level.
- **Thinking:** the clouds inside swirl faster and it pulses gently.
- **Speaking:** it pulses with the assistant's voice.

**It never listens to itself.** The microphone pauses whenever the assistant speaks (the greeting, an answer, "didn't catch that"),
so its own voice from the speakers can't come back as a new question. When it starts listening again, an echo filter drops the
tail of what it just said: words of its own reply heard in the first moment, or 3+ words in a row repeated within 4 seconds.
Your question is still heard even if you reply quickly, and short questions such as "total stock" are never dropped.

**To interrupt an answer,** tap the orb ("tap to interrupt"), press the microphone button, or press **Esc** to stop.
Hovering the orb shows **⌄** (hide the orb; voice keeps going) and **✕** (stop).

### Greeting tone (Assistant → Voice & sounds → Greetings & replies)

The admin chooses one **Greeting tone** for everyone: **Friendly** ("Hi Ravi, good morning! How are you doing today?"),
**Warm** ("Good morning, Ravi! So nice to see you again."), **Professional** ("Good morning, Ravi. Welcome back."),
**Cheerful** ("Hey Ravi! Good morning! Lovely to have you here!"), **Formal**, with the full name ("Good evening, Ravi Patil. Welcome to
Navnidhi Steels.") or **Custom**, which uses your own text with placeholders. Preset tones change with the time of day (morning / afternoon /
evening / late night) and vary a little each time, like a person greeting you. The reply to "Hey Navnidhi" uses the same tone.
The page lists how each line sounds right now, with play buttons.

On sign-in and on app start, the short line ("Hi Ravi!", "Good morning, Ravi") types on the splash, about 1 s after it opens.
The spoken greeting starts at the same moment. Settings and voices load in parallel, so nothing waits. If the browser blocks
speech before the first click, the greeting is kept and spoken on the first click within 20 s.

### Invoices → billing details → dispatch (Dispatch → From invoices)

1. Upload **up to 10 invoice PDFs** at once (for example from the Drive **Invoice** folder; 15 MB each). The app reads
   each invoice's number, date, customer (from the receiver name or the coil series), vehicle, items (coils, size, pcs, qty) and total.
2. For each invoice it looks for the billing details in the **billing emails** (the mailbox is checked first, optional)
   and in the **uploaded billing tables**. It matches on invoice number, total qty and coils, and checks every invoice item
   against the billing lines (OK / check pcs or qty / not in billing).
3. A **progress bar** runs from 0 to 100 %, one step per invoice with the customer: "NG Found 33 %", "NG Not found 67 %",
   "LLABDHI Found 100 %".
4. Results are grouped **customer-wise**. **Excel (customer-wise)** downloads a Summary sheet plus one sheet per customer
   with the item check and the billing lines.
5. **Prepare dispatch** opens New dispatch pre-filled from the billing details, with the invoice number and date from the
   PDF, and the PDF and item check in a banner. If no billing details are found, **Use invoice lines** matches the invoice's
   own items to the FG instead. Scrap-only invoices are shown but have nothing to dispatch. Nothing is posted until you confirm.
6. Uploaded PDFs are kept in `backend/data/invoices/<batch>/`; earlier uploads can be reopened. API: `GET /api/invoices`,
   `POST /api/invoices/upload` (multipart `files`), `GET /api/invoices/{batch}`, `POST /api/invoices/{batch}/search/{idx}`,
   `GET /api/invoices/{batch}/dispatch/{idx}?source=`, `GET /api/invoices/{batch}/pdf/{idx}`, `GET /api/invoices/{batch}/excel`.
   It needs `pypdf` (in requirements.txt; run `setup_windows.bat` again after updating).

### Billing emails → dispatch entry (Dispatch → From email)

"Job Work Billing details for NG / UB …" mails carry the billing table **in the mail body** (Batch no / COIL · Description ·
Thick · Width · Length · Nos · Packets · QTY · price · Challan), with bill-to, vehicle, payment terms and charges above it.
The app reads that table and matches its lines to the customer's **pending FG rows**, the same way Dispatch → Billing tables
does for BILLING DETAILS.xlsx. **Nothing is posted automatically.**

* **Dispatch → From email** lists the job-work billing mails of the last 120 days: received, customer, vehicle, billed MT and
  the match status. The statuses are **Ready** (every line has a pending FG row), **Partly matched**, **Waiting for FG** (the
  missing lines are still in WIP, so enter their FG first), **No pending FG**, **No stock file** (no stock workbook for the
  customer in this session) and **Dispatched**. The views are To dispatch / Dispatched / Dismissed. You can dismiss a mail
  that is not a dispatch, and restore it later.
* **Open in dispatch** fills the New dispatch form:
  * the customer;
  * the matched FG rows, ticked, with their quantities (the "use billed" hint stays);
  * the **dispatch date = the date the email came** (IST);
  * the **note = "Vehicle MH46CL3592 · from email …"**;
  * the invoice number from the email if it has one (NS/JW/yy-yy/N); otherwise the **next free number, with a yellow hint to
    change it to the number on the invoice**.

  A banner shows the email (subject, vehicle, terms, challans, charges), the matched FG rows against the billed weight, and the
  lines that are still in WIP, not found, or without a weight. All of Dispatch's normal checks run. You check the form and press
  **Post dispatch**.
* **In the email** (Mail reader): a billing mail shows a panel with the customer, lines, MT, vehicle and match status, and a
  **Make dispatch entry** button (it opens `/dispatch?mail_bill=<id>`). Once posted, the button becomes **Invoice NS/JW/…**,
  which opens the register entry.
* **Mail sidebar → Stock → Bills to dispatch** shows how many job-work billing mails are still open.
* **Lodha bills** ("Billing Details for …" without "Job Work"; N- coils) are Lodha stock sales. They are **not** put into
  Dispatch. The email shows a read-only "Lodha bill" panel with each coil (MT, lines, grade) linking to `/lodha/coils/N-xxxx`.
* **How a mail is known to be done:** the posted dispatch stores `billing.mail_id`. The register shows its source as
  **Billing email**. Reversing that dispatch puts the mail back in the To dispatch list.
* API (`/api/mail`):
  * `GET bill-queue?days=120&show=open|done|dismissed|all`
  * `GET messages/{id}/billing-dispatch` (proposal, the same shape as Dispatch's billing block)
  * `POST bill-queue/{id}/dismiss {on}` (needs `rm.create`)
  * `counts` → `bill_queue`

### The Email page (works like Gmail)

- **Left:** Compose, then Inbox, Starred, Important, Sent, Drafts, All mail, Spam and Trash with unread counts. Below
  them are **Stock** (Lodha stock, Job work stock), the **Smart folders** (Work orders & plans, Billing, Dispatch, Stock & RM), **Customers** (NG, UB, …) and your
  **Labels**.
- **List:** sender, subject, a preview line, attachment chips and a **brain chip** (for example `WO NSL-1333 · 31.4 MT`).
  Hover a row for quick Archive / Delete / Read / Spam. Tick boxes (Shift-click selects a range) for the bulk bar:
  Archive, Delete, Spam, Read / Unread, Label, Move to Inbox. The arrow beside the main tick box selects All / None /
  Read / Unread / Starred / Unstarred.
- **Paging:** "1–50 of 312" with older / newer arrows. The page size comes from Settings.
- **Reader:** the whole conversation, Reply / Reply all / Forward, star, labels, Important, the brain panel and the
  attachments (download, or open a work order / billing workbook directly). Pictures from outside the email are **blocked until you press Show pictures**, because
  they can tell the sender you opened the mail.
- **Compose / reply:** a Gmail-style window with To / Cc / Bcc and attachments. It **saves a draft automatically**
  every few seconds (find drafts in **Drafts**). After **Send** an **Undo** button is shown for the undo-send period;
  the mail only leaves after that.
- **Every action can be undone** from the message at the bottom of the screen (Archive, Delete, Spam, Labels and so on).

### Search

Type in the search box (or press `/`). Plain words search the sender, subject, body and attachment names. These
operators work like Gmail; put `-` in front of any of them to exclude.

| Operator | Example |
|---|---|
| `from:` `to:` `cc:` | `from:ngindia.com`, `to:accounts@` |
| `subject:` `filename:` `has:` | `subject:"coil list"`, `filename:xlsx`, `has:attachment` |
| `is:` | `is:unread`, `is:read`, `is:starred`, `is:important`, `is:replied` |
| `in:` `label:` | `in:sent`, `in:trash`, `in:anywhere`, `label:Vendors` |
| `customer:` `type:` | `customer:NG`, `type:billing` (plan, billing, dispatch, stock) |
| `stock:` | `stock:lodha`, `stock:jobwork`, `stock:none` |
| `after:` `before:` `newer_than:` `older_than:` | `after:2026/12/01`, `newer_than:2d`, `older_than:1m` |
| `larger:` `smaller:` | `larger:5M` |
| **Business data** | `wo:NSL-1320`, `invoice:1450`, `vehicle:MH46AF7781`, `coil:77120`, `lr:5521`, `gstin:27AAB…` |

The business operators ignore spaces, dots, dashes and slashes, so `wo:nsl1320`, `wo:NSL-1320` and `wo:NSL 1320` all
find the same mail. Clicking a chip in the brain panel searches for it. Example: `quotation -from:sales3 newer_than:7d is:unread`.

### Keyboard shortcuts

These can be switched off in Settings. They do nothing while you are typing in a box or the compose window is open.

| Key | Does |
|---|---|
| `c` | Compose |
| `/` | Search |
| `j` / `k` | Next / previous email (opens it if an email is open) |
| `o` or Enter | Open the highlighted email |
| `u` | Back to the list |
| `x` | Tick the highlighted email |
| `e` | Archive (or move back to the Inbox) |
| `#` | Delete (forever when in Trash or Spam) |
| `!` | Report spam |
| `s` | Star / unstar |
| `Shift+I` / `Shift+U` | Mark read / unread |
| Esc | Clear the selection |

### Settings (admin): ⚙ on the Email page

Everything is saved to `.env` (the `MAIL_*` lines in `.env.example` list every setting and its choices) and takes
effect at once for everybody; nothing needs a restart.

| Tab | Settings |
|---|---|
| **Account** | Connected mailbox, Test connection, Change mailbox / password, Disconnect, Re-sort by customer |
| **Inbox & sync** | Check for new mail every N minutes, how far back the first download goes, at most N emails per folder, also download Spam and Trash |
| **Display** | Emails per page (10–100), conversation view, preview line, comfortable / compact, reading pane right or full width, mark as read (immediately / after 3 s / manually), outside pictures (ask / always), keyboard shortcuts |
| **Delete, archive & send** | Delete button = Trash or forever, ask before deleting, after archiving show next / previous / list, undo send 0–30 s, default reply or reply all, Send & archive button, largest attachment |
| **Name & signature** | Sender name and signature |
| **Who can do what** | Who can open Email (admin only or everyone signed in), and for each action (compose, reply, forward, archive, delete, delete forever / empty Trash, labels & star, download attachments): everyone, admin only, or off |
| **Brain (smart sorting)** | Sort new mail by customer and type, pull out data, AI summaries, smart folders |

The access rules are enforced by the server as well, not only by hiding buttons. Out of the box only admins can open
Email; normal users cannot delete. Change **Who can open Email** to *Everyone* to share the mailbox with the team.

### The brain: data pulled out of every email

Every downloaded email (subject, body and attachment names) is read by a built-in brain that needs no internet and no
AI key. It stores what it finds:

- **work orders** (NSL-1333), work-order files, **invoices** (NS/JW/26-27/…), **amounts** (₹), **vehicles**
  (MH46AF7781), **LR numbers**, **e-way bills**, **weights** (MT / kg), **coil numbers** (checked against the RM
  register), **sizes** (1.2 x 1250), **GSTIN**, **PO numbers**, phone numbers, due dates and attached documents;
- a one-line **headline** for the list (the chip) and a **Next step** with a button, for example
  *open Processing Entry* for a work order or *Use for Dispatch* for a BILLING DETAILS workbook.

With an AI key set (Administration → AI brain), **Summarise with AI** writes a short summary of the conversation.
Without a key the button says that no AI brain is set up; everything else still works.

When the extraction rules change, the code bumps `brain.VERSION` and older emails are read again automatically on the
next sync.

### Insights (Email → Insights)

A report over the last 7 days, 30 days, 90 days or 1 year, for all customers or one: emails (and how many are unread),
work orders, the **billing total (₹)**, dispatch mails and stock statements, plus a count per customer. The tables list
**work orders** (coils, sizes, file), **invoices** (amount, GSTIN), **dispatch** (vehicle, LR, e-way bill, weight) and
**stock** statements. Click a row to open the email; **Download** saves the table as a CSV for Excel.

### Working from an email

- **Work order attached:** **Processing Entry** opens the normal work-order preview with all checks. Nothing is posted until you press Post there.
- **BILLING DETAILS workbook attached:** **Use for Dispatch** replaces the billing tables used by Dispatch.

API (`/api/mail/…`): `status`, `counts`, `prefs` (GET / PUT), `test`, `connect`, `disconnect`, `sync`,
`messages` (box, q, page, label, customer, category, conversations), `messages/{id}`, `messages/{id}/summary`,
`messages/{id}/draft`, `messages/{id}/stock` (`{stock: lodha | jobwork | null}`), `messages/actions` (`{ids, action, label}`; actions archive, inbox, trash, untrash,
delete_forever, spam, not_spam, read, unread, star, unstar, important, not_important, label_add, label_remove),
`empty/{trash|spam}`, `drafts` (list / create / update / delete), `send`, `insights`, `attachments/{id}`,
`attachments/{id}/work-order`, `attachments/{id}/billing`, `customers`, `reclassify`.

### Testing the Email page

`docs/tests/e2e_mail.py` is a browser test (Playwright) of the whole Email page: inbox, reader, brain, blocked pictures,
star, search, bulk label / archive / undo, keyboard, drafts, reply with undo send, trash / restore, settings, paging and
insights (31 checks). Run it against a copy of the app whose `.env` points at a **test** mailbox (set
`NAVNIDHI_ENV_FILE` to another env file), never the real one:

    python3 docs/tests/e2e_mail.py http://127.0.0.1:8001

Screenshots are saved to `/tmp/shots`.

## Coil names (Reconciliation → "Fix coil names")

The customer **RM sheet is the key file**: whatever name the RM sheet holds for a coil is the correct
name. Every FG-sheet and processing-file row of that coil must be written exactly the same. The app
never compares which file has "more detail" — FG and processing never decide the name; any text
different from the RM name is replaced by the RM name.

* Rule **Coil name differs from RM sheet** (warning) — one issue per RM coil whose FG or
  processing rows are written differently.
* Rule **Coil name fits several RM coils** (warning) — the written name matches more than one
  RM coil (duplicate serials) and the evidence cannot decide. These rows are never renamed
  automatically.
* The only thing worked out is which RM coil a row belongs to. When the RM sheet has two coils with
  the same number (e.g. two `NG-1515` coils) the right RM row is chosen by evidence: receipt date
  before the process date, `PLAN dd.mm.yyyy` in the RM remarks, input weight = net weight,
  thickness / width / grade, and whether the coil was ever processed.
* **Fix coil names** (per customer) opens a preview: name written now → RM name, the FG and
  processing rows affected (filter by FG sheet / processing file) and a list of rows that need
  manual review.
  Coils can be unticked. Nothing is written until **Apply**.
* Apply writes only the coil-name cells (formulas, formats and every other cell are untouched),
  skips any cell changed after the preview, records every cell in the workbook edit history and
  the activity log, then refreshes all dashboards.

API: `GET /api/coil-names`, `GET /api/coil-names/{code}/preview`,
`POST /api/coil-names/{code}/apply {"keys": [...]}`.

## Voice assistant & sound effects

Works in **Google Chrome and Microsoft Edge** (they include speech recognition and voices — nothing to install).
The microphone needs `http://localhost` / `https://` — the browser asks for permission once.

* **Sign-in greeting** — after signing in the app plays a chime and says *"Welcome Admin"* (admin) or
  *"Welcome {full name}"* (user). It plays once per sign-in (not on every page reload). When the app signs in
  automatically (AUTO_LOGIN) the browser does not allow sound until you interact, so the greeting plays on your first
  click or key press.
* **Wake word** — click the **ear** button in the AI bar to switch on voice wake-up (per person, remembered in that
  browser). Say **"Hey Navnidhi"** / **"Hello Navnidhi"**: the bar lights up, the assistant answers
  *"Hello Ravi, how can I help you?"*, listens (live transcript + waveform), sends the question exactly as if it was
  typed, shows the answer and reads it aloud. A question in the same breath ("Hey Navnidhi, total stock") is
  answered straight away. Plain talk containing "Navnidhi" without a greeting word does not wake it.
* **Continuous listening** — while the ear is on, it keeps listening for the wake phrase after every conversation,
  all day, until you switch it off. The chip next to the AI bar shows the state: green **Say "Hey Navnidhi"** /
  **Listening** = ready, amber **Reconnecting microphone…** = Chrome briefly dropped the microphone and the app is
  reconnecting it by itself (network blips, the browser's own time limits, a lost "finished speaking" signal and
  "already started" errors are all recovered automatically). Hidden tabs pause the microphone and resume on return.
* **Follow-up questions** — after an answer it listens for a few seconds (**"Listening for a follow-up"**), so the
  next question needs no wake phrase; staying silent quietly returns to wake-word mode.
* **Interrupt** — say "Hey Navnidhi" while an answer is being read out to stop it and ask something new. The **X**
  button stops voice completely — the conversation, the spoken answer and the wake-phrase listening (the ear turns
  grey and a "Voice stopped" message appears). Click the **ear** once to listen for "Hey Navnidhi" again. Switching
  the ear on or off always shows a message ("Voice wake-up is on" / "… is off"), so one click never leaves you
  guessing. If Chrome hands back a "deaf" microphone right after switching on, the app replaces it within about 8 s.
* **Mic button** — ask one question by voice without the wake word.
* **Speaker button** (top bar) — mute sounds and voice on your own computer.
* **Sound effects** — synthesised chimes for sign-in/out, success, error, warning, notifications, question sent,
  answer, wake word, start/stop listening.
* **Admin → Voice & sounds** — assistant name, wake phrases, extra spellings of the name, listening language, wait
  time, follow-up questions on/off and follow-up time, AI voice (voice, language, speed, pitch, volume) with **Test voice**, greeting / reply texts with
  placeholders (`{name}`, `{first_name}`, `{username}`, `{role}`, `{assistant}`, `{greeting}`) and ▶ play buttons,
  **Test wake word** (live microphone check), sound style/volume and per-event switches. **Save** applies to
  everyone. Settings are stored in `backend/data/voice_settings.json`.

API: `GET /api/voice/settings`, `PUT /api/admin/voice`, `POST /api/admin/voice/preview`, `POST /api/admin/voice/reset`.
Every assistant answer also carries `speech` — the plain spoken version (units and dates read naturally).

## AI brain & personal assistant (voice operator)

Navnidhi Assist is now a personal assistant for every user. It understands **English, हिंदी and मराठी** (typed or spoken),
does the main entries for you by voice, remembers what you tell it and suggests what to do next.

**Voice / chat operations.** Each one asks only for what is missing, shows a preview card (with the same checks as the
normal page), and saves **only after you say "yes"**. Say "cancel" any time. What a person may do follows their role.

| Say (any language) | What happens |
|---|---|
| "I want to enter a coil in RM" · "NG ची नवीन कॉइल आली आहे" · "naya coil aaya NG ka 304 2B 0.5x1250 5.2 ton" | RM entry: asks customer, grade, size, weight, challan, unloading point… → preview → saves to the register and the RM sheet |
| "enter FG for coil NG 1532" | FG entry: goes through the processing lines ("as planned", or the actual weights "0.41 and 0.5 and 0.83") → preview with scrap → posts |
| "make dispatch for NG" | Dispatch: which coils, invoice number (next number suggested) → preview → posts the invoice |
| "reverse last RM entry" (admins) | Reverse with a reason → confirm → Excel rows removed, stock restored (the coil number goes back too) |
| "statement for NG in Excel" | Downloads the customer statement |
| "open RM entry" · "आरएम एंट्री उघडा" · "डिस्पैच खोलो" | Opens the page |
| "create user" (admins) | Asks name / username / role, makes a temporary password |
| "remember that I look after NG" · "remind me to call Tenneco at 4" · "what do you remember about me" · "forget Tenneco" | Personal memory |

Numbers can be spoken: "five point two ton", "पाच दशमलव दोन", "चार पूर्णांक दोन".

**Suggested for you.** Click into the AI bar (or open *My assistant*) to see tasks: your reminders, coils waiting for
FG, FG ready to dispatch, critical mismatches, the work you usually do at this hour, end of day after 6 pm.

**My assistant** (sidebar → Tools, every user): what it remembers (add / delete), the assistant language (shown only —
set by the admin), learning and suggestions on/off, clear history.

**Assistant language (admins only — Admin → AI brain → *Assistant language*).** Choose **English**, **हिंदी** or
**मराठी** and press **Save**. The assistant then answers **only** in that language — typed and spoken answers, the
questions of an entry and the confirmations — whatever language people write or speak in (it still understands all
three). It never switches by itself, and people cannot change it on *My assistant*. The microphone listens for questions
in the same language (the wake phrase keeps the listening language of *Voice & sounds*). Default: English. Without an
API key the built-in engine shows its stock reports in English.

**Only Navnidhi work (always on).** The assistant answers only questions about Navnidhi — stock, coils, customers,
RM / WIP / FG / scrap, aging, dispatch, processing, reconciliation, reports, this app and its entries, your reminders,
greetings and "who are you". Anything outside the system — program code ("write a python code"), general knowledge
("what's the currency of the UK", capitals, history, science), news, weather, sports, maths homework, essays, poems,
jokes, translations of unrelated text, health / legal / money advice — gets one polite sentence in the assistant
language: *"Sorry, I can only help with Navnidhi work — stock, coils, customers, RM / FG entries, dispatch, reports and
this app. Please ask me something about that."* (Hindi: *"माफ़ कीजिए, मैं केवल Navnidhi के काम में…"*, Marathi: *"माफ
करा, मी फक्त Navnidhi च्या कामात…"*). It is enforced three times, so no AI model can slip: (1) the app spots clear
outside questions (in English, Hindi and Marathi) and refuses them **without asking the AI**; (2) a strict
**STRICT SCOPE** section at the top of the master prompt, repeated with every message, tells the model to refuse
everything else — this rule is above the admin's own instructions and the remembered notes, and holds even if someone
insists "it is for work"; (3) an answer that still looks like outside content (code, a general-knowledge essay with no
Navnidhi data) is replaced by the refusal before anyone sees it. If a model wrongly refuses a real Navnidhi question
(e.g. "what is WIP"), the app asks it once more. The built-in engine (no key) refuses the same way. There is no switch
to turn this off.

**AI brain** (sidebar → Admin, admins only). Choose what powers the assistant:

* **Built-in only** (default, no key, works offline): stock questions, all voice operations, memory, suggestions.
* **Groq** (recommended free option): free key with no card from console.groq.com → *API Keys*. Default model
  `openai/gpt-oss-120b` (also `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`). Free plan ≈ 30 requests/minute, 1,000/day per
  model, ≈ 8,000 tokens/minute — enough for a small office, and very fast.
* **Google Gemini**: free key from aistudio.google.com → *Get API key*. Default model `gemini-3.8-flash`.
* **OpenAI**: key from platform.openai.com. Default `gpt-5-mini`.
* **Ollama** (local AI on your PC or network, nothing leaves the premises): install from ollama.com, run `ollama pull qwen3:8b`.
* **Other AI service**: OpenRouter (many `:free` models), Cerebras, Mistral, DeepSeek, xAI Grok, Together, NVIDIA,
  Hugging Face, Fireworks, Anthropic Claude, or any OpenAI-compatible server (LM Studio, vLLM, a company gateway).

**Adding a key.** Pick the service card, paste the key into **API key** and press **Save** (or paste any service's key
in **API keys → Paste another API key** — the service is recognised automatically). After saving, the field shows the
saved key (e.g. `gsk_…N0eO · Saved`) with **Change key** and **Remove key**; the page stays exactly like that after
switching pages or browser tabs. The key field is a masked text field, so the browser never fills a saved password into
it. Unsaved edits are kept while you visit another page and come back. For each key the page shows:

* **Models this key can use**: free models are marked, with the context size. Click one to choose it.
* **API limits**: requests and tokens left, plus when they reset (Groq: requests per day and tokens per minute; OpenAI,
  Cerebras and others that send them too). If a service does not report limits, the page says *not available for this
  provider*.
* **Credit**: balance where the service reports it (OpenRouter: plan, credit left and used; DeepSeek: balance).
  Groq's free plan has no balance, only limits. OpenAI does not give the balance through the API (see platform.openai.com/usage).
* **Used by Navnidhi today**: requests and tokens this app has sent.

**Test connection** shows the same details for the saved provider.

**How answers are made.**

* **No AI key** → the built-in engine answers: fixed phrases, the built-in reports and the step-by-step entries.
* **Any AI key set** → **the AI answers every message.** Before each question it receives a **master prompt**:
  * what Navnidhi does (job work on stainless coils);
  * what RM / WIP / FG / scrap / aging mean, and how coil numbers look;
  * the customers, the app's pages and today's key figures;
  * who is asking (name, role, what it remembers about them) and the language rules.

  The AI then uses **tools** that read the real data of the person's day session:

  | Tool | What it does |
  |---|---|
  | `find_coils` | Coils filtered by any mix of customer, open/closed, RM/WIP/FG, age, grade, size, received dates, warning flag, sorting |
  | `list_issues` | Reconciliation problems, e.g. coil-name mismatches, aging, high scrap |
  | `fg_pending` | FG waiting for dispatch |
  | `stock_summary` | The whole company or one customer |
  | `builtin_report` | Every built-in report: coil history, dispatch report, today's plan, market parties … |
  | `start_operation` | Starts an RM / FG / dispatch / statement … entry |
  | `open_page` | Opens a page of the app |
  | `remember`, `forget` | Personal memory |

  Figures always come from the tools, never from the AI's imagination. The tables the tools find are shown under the
  answer. Entries still ask for missing details, show a preview and save **only after "yes"**.

  Examples: *"show the NG stock older than 100 days"* · *"name mismatch coils in UB"* · *"summary of Llabdhi stock"* ·
  *"open RM module and make 1 entry"* · *"NG का 60 दिन से पुराना FG कितना है?"* · *"write a python code for hello world"*.
* If the AI cannot answer (no internet, wrong key, free limit used up), the built-in engine answers, and the reply ends
  with a note saying why. Short "try again in a few seconds" limits are waited out automatically.
* Under each answer the small label shows who answered: e.g. *AI · Groq · openai/gpt-oss-120b*, or the built-in
  report name.

**Master prompt.** Admin → AI brain → *Master prompt* shows the full text the AI receives, and the tools it may use.
Add your own rules in **Your extra instructions** (e.g. "mention FG older than 60 days as urgent"). They are added at the
end of the master prompt.

Tip for free plans: each question uses roughly 3,000–6,000 tokens (prompt + data). Groq's free plan allows about
8,000 tokens a minute **per model**, so the app uses two Groq models in turn (`openai/gpt-oss-120b`, then
`openai/gpt-oss-20b`). When one is at its limit the next takes over, and when both are busy it waits up to 25 seconds
before answering. The server log shows a line `[ai] groq/… at its limit … trying the next model` when that happens.
Only models that were tested to read the data first are used in turn. If an answer contains stock figures but no data
was read, the AI is made to look the data up first, so figures are never made up. If the limit is hit after the data
was found, the table is still shown with a short note. Gemini's free tier allows far more tokens per minute.

**Voice with the AI.** "Hey Navnidhi" works at any time, even while an answer is still being prepared. A question
spoken then is answered, and the older answer is still shown in the chat. Speech engines write the name in many ways.
"Hey Navneet", "Hey Navnit", "Hey Navni", "Hey Nidhi", "heynavnidhi", "हे नवनिधी" and "ए नवनिधी" all wake it, while
normal sentences such as "hey navigate to…" do not. If your microphone still misses it, open **Voice & sounds** and press
**Test wake word**. It shows exactly what was heard; add that spelling under *Also accept*. Spoken answers skip tables
and code, which stay on screen only.

With an AI connected the assistant answers **anything** (code, letters, maths, explanations), chats freely in Hindi and
Marathi, understands messy sentences for the operations, and learns facts about each person from the conversation.
Keys are stored in `backend/data/ai_keys.json` (up to 10, see *API keys* below), on the server only. You can also put them in `.env`:
`GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `MISTRAL_API_KEY`, `DEEPSEEK_API_KEY`,
`CEREBRAS_API_KEY`, `XAI_API_KEY` or `OLLAMA_URL`. When a free limit is reached the message says when to try again, and the
built-in engine answers in the meantime.
Toggles: learn about each person · suggest tasks · send key stock figures to the AI · and each
voice operation separately. If the AI is unreachable the built-in engine answers instead.

**Voice wake-up after a timeout.** If nobody speaks after "Hey Navnidhi", the assistant says "Sorry, I didn't catch that"
and goes back to waiting for the wake word, with the microphone left on. Saying "Hey Navnidhi" again always wakes it,
also in हिंदी / मराठी script ("हे नवनिधी"). If the browser silently stops the microphone, the app notices within about
a second and starts it again.

Spoken answers use a Hindi voice for Hindi and a Marathi voice for Marathi (a Hindi voice if the PC has no Marathi
voice — Chrome/Edge online voices are the best). For Marathi/Hindi speech recognition use Chrome or Edge.

### API keys: several keys, automatic switching and limits (Administration → AI brain)

**Model list.** In *Connection*, the **Model** list stays disabled until an API key is entered. As soon as you paste a key,
the app reads the models that key can use and fills the list. The best model for this app is marked **★ recommended**,
with the reason, and is selected for you (for Groq: `openai/gpt-oss-120b`). *Automatic* uses the recommended model.

**Saved limits.** Each key's latest details are saved with the key, so they are still shown after **Save** or a page
refresh: requests and tokens left, the time until they refill, credit (OpenRouter, DeepSeek), its models and Navnidhi's own
use today. They update after every AI answer. *Check limits* or *Refresh* reads them again; this uses 1 request.

**Up to 10 keys (API keys card).** Add keys from more Groq accounts, or from other services such as OpenRouter or Gemini.
Each key is recognised automatically, and the arrows set the order.

- The first ready key answers. Keys of the service chosen above go before keys of other services.
- **Per-minute limit reached:** the next key answers at once, without waiting and without an alert.
- **Daily limit used up**, or the service reports 0 requests left: the key **rests** until its limit refills (the service says
  when, for example "in 2.1 h"). The next key answers in the same moment, so the person asking notices nothing. When the
  rest is over, the key joins in again by itself. *Try again now* ends a rest early.
- **Key refused** (wrong or revoked, 401/403), or **paid credit used up** (402 / insufficient quota): the key is **deleted**.
  An ordinary per-minute or daily limit never deletes a key — even when the service's message mentions "billing"
  (Groq's free-limit message links to its billing page) the key only rests until the limit resets.
- **Every key used up:** the built-in engine answers, and the answer says when the AI is back.

**Alerts.** Admins get an in-app notification on any page (with an *Open AI brain* button) when:
- a key has 10% or less of its daily limit left
- the assistant switched to the next key
- every key is used up
- a key was removed
- a key is back

With *Also send an email* switched on, the same alerts are emailed: once per event and key per day, to the addresses
entered, or to the app's own mailbox when left blank. This uses the email settings in `.env`; *Test* sends a sample. The
last alerts are listed on the card.

Keys and their saved details are kept in `backend/data/ai_keys.json`, on the server only; the browser only ever sees
`gsk_…N0eO`. Keys saved by older versions are moved there automatically. An API key in `.env` (for example
`GROQ_API_KEY`) is still used when the list has no key for that service.

### Test the assistant (Administration → AI brain)

The **Test the assistant** card lets an admin try questions before people use them:

- **Chat.** Type a question, or press the microphone and speak it. The answer appears exactly as people see it (text,
  tables, cards). Under it you see **who answered** (the AI with its model, or the built-in engine), the tools it used and
  how long it took. *Speak answers* reads the answer aloud. *New test* starts a fresh conversation. Test questions are
  never stored in the admin's memory.
- **Voice level bar.** Shows the microphone loudness live (0–100) while you speak, with the peak. The red line is the
  level a question should reach. Green means your voice is loud enough; amber means "too quiet: speak up or move closer".
  Most PCs read about 0–15 in a quiet room and 50–80 for normal speech.
- **Recognition confidence bar.** How sure Chrome/Edge was about the sentence (for example 86%). Move its red line up
  (for example to 60%) and, after **Save lines**, any voice question heard below it gets "Sorry, I didn't catch that clearly.
  Please say it again." instead of a guess. A line at 0% (the default) turns this off. Some browsers do not report a
  confidence; those sentences are always answered.
- **Heard / Understood as.** *Heard* shows the sentence word by word while you speak, plus the browser's other guesses.
  *Understood as* shows the sentence the assistant actually answers, with each change listed. For example:
  "show me the summery of love d stock" → "Show me the summary of **LLABDHI** stock"
  ("summery" → summary · spelling, "love d" → LLABDHI · customer name).

**How sentences are understood.** This applies to every question, typed or spoken, in the assistant bar as well. Before
answering, the app fixes what speech engines usually get wrong:

- customer names ("love d", "lab the", "लब्धि" → LLABDHI; "u b" → UB; "n g" → NG; "next us" → NEXUS; "bull knee" →
  BHULNI; "ten echo" → TENNECO; "hindal co" → HINDALCO)
- market party names ("golden metals" → GOLDEN METAL)
- spoken numbers ("three oh four" → 304, "zero point five" → 0.5)
- grades ("3 0 4 l" → 304L)
- coil numbers ("n g 1539" → NG-1539, only when that coil exists)
- office words ("r m" → RM, "coal" → coil, "name miss match" → name mismatch, "dispach" → dispatch)

Normal sentences such as "I loved the report" are left alone. The assistant bar shows a small *understood as "…"* line
under your question when something was changed.

**Teach a correction.** If a word is always heard wrongly (a new party name, a local accent), add it under *Teach a
correction*: **heard as** "nav rattan" → **means** "NAVRATAN VINIMAY". From then on it applies to everyone's typed and
spoken questions. Press *Understood wrong? Teach a correction* under a sentence to fill the boxes from it. Corrections are
saved in `backend/data/voice_corrections.json`.

While the test microphone is on, "Hey Navnidhi" listening pauses so both don't fight for the microphone, and it resumes by
itself afterwards.

### Assistant knowledge: invoices, billing details and dispatch

The assistant knows the invoice, billing and dispatch flow. It works with the built-in engine alone. With an AI key it gives fuller answers, and it still uses the same exact data tools.

| Ask | What happens |
|---|---|
| "invoice 571", "NS/JW/26-27/0571", "pcs and qty of invoice 571", "is invoice 573 dispatched" | Shows **Dispatched / Not dispatched**, the uploaded PDF check, the matching billing table or email, the billed lines, and billed vs FG by coil (with leftover pcs). |
| "billing details waiting", "billing details of NG" | Lists every pending billing mail and billing table with its status: ready, partial, unmatched, awaiting FG, scrap only… |
| "prepare dispatch for invoice 571" | Opens Dispatch already filled in (`/dispatch?billing=NG:12` or `/dispatch?inv=<batch>:<n>`). **Nothing is posted until you confirm.** |
| "dispatch register" | Shows the dispatches posted so far. |
| "how is the leftover pc calculated", "what do green / yellow / red mean", "how do I upload invoices", "how to reverse a dispatch" | Explains the app's own rules, which are built into `app/brain/dispatch_kb.py`. |

Rules the assistant follows:
- Billed lines are dispatched at **exactly their billed pcs and qty**.
- Extra FG pcs become a leftover line that keeps FG − billed. Example: NG-1328 is billed 11 pcs, 2.307; FG has 12 pcs, 2.336; the leftover is 1 pc, 0.029.
- With an AI key, the model reads the exact summary from the data tools. It is told never to invent pages, buttons or figures.
- The assistant answers Navnidhi work only. Questions outside that scope are politely refused.

## Work sessions (one per user per day)

- Every user works in a private **day session**: their own copy of the uploaded files, RM / processing / FG / dispatch entries and workbook edits. Two users do not see each other's unfinished work.
- **First sign-in of a new day:** the app opens a completely fresh, empty session and asks:
  - **Copy yesterday's session**: everything from that day (files, entries, edits) is copied into today's session and work continues from there; or
  - **Start completely fresh**: upload today's files.
  Other users' sessions can also be copied (*Copy another user's session*).
- The header shows the active session date. Its menu has **Download all updated files**, **New session**, **My sessions** and **End day**.
- **End of day:** account menu → **End day & sign out** lists every workbook (changed ones marked), downloads them as one zip named `Navnidhi stock files DD.MM.YYYY.zip`, or one by one, and then signs out.
- Sessions are kept for `SESSION_KEEP_DAYS` days (default 45, set in `.env`). Older sessions give up their files; the list entry stays.
- History → **Work sessions** shows starts, copies and downloads.
- API: `GET /api/session`, `POST /api/session/new`, `POST /api/session/copy {source_id?}`, `GET /api/session/download`, `GET /api/session/files/{code}/download`, `GET /api/sessions?everyone=`, `GET /api/sessions/{id}/download`, `DELETE /api/sessions/{id}` (admin).

## Workbook editor (edit any Excel file in the app)

**Tools → Workbook Editor** opens any workbook of the session (customer stock files and the job work processing file) in an Excel-like grid. Both admins and users can edit.

- The grid shows the workbook's own column widths, frozen panes, merged cells, bold / colours / borders and sheet tabs. Long sheets scroll smoothly; rows load as you scroll.
- **Edit:** click a cell and type, or double-click / F2 to change its content; Enter / Tab saves and moves on. The formula bar shows the real content (formulas such as `=N3-O3-P3-R3-Q3`, dates as `dd.mm.yyyy`). Typing `=` starts a formula.
- **Excel keys:** the editor uses **only real Microsoft Excel shortcuts**; press **F1** for the full list. The main ones:
  - **Move:** arrows; Ctrl+Arrow (edge of the data); Home; Ctrl+Home / Ctrl+End; PgUp / PgDn; Alt+PgUp / PgDn (one screen left / right); Ctrl+G or F5 (Go To); Ctrl+Backspace (back to the active cell).
  - **Enter / Tab:** move down / right. Inside a selection, the active cell walks through the selection the way Excel does.
  - **Select:** Shift+Arrow; Ctrl+Shift+Arrow; Shift+Home; Ctrl+Shift+Home / End; Shift+Space (row); Ctrl+Space (column); Ctrl+A (the data, press again for the whole sheet); Shift+Backspace.
  - **Edit:**
    - F2 edits a cell; F2 again switches between Edit and Enter mode. Esc cancels.
    - Ctrl+Enter fills the whole selection with the entry.
    - F4 cycles `$A$1 → A$1 → $A1 → A1`.
    - Delete clears the selection. Backspace clears the active cell and starts typing.
    - Ctrl+D / Ctrl+R fill down / right; formulas adjust their references like Excel.
    - Ctrl+; enters today's date; Ctrl+Shift+; enters the time.
    - Ctrl+' copies the formula from the cell above; Ctrl+Shift+' copies its value.
    - Alt+= is AutoSum (SUBTOTAL when rows are filtered).
    - Ctrl+Z / Ctrl+Y undo / redo.
    - Ctrl+C / Ctrl+X / Ctrl+V copy, cut and paste, also to and from real Excel. A copy shows the marching-ants border; Esc removes it. Formulas pasted inside the editor adjust their references.
    - Ctrl+- deletes the selected rows.
  - **Data:**
    - Ctrl+Shift+L turns the filter on / off; Ctrl+Alt+L reapplies it.
    - Alt+↓ on a heading opens its filter. Alt+↓ in a data cell opens *Pick from drop-down list* (the column's text entries).
    - Ctrl+F finds; Shift+F4 finds the next match; Ctrl+H replaces (also inside formulas; Ctrl+Z undoes it).
  - **Sheets & view:**
    - Ctrl+PgDn / PgUp go to the next / previous sheet. Ctrl+Tab or Ctrl+F6 go to the next workbook (with Shift: previous).
    - Ctrl+` shows formulas. F9 reloads the values (*Calculate now*). Ctrl+S only confirms the save; changes already save automatically.
    - Shift+F10 opens the right-click menu. Ctrl+Shift+F1 turns full screen on / off.
  - **Browser limit:** in a normal browser tab the browser keeps Ctrl+PgDn / PgUp and Ctrl+Tab for its own tabs. In full screen (Ctrl+Shift+F1) Chrome / Edge pass them to the editor; Ctrl+F6 always works for workbooks. Formatting keys (Ctrl+B / I / U, Ctrl+1) and inserting rows are not part of this editor.
  - The name box shows the selection (`F250`, `D:D`, `2:2`). The status bar shows Sum and Count of the selection.
- **New rows:** type on the green **+** row under the data. The row continues the sheet's formats and row formulas.
- **Delete rows:** select rows (click the row numbers) → **Delete rows** or right-click. Rows below move up.
- Every change saves at once to the session copy and is recorded in **History → Excel workbooks** with *old → new* per cell, plus in the editor's **Changes** panel. Formulas in the edited rows are recalculated (`TODAY()` and aging show today's value).
- If someone else changed the same cell meanwhile, a dialog shows *you saw / now / your value* so nothing is overwritten silently.
- Edits to an RM sheet also update the RM register, so dashboards, entry forms and the assistant stay consistent.
- **Download** gives the edited workbook (dated name).
- **Filters (Excel AutoFilter):** **Filter** in the toolbar (or Ctrl+Shift+L) puts the drop-down buttons **on the sheet's own heading cells**, such as *COIL NO.*, *Grade*, *Cus* in NG-FG row 1 or the heading on row 5 of PACKET. The column letters A, B, C do not get buttons.
  - **Heading row:** found automatically for every sheet: the template row of RM sheets, the processing-file heading, otherwise the row with the most text headings above the first data row. As in Excel, select the heading cells of one row before Ctrl+Shift+L to use another row.
  - **Values list:** each drop-down lists the column's values with counts (search box, *Select all*, *(Blanks)*). It also filters by text / number: contains, does not contain, equals, begins / ends with, greater / less than.
  - **Keyboard:** Alt+↓ on a heading opens its list. ↓ moves into the list, Space ticks, Enter = OK, Esc or Alt+↑ closes.
  - **Several columns:** filters on several columns combine.
  - **Hidden rows:** they are skipped by arrows, Ctrl+Arrow, Enter, Delete, copy / paste, fill, Sum / Count and **Delete rows**, so only the visible rows are touched.
  - **Status bar:** shows *716 of 4,944 rows* with **Reapply** and **Clear**.
  - **Speed:** filtering is done by the server, so it is fast on the big processing file too.
- **Full screen:** the **Full screen** button (or Ctrl+Shift+F1) gives the whole screen to the grid; Esc leaves it. A bar at the bottom lists the main shortcuts and the status bar shows a running clock. The workbook menu and the sheet tabs switch files with the mouse.

### Editor speed

The editor keeps a ready copy of every opened sheet in memory, so it reacts like desktop Excel even on the 5 MB Llabdhi file and the 6,000-row processing file:

| Action | Before | Now |
|---|---|---|
| Open a big sheet (first screen of Llabdhi RM) | 9.5 s | 0.1–0.2 s |
| Find (Ctrl+F) on Llabdhi | 5 s | 20–200 ms; results update **while you type** (no Enter needed) |
| Filter on Llabdhi / processing (first time) | 9.3 s / 1.6 s | 10 ms / 100 ms (repeat filters under 30 ms) |
| Save one cell (NG / Llabdhi) | 1.1 s / 0.7 s, then several seconds of re-reading | 0.2–0.35 s, nothing blocks after it |
| Typing inside a cell | — | about 15 ms per key |

- Only the changed cells are written to the workbook; the sheet is not re-read after a save.
- The RM register and dashboards are refreshed **in a small helper process** that starts with the app (you will see a second `python` process in Task Manager, about 100 MB). It keeps that work off the editor, so saving and scrolling stay smooth. If the helper cannot start, the same work runs inside the app (just slower).
- Very wide sheets (Llabdhi RM has stray formatting up to column XEX) are read up to column KN (300 columns); cells beyond that cannot be edited in the app.

**Coil search → edit:** on a coil page (or the **Edit** button in Coil Search results) **Edit coil info** opens that coil's RM-sheet row as a form. Every column is labelled with its heading, calculated columns are shown read-only, and changed fields show their old value. **Open in workbook** jumps to the same row in the editor.

## Customer statement (FG / RM / WIP / scrap)

**Tools → Customer Statement** builds the statement customers ask for (“give us available FG, RM and scrap details”):

1. Choose the customer.
2. Tick what to include: **Raw material**, **Work in progress**, **Finished goods**, **Scrap** (generated / dispatched / balance). Optional filters: grade, party (market job work), thickness, width, coil text.
   - **FG by processing condition:** every FG packet is tagged from the PROCESS / packing columns of the FG sheet (or the processing file's PROCESSING CONDITION): End cut, Slitting, Cut to length, PVC coating, N4 / polish, Laser / rework, Equal parts / baby coil, Metal packing, Loose, Wooden box … with packet count and MT. For each condition choose **All**, **Only** (keep just these) or **Exclude** (e.g. leave out End cut). *Condition contains* matches any free text such as `ECOPLAST`.
   - **Columns:** tap a column chip to leave it out of that section (Sr, coil no., dates, age, grade, size, nos, process condition, qty …). The choice is remembered on that PC. *Summary by grade & size* can be switched off for FG.
3. Check the **preview**, laid out like the final document: letterhead, summary cards, the sections with totals, and FG summarised by grade and size.
4. **PDF** or **Excel**: a confirmation shows exactly which sections the file will contain, then the download starts. Both files carry the letterhead. The PDF is A4 with page numbers; the Excel file has totals and an A4 print setup.

Admins set the letterhead with the **Letterhead** button (company name, tagline, address, GSTIN, phone, email). It is stored in `.env` as `COMPANY_NAME`, `COMPANY_TAGLINE`, `COMPANY_ADDRESS`, `COMPANY_GSTIN`, `COMPANY_PHONE`, `COMPANY_EMAIL`.

The page keeps its settings in the address bar, so a statement can be bookmarked or opened as `/statement?customer=NG&fg_exclude=endcut`.

Files uploaded with an older version of the app are re-read once in the background after an update so their FG rows gain the process condition.

API: `GET /api/statement/options`, `POST /api/statement/preview`, `GET /api/statement/download?customer=&sections=rm,wip,fg,scrap&format=pdf|xlsx&grade=&party=&thick=&width=&q=&fg_only=&fg_exclude=&fg_cond=&fg_groups=&columns=rm:coil,grade|fg:coil,qty`, `GET|PUT /api/statement/letterhead`.

### Assistant: details and Excel downloads

New default intents (admins can edit, disable or extend them on **AI Assistant**):

| Intent | Example | Answer |
|---|---|---|
| FG details | “give me the details of 439 fg for NG” | FG packets with summary by grade and size |
| RM details | “439 rm for NG” | Available RM coils |
| WIP details | “wip llabdhi” | Coils under processing |
| Scrap details | “scrap NG” | Generated / dispatched / balance |
| Customer statement | “fg rm and scrap details of UB” | Summary plus PDF / Excel download and a link to the Statement page |
| Excel yes / no | “yes” / “no” | After a details or dispatch answer the assistant asks *Do you want this as an Excel sheet?*. **Yes** shows Excel (and PDF) download buttons. **No** declines |


## Sign-in, roles and users

The whole app needs a sign-in — every page and every `/api` call except the sign-in itself. Nobody can sign up: an account exists only if an admin created it.

### The first admin comes from `.env`

```
ADMIN_USERNAME=admin
ADMIN_PASSWORD=your-strong-password
ADMIN_NAME=Administrator
SESSION_HOURS=12        # how long a sign-in lasts
AUTH_SECRET=            # optional; empty = the app creates one. Changing it signs everybody out
```

- `setup_windows.bat` asks for the username and password and writes them here. To change them later, edit `.env` in Notepad or run `backend\.venv\Scripts\python.exe backend\scripts\set_admin.py`.
- The app reads `.env` again whenever it changes, with no restart. A new `ADMIN_PASSWORD` works at once and signs out the admin's old sessions.
- This admin is managed **only** in `.env`. In the app it is marked `.env`, and nobody (not even another admin) can disable, delete, demote or rename it there.
- Changing `ADMIN_USERNAME` creates (or reuses) that account as the `.env` admin and disables the previous one.
- `.env` holds passwords. Keep it on the server PC; do not email or upload it.

### Roles

| | User | Admin |
|---|:-:|:-:|
| Overview, customers, coil search, market, reconciliation, processing, analysis | ✓ | ✓ |
| Upload stock files, download files and the export report | ✓ | ✓ |
| RM Entry and RM register | ✓ | ✓ |
| Processing Entry (work orders), FG Entry, Dispatch, billing tables | ✓ | ✓ |
| Navnidhi Assist (asking questions), Excel / PDF downloads from it | ✓ | ✓ |
| Work sessions (own), Workbook Editor, coil edit, Customer Statement | ✓ | ✓ |
| Other users' sessions, statement letterhead | | ✓ |
| Edit / reverse RM entries; reverse work orders, FG entries, dispatches | | ✓ |
| Delete uploaded files | | ✓ |
| Users: add, edit, reset password, change role, disable, delete | | ✓ |
| Customer setup: add, edit, delete, restore | | ✓ |
| AI Assistant intents, History, Team activity, Email settings / Customer Mail, RM templates & re-sync | | ✓ |
| Email (read, reply, archive, …) | as set in Email → ⚙ → Who can do what | ✓ |

The server enforces these rules (one list in `backend/app/auth.py`: `ADMIN_ONLY`). The interface hides what a user cannot use and never mentions admin areas: admin menu entries and buttons are simply not shown, an admin address opened by a user shows a plain *Page not found*, and refused API calls answer only *You don't have access to this*. The sign-in screen does not reveal set-up details either (a missing `.env` admin is written to the server log).

After every sign-in a short typographic **NAVNIDHI** splash plays with a greeting (*Good afternoon, Ravi*) — for admins and users. Click it to skip. The header shows a running clock.

### Users (Administration → Users)

- **Add user:** name, username, role and a password. The app can suggest a strong one. Tick *Ask them to choose their own password* (on by default) so the person sets a private password at first sign-in. The sign-in details are shown once, with copy buttons.
- **Reset password** gives a new temporary password and signs that person out everywhere.
- **Disable** blocks sign-in straight away (open sessions end on their next click). **Enable** gives access back.
- **Delete** removes the account for good. Their name stays on the entries and history they made, and the username can be used again.
- An admin cannot disable, demote or delete their own account, and there is always at least one active admin.
- Passwords: at least 8 characters, with letters and numbers. They are stored only as salted PBKDF2-SHA256 hashes.
- Everyone can change their own password from the account menu (top right) → **Change password**. This signs out their other devices.

### Customer setup (Administration → Customer setup)

The customer list started as the built-in list and now lives in the database.

- **Code:** short name such as `NG`. It cannot be changed after the customer is created.
- **Names in file names:** words that identify the customer's stock file, for example `JSL` for `JSL STOCK 14.11.2026.xlsx`.
- **Names in the processing file:** values in the `CUS NAME` column that belong to this customer.

Changes apply at once to file detection, the dashboards, entry forms, the assistant and email sorting. **Delete** hides a customer but keeps its files, RM entries and history; it can be **restored**. `MARKET` collects every processing row that matches no other customer, so it cannot be deleted. A name can belong to only one customer.

### Team activity (Administration → Team activity)

- The app sends a small heartbeat once a minute while it is open, saying whether the keyboard or mouse was used in that minute and the tab was visible. **Active time** = minutes with real use; **App open** = minutes the app was open, active or idle. A break longer than 5 minutes starts a new *work span*.
- Per user and day: online now / last seen, active and open time, first and last seen, work spans, sign-in / sign-out marks on a 24-hour day line, an hour-by-hour strip, the last 7 days, the kinds of work done (RM, FG, dispatch, workbooks, statements, assistant …) and the full **day log** (optionally with every page opened). **Day log (CSV)** downloads it. Pick any earlier day with the date control.
- **Status** of every account, shown on Team activity and on **Users → Presence**:
  - **Online** – the app is open and was used in the last 5 minutes (shown at once after sign-in);
  - **Idle** – the app is open but untouched for 5 minutes or more;
  - **Signed out** – the user pressed *Sign out* (shown at once, with the time);
  - **Offline** – the app was closed without signing out (no heartbeat for about 2½ minutes).
- **Live sign-in / sign-out notifications.** While an admin has the app open, a notification pops up within a few seconds whenever another user signs in or out (name, role, time, *Open Team activity*). The Team activity and Users pages refresh their status at the same moment. The Users page's **Account** column (Enabled / Disabled) is separate: it only says whether the account may sign in.
- Presence data is kept for about 13 months (`public.user_presence`).
- API (admin): `GET /api/activity/presence?day=YYYY-MM-DD&days=7`, `GET /api/activity/live?after_id=<id>` (sign-in / sign-out events after that id; `-1` returns just the latest id); every signed-in user: `POST /api/activity/heartbeat {active, page}`.

### Sessions and security notes

- A sign-in lasts `SESSION_HOURS` (default 12). After that, or after a password change, reset, disable or delete, the next click returns to the sign-in screen.
- Five wrong passwords for one username from one PC lock that sign-in for 10 minutes.
- Sign-ins (and failed attempts), user changes and customer changes appear in **History → Access & users** and **Settings & admin**.
- API: `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`, `POST /api/auth/change-password`, `GET /api/auth/status` (public), `GET|POST /api/users`, `PATCH|DELETE /api/users/{id}`, `GET|POST /api/customers`, `PATCH|DELETE /api/customers/{code}`, `POST /api/customers/{code}/restore`. Send `Authorization: Bearer <token>`. Plain download links also accept `?access_token=` on GET.


**Automatic sign-in (preview / demo machines only).** `AUTO_LOGIN=<username>` in `.env` opens the app already signed in as that user, with no sign-in screen. After **Sign out**, the sign-in screen stays for that browser tab. Keep `AUTO_LOGIN` **empty** on a real installation (the shipped `.env` has it empty): anyone who opens the address would be signed in.
