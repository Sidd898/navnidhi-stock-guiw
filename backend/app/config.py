"""Static configuration: customer registry, tolerances and paths."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("NAVNIDHI_DATA_DIR") or (BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
PARSED_DIR = DATA_DIR / "parsed"
MANIFEST = DATA_DIR / "manifest.json"
FRONTEND_DIST = BASE_DIR.parent / "frontend" / "dist"

COMPANY = "Navnidhi"
UNIT = "MT"

# ---- Validation tolerances --------------------------------------------------
QTY_TOL = 0.01              # MT – differences below this are treated as equal
WEIGHT_GAIN_WARN_PCT = 3.0  # negative scrap (output > input) above this % is flagged
HIGH_SCRAP_PCT = 5.0        # scrap above this % of input on a closed coil is flagged
RM_AGING_WARN_DAYS = 60     # RM lying unprocessed longer than this is flagged
FG_AGING_WARN_DAYS = 30     # FG lying undispatched longer than this is flagged

# ---- Customer registry -----------------------------------------------------
# aliases     -> tokens used to recognise the customer in a FILE NAME
# proc_names  -> values used in the processing file "CUS NAME" column
# catch_all   -> processing rows of unknown customers are attributed here
CUSTOMERS = [
    dict(code="MARKET", name="Navnidhi Market Job Work", aliases=["NAVNIDHI MARKET", "MARKET"],
         proc_names=[], catch_all=True),
    dict(code="NG", name="NG", aliases=["NG"], proc_names=["NG"]),
    dict(code="LLABDHI", name="Llabdhi Manufacturing", aliases=["LLABDHI", "LABDHI"],
         proc_names=["LLABDHI", "LABDHI"]),
    dict(code="UB", name="UB Stainless", aliases=["UB"], proc_names=["UB"]),
    dict(code="BHULNI", name="Bhulni", aliases=["BHULNI"], proc_names=["BHULNI"]),
    dict(code="METAL ONE", name="Metal One", aliases=["METAL ONE", "METALONE"],
         proc_names=["METAL ONE", "METALONE"]),
    dict(code="NEXUS", name="Nexus", aliases=["NEXUS"], proc_names=["NEXUS"]),
    dict(code="HINDALCO", name="Hindalco", aliases=["HINDALCO", "HUNDALCO"],
         proc_names=["HINDALCO", "HUNDALCO"]),
    dict(code="TENNECO", name="Tenneco", aliases=["TENNECO"], proc_names=["TENNECO"]),
]

PROCESSING_TOKENS = ["PROCESSING"]
FILENAME_STOPWORDS = {"STOCK", "FILE", "REPORT", "JOB", "WORK", "JOBWORK", "STATEMENT",
                      "COPY", "FINAL", "MANUFACTURING", "PVT", "LTD"}
