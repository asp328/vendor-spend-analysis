"""
clean_vendors.py
Cleans City of Chicago vendor payments and standardizes vendor names.

Usage:
    python3 clean_vendors.py                                        (uses data/payments_raw.csv)
    python3 clean_vendors.py sample_data/sample_payments_FAKE.csv   (test run on fake data)

Outputs (written to the output/ folder):
    payments_clean.csv        -> load into MySQL
    vendor_categories.csv     -> every payee with payee type + suggested category (review the top ones by hand)
    merged_names_review.csv   -> organizations where several spellings were merged (check these)
    removed_duplicate_rows.csv -> rows dropped because the same voucher was listed twice in the dataset
"""
import os
import re
import sys
from difflib import SequenceMatcher

import pandas as pd

INPUT_FILE = sys.argv[1] if len(sys.argv) > 1 else os.path.join("data", "payments_raw.csv")
OUTPUT_DIR = "output"
START_DATE = "2025-01-01"   # payment-level detail is only complete from Jan 2025: earlier months have
                            # ~3K payments/month vs ~8K-12K after, and older rows are yearly summaries
MATCH_THRESHOLD = 0.92      # how similar two names must be to merge (0-1); raise it if you see bad merges

REQUIRED = ["voucher_number", "amount", "check_date", "department_name",
            "contract_number", "vendor_name"]

SUFFIXES = (r"\b(INCORPORATED|INC|LLC|L L C|LLP|L L P|LTD|LIMITED|CORPORATION|CORP|CO|COMPANY|"
            r"THE|LP|PC|P C|PLLC)\b")

CATEGORY_KEYWORDS = {   # first match wins, so order matters
    # --- spend procurement can't negotiate (excluded from the savings analysis in SQL) ---
    "Pensions & Retirement Funds": ["PENSION", "ANNUITY", "RETIREMENT", "A AND B FUND", "BENEFIT FUND"],
    "Government & Tax Transfers": ["TREASURER", "COUNTY", "STATE OF", "CITY OF", "DEPARTMENT OF",
                                   "DEPT OF", "AUTHORITY", "COMMISSION", "BOARD OF EDUCATION"],
    "Financial & Debt Service": ["BANK", "TRUST", "FINANCIAL", "CAPITAL", "SECURITIES", "FCU", "CREDIT UNION"],
    # --- spend procurement can influence ---
    "Insurance & Benefits": ["INSURANCE", "BLUE CROSS", "HEALTH", "BENEFIT", "DENTAL", "VISION", "PHARMAC"],
    "IT & Telecom": ["SOFTWARE", "TECHNOLOG", "COMPUTER", "SYSTEMS", "DATA", "NETWORK", "MICROSOFT",
                     "ORACLE", "IBM", "CDW", "VERIZON", "AT AND T", "COMCAST", "MOTOROLA", "TELECOM",
                     "WIRELESS", "CLOUD", "DIGITAL"],
    "Construction & Engineering": ["CONSTRUCT", "BUILDERS", "PAVING", "CONCRETE", "EXCAVAT", "ENGINEER",
                                   "CONTRACTOR", "ASPHALT", "ROOFING", "PLUMBING", "MECHANICAL", "ELECTRICAL",
                                   "JOINT VENTURE", "JV"],
    "Utilities & Energy": ["ENERGY", "ELECTRIC", "GAS", "POWER", "EDISON", "FUEL", "OIL"],
    "Professional Services": ["CONSULT", "ADVISOR", "ATTORNEY", "ACCOUNTING", "AUDIT", "STAFFING",
                              "MANAGEMENT", "SERVICES"],
    "Vehicles & Equipment": ["MOTOR", "TRUCK", "FORD", "AUTO", "EQUIPMENT", "TIRE", "PARTS"],
}

# Words that mark a payee as an organization. Payees without them are treated as likely
# individuals (refunds, settlements, reimbursements) and kept out of published tables.
ORG_WORDS = set("""
INC INCORPORATED LLC LLP LTD LIMITED CORP CORPORATION CO COMPANY PC PLLC LP NA GROUP ASSOC ASSN ASSOCIATES
ASSOCIATION SERVICES SERVICE SVCS BANK FUND FD TRUST TREASURER CITY COUNTY STATE DEPARTMENT DEPT
UNIVERSITY COLLEGE SCHOOL SCHOOLS ACADEMY HOSPITAL CENTER CENTRE CTR FOUNDATION INSTITUTE CHURCH MINISTRIES
COUNCIL BOARD AUTHORITY AGENCY COMMISSION SYSTEMS SOLUTIONS TECHNOLOGIES TECHNOLOGY INDUSTRIES ENTERPRISES
PARTNERS PARTNERSHIP CONSULTING CONSULTANTS CONSTRUCTION CONTRACTORS BUILDERS ATTORNEYS FIRM OFFICES
NETWORK HEALTH HEALTHCARE INSURANCE MOBILITY SUPPLY SUPPLIES RENTALS RENTAL VENTURE JV CONSORTIUM CLUB
CONDO CONDOMINIUM INTERNATIONAL NATIONAL AMERICA AMERICAN USA CHICAGO ILLINOIS PENSION ANNUITY RETIREMENT
LIBRARY CLINIC PROJECT ORGANIZATION ORGAN COMMUNITY ALLIANCE COALITION LEAGUE UNION FCU ELECTRIC
ELECTRICAL PLUMBING ROOFING PAVING MOTORS MOTOR AUTO AUTOMOTIVE EQUIPMENT LANDSCAPES LANDSCAPING
MANAGEMENT MEDICAL LABS LABORATORIES PHARMACY ENGINEERING ENGINEERS ARCHITECTS DESIGN MEDIA
COMMUNICATIONS WIRELESS ENERGY GAS POWER FUEL TRANSPORTATION TRANSIT LOGISTICS PRODUCTS SALES
DISTRIBUTORS DISTRIBUTION MANUFACTURING MANUFACTURER HOLDINGS PROPERTIES PROPERTY REALTY DEVELOPMENT
HOUSING APARTMENTS HOMES SHELTER MISSION YMCA SOCIETY FEDERATION OFFICE TREASURY COURT CLERK POLICE FIRE
DISTRICT AIRPORT AIRLINES AVIATION ADMINISTRATION ELECTION MUSEUM THEATRE THEATER ARTS TRUCKING TOWING
TAXI CAB CLEANING SECURITY STAFFING TRAINING EDUCATION LEARNING YOUTH CARE CHILDREN PRESS PUBLISHING
FOODS FOOD RESTAURANT CATERING HOTEL PRINTING GRAPHICS SIGNS SOFTWARE DATA DIGITAL COMPUTER COMPUTERS
TELECOM VENTURES WORKS SHOP STORE STORES MARKET FARMS EVENTS POSTAGE PHONE CERTIFIED ICE
MUTUAL ACCOUNT
""".split())


def parse_dates(s):
    """Accepts MM/DD/YYYY or YYYY-MM-DD; anything else (like a bare year) becomes NaT and is dropped."""
    s = s.fillna("").str.strip()
    us = pd.to_datetime(s.str.extract(r"^(\d{1,2}/\d{1,2}/\d{4})")[0], format="%m/%d/%Y", errors="coerce")
    iso = pd.to_datetime(s.str.extract(r"^(\d{4}-\d{2}-\d{2})")[0], format="%Y-%m-%d", errors="coerce")
    return us.fillna(iso)


def load(path):
    """Reads the raw CSV in chunks, keeps payments since START_DATE, and cleans the amount column."""
    if not os.path.exists(path):
        sys.exit(f"Can't find {path}. Download the data first (see data/README.txt).")
    chunks = []
    for chunk in pd.read_csv(path, dtype=str, chunksize=200_000):
        chunk.columns = [c.strip().lower().replace(" ", "_") for c in chunk.columns]
        missing = [c for c in REQUIRED if c not in chunk.columns]
        if missing:
            sys.exit(f"Missing columns {missing}. Columns found: {list(chunk.columns)}")
        chunk["check_date"] = parse_dates(chunk["check_date"])
        chunks.append(chunk[chunk["check_date"] >= START_DATE])
    df = pd.concat(chunks, ignore_index=True)
    df["amount"] = pd.to_numeric(df["amount"].str.replace(r"[$,]", "", regex=True), errors="coerce")
    df = df.dropna(subset=["amount", "vendor_name"])
    dropped = int((df["amount"] <= 0).sum())
    print(f"Dropped {dropped:,} zero or negative adjustments")
    df = df[df["amount"] > 0].copy()
    df["vendor_name"] = df["vendor_name"].str.replace("&amp;", "&", case=False, regex=False)
    df["department_name"] = df["department_name"].fillna("NOT RECORDED")
    df["contract_number"] = df["contract_number"].fillna("")
    return df


def remove_listed_twice(df):
    """The open dataset sometimes lists the same payment line twice: same voucher number, date,
    amount and contract, once WITH a department and once WITHOUT. Those copies always come in
    matching pairs, so the copies without a department are removed.
    Identical lines with no other difference are KEPT: they are usually one large payment split
    into several lines (e.g. several $99,000,000 pension lines under one voucher).
    Vouchers labeled "Multiple" or blank are left alone."""
    df = df.copy()
    df["voucher_number"] = df["voucher_number"].fillna("").str.strip()
    key = ["voucher_number", "check_date", "amount", "contract_number"]
    checkable = ~df["voucher_number"].str.upper().isin(["", "MULTIPLE"])
    has_dept = df["department_name"] != "NOT RECORDED"
    group_has_dept = has_dept.groupby([df[k] for k in key]).transform("any")
    dup = checkable & ~has_dept & group_has_dept
    return df[~dup], df[dup]


def normalize(name):
    """Name cleaning, part 1 (simple rules): uppercase, remove punctuation, legal suffixes,
    and location codes like 01/02 (e.g. "UNIVERSITY OF CHICAGO 02" -> "UNIVERSITY OF CHICAGO")."""
    n = name.upper().replace("&", " AND ")
    n = re.sub(r"(?<=[A-Z])0\d\b", " ", n)   # "BANK01" -> "BANK"
    n = re.sub(r"[^A-Z0-9 ]", " ", n)       # remove punctuation
    n = re.sub(SUFFIXES, " ", n)             # remove legal suffixes like INC, LLC
    n = re.sub(r"\s0\d\s*$", " ", n)         # trailing location code " 01"
    return re.sub(r"\s+", " ", n).strip()


def classify_payee(raw_name, has_contract, payment_count):
    """Organization vs likely individual. A rule of thumb, not perfect; you can correct it by hand."""
    if has_contract:
        return "Organization"                          # contract payments go to organizations
    raw = str(raw_name).upper()
    tokens = re.findall(r"[A-Z0-9]+", raw)
    if (len(tokens) <= 1 or any(t.isdigit() or t in ORG_WORDS for t in tokens)
            or re.search(r"\bP\.?\s?C\b", raw)):
        return "Organization"
    if ("&" in raw or " AND " in raw) and payment_count >= 5:
        return "Organization"                          # firms like "GOLDMAN & GRANT"
    if "," in raw or len(tokens) <= 5:
        return "Likely individual"                     # e.g. "SMITH, JANE" or "MARIA DE LA CRUZ"
    return "Organization"


def similar(a, b):
    """True if two names are at least MATCH_THRESHOLD similar.
    The two quick checks are cheap upper bounds that skip obvious non-matches fast."""
    sm = SequenceMatcher(None, a, b)
    return (sm.real_quick_ratio() >= MATCH_THRESHOLD
            and sm.quick_ratio() >= MATCH_THRESHOLD
            and sm.ratio() >= MATCH_THRESHOLD)


def build_vendor_map(names_by_spend):
    """Name cleaning, part 2 (fuzzy matching) for ORGANIZATIONS only.
    Names are only compared with others that start with the same 4 characters (keeps it fast).
    Names arrive sorted from highest to lowest spend, so the highest-spend spelling becomes the clean name."""
    rep_of, reps_by_block = {}, {}
    for name in names_by_spend:
        reps = reps_by_block.setdefault(name[:4], [])
        match = next((r for r in reps if similar(name, r)), None)
        if match is None:
            reps.append(name)
            match = name
        rep_of[name] = match
    return rep_of


def keyword_hit(word, name):
    """Short keywords (4 letters or fewer, like GAS or JV) must match a whole word;
    longer ones can match the start of a word (CONSTRUCT matches CONSTRUCTION)."""
    pattern = r"\b" + re.escape(word) + (r"\b" if len(word) <= 4 else "")
    return re.search(pattern, name) is not None


def suggest_category(name, payee_type):
    if payee_type == "Likely individual":
        return "Payments to Individuals"
    for category, words in CATEGORY_KEYWORDS.items():
        if any(keyword_hit(w, name) for w in words):
            return category
    return "Uncategorized"


def main():
    print(f"Reading {INPUT_FILE} ...")
    df = load(INPUT_FILE)
    df, removed = remove_listed_twice(df)
    print("Cleaning vendor names ...")
    df["vendor_norm"] = df["vendor_name"].map(normalize)
    df = df[df["vendor_norm"] != ""].copy()

    # Payee type for each normalized name
    df["is_contract"] = ~df["contract_number"].str.strip().str.upper().isin(["DV", ""])
    norm = (df.groupby("vendor_norm")
              .agg(has_contract=("is_contract", "any"), payment_count=("amount", "size"),
                   spend=("amount", "sum"), raw_names=("vendor_name", lambda s: list(set(s))))
              .sort_values("spend", ascending=False))
    norm["payee_type"] = [
        "Organization" if any(classify_payee(r, hc, pc) == "Organization" for r in raws) else "Likely individual"
        for raws, hc, pc in zip(norm["raw_names"], norm["has_contract"], norm["payment_count"])]

    # Fuzzy-match organizations only (different people can have very similar names)
    org_names = norm.index[norm["payee_type"] == "Organization"]
    vendor_map = build_vendor_map(org_names)
    vendor_map.update({n: n for n in norm.index[norm["payee_type"] == "Likely individual"]})
    df["vendor_clean"] = df["vendor_norm"].map(vendor_map)
    df["payee_type"] = df["vendor_norm"].map(norm["payee_type"])

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    df = df.sort_values(["check_date", "vendor_clean"]).reset_index(drop=True)
    df.insert(0, "payment_id", df.index + 1)
    out = df[["payment_id", "voucher_number", "check_date", "amount", "department_name",
              "contract_number", "vendor_name", "vendor_clean"]].rename(columns={"vendor_name": "vendor_name_raw"})
    out["check_date"] = out["check_date"].dt.strftime("%Y-%m-%d")
    out.to_csv(os.path.join(OUTPUT_DIR, "payments_clean.csv"), index=False)

    vendors = (df.groupby("vendor_clean")
                 .agg(payee_type=("payee_type", "first"),
                      total_spend=("amount", "sum"), payment_count=("amount", "size"))
                 .sort_values("total_spend", ascending=False).reset_index())
    vendors["total_spend"] = vendors["total_spend"].round(2)
    vendors["suggested_category"] = [suggest_category(n, t)
                                     for n, t in zip(vendors["vendor_clean"], vendors["payee_type"])]
    vendors["final_category"] = vendors["suggested_category"]   # edit this column by hand for the top payees
    vendors.to_csv(os.path.join(OUTPUT_DIR, "vendor_categories.csv"), index=False)

    orgs = df[df["payee_type"] == "Organization"]
    merged = (orgs.groupby("vendor_clean")["vendor_name"]
                  .agg(lambda s: " | ".join(sorted(set(s)))).reset_index(name="raw_names"))
    merged["raw_name_count"] = merged["raw_names"].str.count(r"\|") + 1
    merged = merged[merged["raw_name_count"] > 1].sort_values("raw_name_count", ascending=False)
    merged.to_csv(os.path.join(OUTPUT_DIR, "merged_names_review.csv"), index=False)
    removed.to_csv(os.path.join(OUTPUT_DIR, "removed_duplicate_rows.csv"), index=False)

    top100_share = vendors["total_spend"].head(100).sum() / vendors["total_spend"].sum()
    dept_share = (df["department_name"] != "NOT RECORDED").mean()
    indiv = vendors["payee_type"].eq("Likely individual")
    print()
    print("===== WRITE THESE NUMBERS DOWN =====")
    print(f"Rows listed twice in the dataset (removed): {len(removed):,}  (${removed['amount'].sum():,.2f})"
          "  -> see output/removed_duplicate_rows.csv")
    print(f"Payments kept:        {len(df):,}  ({df['check_date'].min():%m/%d/%Y} to {df['check_date'].max():%m/%d/%Y})")
    print(f"Total spend:          ${df['amount'].sum():,.2f}")
    print(f"Raw payee names:      {df['vendor_name'].nunique():,}")
    print(f"Clean payees:         {df['vendor_clean'].nunique():,}")
    print(f"Organizations with merged spellings: {len(merged):,}  -> check output/merged_names_review.csv")
    print(f"Top 100 payees' share of spend: {top100_share:.1%}")
    print(f"Payments with a department recorded: {dept_share:.1%}")
    print(f"Likely individual payees: {indiv.sum():,} ({vendors.loc[indiv, 'total_spend'].sum() / vendors['total_spend'].sum():.1%} of spend)")
    print(f"Files written to the {OUTPUT_DIR}/ folder.")


if __name__ == "__main__":
    main()
