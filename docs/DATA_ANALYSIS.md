# Navnidhi – Data Analysis (snapshot 14.11.2026)

## 1. Business flow inferred from the files
Navnidhi does **job work** (slitting / cutting / PVC coating) on coils that customers send in.

```
Customer coil received ──► RM (Available Qty RM)
        │ planned in processing file
        ▼
      WIP  (processing file col "WIP" > 0)
        │ processed
        ▼
      FG   (FG sheet row with blank Dispatch date)
        │ invoiced
        ▼
   Dispatched (+ trimming / end-cut Scrap)
```

Ledger identity on every customer RM row (the Excel formula):
`Net Wt = Dispatched + Available RM + WIP + Available FG + Scrap`

## 2. Files

| File | Role | Sheets used | Key column |
|---|---|---|---|
| JOB WORK PROCESSING FILE | **Master processing register** (6,009 plan lines) | Sheet1 | `COIL NO.`, `CUS NAME`, `PLANNED QTY`, `WIP`, `DISPATCHED QTY` |
| NG STOCK | Customer ledger | NG-RM, NG-FG, SCRAP | `COIL NO.` (NG-1509-…) |
| LLABDHI MANUFACTURING | Customer ledger | LLABDHI RM, LLABDHI FG, SCRAP | `NAVNIDHI COIL NO` (L-594-…) |
| UB STOCK | Customer ledger | UB-RM, UB-FG, SCRAP | `Batch No` (UB-228-…) |
| BHULNI STOCK | Customer ledger | BHULNI-RM, BHULNI-FG, SCRAP | `Batch No` (BH-79-… / BG26-93-BH-75) |
| METAL ONE STOCK | Customer ledger | RM, FG, SCRAP | `NAVNIDHI COIL NO` (M-072-I / 35-383300-M-001) |
| NEXUS | Customer ledger | NEXUS RM, NEXUS FG | `Batch No` (NEXUS-51) |
| HUNDALCO STOCK | Customer ledger (= "HINDALCO" in processing) | RM, FG | `Batch No` (HL-01) |
| TENNECO JOB WORK STOCK | Customer ledger (coils appear under **UB** in processing) | RM, FG | `Batch No` (TENNECO-06-…) |
| NAVNIDHI MARKET JOB WORK STOCK | Ledger for ~50 small market customers (`J/W Customer` column) | RM, FG | `COIL NO.` (KA-26-…, NDS-19-…) |

Column positions differ between files → the parser locates columns **by header name**, never by position.

## 3. Snapshot figures (MT)

| Customer | Received | Dispatched | RM | WIP | FG | Scrap | Processing WIP |
|---|---|---|---|---|---|---|---|
| NG | 7,602.80 | 7,125.41 | 82.75 | 40.37 | 245.17 | 109.09 | 40.37 ✅ |
| LLABDHI | 3,254.98 | 2,919.78 | 196.17 | 73.75 | 16.17 | 49.12 | 73.75 ✅ |
| UB | 2,276.45 | 2,097.48 | 33.91 | 30.64 | 63.60 | 50.77 | 30.64 ✅ |
| BHULNI | 279.57 | 267.85 | 0 | 0 | 8.73 | 2.77 | 0 ✅ |
| METAL ONE | 1,021.07 | 1,009.37 | 0 | 0 | 0 | 11.69 | 0 ✅ |
| NEXUS | 217.10 | 154.12 | 62.00 | 0 | 0 | 0.98 | 0 ✅ |
| HINDALCO | 2.14 | 0 | 0 | 2.04 | 0 | 0.11 | 2.04 ✅ |
| TENNECO | 115.38 | 84.38 | 31.00 | 0 | 0 | 0 | 0 ✅ |
| MARKET | 1,024.04 | 900.02 | 100.49 | 0 | 13.84 | 9.69 | 0 ✅ |

## 4. Exceptions already visible in the data
* **NEXUS**: 10 coils (NEXUS-45…56, 51.45 MT) are processed in the FG sheet (no dispatch date), but the RM sheet still shows them as *Available RM*, with FG = 0.
* **BHULNI**: RM sheet FG = 8.73 MT but FG sheet pending = 0.27 MT (14 coils). 3 rows where Net ≠ Dispatched + Scrap.
* **NG**: NG-1417 / NG-1468 FG differs between the RM sheet and the FG sheet.
* The processing file's `DISPATCHED QTY` is often left blank after dispatch, or contains text such as REPLAN / PLAN CANCEL. Processing-side FG is therefore a *sync check* (warning), not hard truth.
* Stale workbooks: the cached `TODAY()` is 05.10 (Bhulni), 17.07 (Metal One), 22.10 (Nexus), 06.11 (Tenneco), 07.10 (Hundalco), so these files were last recalculated before the snapshot date.
* Negative scrap (weight gain) on 195 NG rows, median −0.8 %. Only gains above 3 % are flagged.

## 5. Matching logic
A coil key is built from the Navnidhi prefix + serial (`NG-595`, `L-591`, `UB-228`, `BH-75`, `M-72-I` …).
If that fails, matching falls back to the mill batch body (`SK2606101R1217-02-N-6812`), then to the full normalised string.
Processing rows are assigned to a customer **by coil first**, then by `CUS NAME` alias. Unknown small customers go to *Navnidhi Market*.
