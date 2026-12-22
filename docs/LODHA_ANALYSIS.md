# Lodha stock — analysis of the workbooks (stock of 04.12.2026)

Source: Google Drive folder **LODHA STOCK** (4 workbooks). This is Navnidhi's **main / own stock**,
separate from the job-work customer stock. The dashboard lives at `/lodha` in the web app.

## 1. The four workbooks

| Workbook | Kind in the app | Sheets used | What one row is |
|---|---|---|---|
| `LODHA STOCK 04.12.2026.xlsx` | `lodha` — Lodha stock (main) | `LODHA RM`, `LODHA FG` (`LAZER`, `Sheet1` ignored) | RM: one coil · FG: one finished-goods line cut from a coil |
| `AUTO STOCK LLP.xlsx` | `llp` — Auto stock LLP | `<Location> RM` / `<Location> FG` for HEMNIL, KALAMBOLI, MITA, STEELEX | same layout |
| `Auto Stocks PVT.xlsx` | `pvt` — Auto stock PVT | RM / FG for RAMDEV, KALAMBOLI, MITA, STEELEX, LODHA | same layout |
| `LLP PROCESSING.xlsx` | `processing` | the single work-order sheet | one W/O line: coil, size, slits, planned, WIP, dispatched, customer, location, process |

Every RM/FG sheet becomes a **stock book** `COMPANY:LOCATION` (e.g. `LODHA:LODHA`, `LLP:KALAMBOLI`, `PVT:MITA`).

### RM sheet columns (header names vary — the parser matches aliases)
Recv date · Coil / batch no · Make · Invoice · Grade · Thick · Width · Length · Finish · **Net wt** · **Dispatched** ·
**Available RM** · **WIP** · **Available FG** · Scrap · Remarks · Point / location.

Balance rule: `Net − Dispatched − RM − WIP − FG − Scrap = 0`. A coil is **open** while RM + WIP + FG > 0.

### FG sheet columns
Process date · Coil no · Grade · Finish · Thick · Width · Length · Nos · Qty · Customer · **Dispatch** · PVC remarks.
A line is **in stock while the Dispatch cell is empty**. Text in Dispatch is classified as
dispatch (date / invoice), transfer, re-plan / return or scrap. `HOLD` in the remarks marks held stock.

### Things in the files the parser has to cope with
* Sheets report huge used ranges (16,384 columns or 1,048,568 rows) — reading stops after 300 blank rows.
* Total rows sit at the bottom of some sheets (e.g. PVT Kalamboli FG 1213.6 MT) — rows without a coil no are skipped.
* `pandas.read_excel` fails on the processing workbook — it is read with openpyxl read-only.
* Processing locations: `LODHA`, `NEO`, `NE0` = Lodha main; numeric codes such as `1556` = Kalamboli.

## 2. Stock on 04.12.2026 (all books)

| | MT |
|---|---:|
| RM (raw coils) | 4,445.357 |
| WIP | 735.524 |
| FG ready | 885.127 |
| **Total in hand** | **6,066.008** |

1,319 open coils · FG sheets: 1,104 lines in stock, 879.149 MT, 237,069 pieces from 531 coils · 19.680 MT on HOLD.

| Book | Total MT | Open coils |
|---|---:|---:|
| Lodha · main stock | 5,290.582 | 1,145 |
| LLP · Kalamboli | 355.424 | 67 |
| PVT · Lodha | 262.324 | 59 |
| LLP · Mita | 138.851 | 17 |
| PVT · Kalamboli | 11.174 | 24 |
| PVT · Mita | 6.548 | 5 |
| PVT · Steelex | 0.605 | 1 |
| LLP · Steelex | 0.500 | 1 |
| LLP · Hemnil, PVT · Ramdev | 0 (history only) | 0 |

* **Top grades:** 409L 1,590.4 · 439 1,155.9 · 430TI 875.1 MT.
* **Aging of open coils** (0–30 d / 31–90 / 91–180 / 181–365 / 1–2 y / > 2 y): 1,943.1 / 1,390.8 / 1,185.1 / 855.5 / 473.9 / 217.6 MT.
* **FG by customer:** STOCK 133.8 · TENNECO (CKM1) 81.7 · TENNECO (CKM2) 65.7 MT …
* **Reserved:** 54 open coils marked RESERVE, 484.122 MT. **Inward, last 7 days:** 71 coils, 496.016 MT.
* **Processing:** 354 lines still carry WIP (169 coils, 129 W/Os) — 725.325 MT; by location LODHA 696.3, 1556 11.0, MITA 10.1.
  On 04.12.2026 58.064 MT was planned; latest W/O NSL-7544/2026-27.

## 3. Data checks found (nothing is changed — a to-do list)

| Check | Count |
|---|---:|
| FG on the RM sheet ≠ FG lines in stock on the FG sheet | 180 |
| WIP on the RM sheet ≠ open WIP in LLP PROCESSING | 50 |
| Remarks say CLOSED but stock still shown | 28 |
| Row does not balance (net − out − stock − scrap) | 4 |
| Same coil open on two rows | 3 |
| Open stock without a coil number | 1 |

## 4. In the app
* After sign-in a **stock chooser** asks: *Lodha stock* or *Job work stock* (keys 1 / 2). Switch any time from the top bar
  (or Account menu → *Switch stock*). The choice is remembered for the browser tab until sign-out.
* Lodha pages: Overview · RM stock · FG stock · Processing & WIP · Coil search / coil journey · Data checks · Upload files.
  Every list exports to Excel; the book picker scopes everything to All / Lodha / LLP / PVT; the date picker opens older uploads.
* Upload the four workbooks on **Upload files** (any signed-in user). The type and date are detected; same type + same date replaces
  the older copy. Deleting a file is admin-only. Files are kept in `backend/data/lodha/`.
