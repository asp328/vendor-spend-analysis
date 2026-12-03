# Vendor Spend & Payment Review Analysis: City of Chicago

Analysis of 214,287 City of Chicago payments ($19.8 billion) from January 2025 to November 2026 to find where spending is concentrated, where departments buy the same category from many suppliers, and which payments deserve a second look.

**Tools:** Python (pandas), MySQL
**Next:** Tableau dashboard (in progress)

## Objective
Procurement, accounts payable, and audit teams need clean payment data to answer three questions: who gets the money, where could purchasing be consolidated, and which payments might be duplicates. I used the City of Chicago's public payment data to answer those questions the way a finance team would, starting with checking whether the data itself could be trusted.

## Data
- **Source:** City of Chicago "Payments" open dataset (data.cityofchicago.org)
- **Scope:** 214,287 payments totaling $19,800,076,416.64, January 2, 2025 to November 30, 2026. Earlier years are mostly yearly summaries rather than individual payments, so they were excluded.

### Data quality issues found and handled
- **Payments listed twice:** 5,717 rows ($613.2M) were the same payment line listed twice in the dataset: same voucher, date, amount and contract, once with a department and once without, sometimes under a different spelling or an alternate vendor name. The extra copies were removed. Without this step, total spend would have been overstated by 3.0%.
- **Split payments kept:** identical repeated lines were *not* removed, because they're usually one large payment split across several lines (for example, several $99,000,000 pension lines under one voucher). After the fix, kept plus removed amounts still matched the raw total to the cent.
- **Vendor name variants:** spelling variants were merged for 180 organizations (25,955 raw payee names → 25,719), including punctuation, location codes (e.g. "UNIVERSITY OF CHICAGO 01/02/03") and typos.
- **Missing departments:** a department is recorded for only 47.3% of payments: 79.9% of contract payments and none of the direct vouchers.
- **Payments to individuals:** refunds, settlements and reimbursements to 18,474 private individuals ($52.2M, 0.3% of spend) are kept in totals, but individuals' names are left out of all published files.

## Method
1. **Cleaning (Python):** kept individual payments from 2025 on, dropped 416 zero/negative adjustments, removed rows listed twice, and classified payees as organizations or likely individuals.
2. **Vendor name standardization (Python):** removed punctuation, legal suffixes and location codes, then grouped near-identical organization names with fuzzy matching (similarity ≥ 0.92). The top 20 merged groups were checked by hand.
3. **Categorization:** keyword rules, then a manual review of the top 100 payees (75.1% of spend), which corrected 47 categories and 15 payee types. Pensions, tax and government transfers, debt service, legal settlements, grants and airline/concession agreements were marked as spend procurement can't negotiate.
4. **Spend concentration (SQL window functions):** Pareto analysis for all payees and for addressable vendor spend only.
5. **Consolidation analysis (SQL):** department + category groups buying from 5 or more vendors.
6. **Duplicate payment review (SQL view):** two different vouchers to the same vendor for the same amount (≥ $1,000) within 7 days, excluding amounts the vendor receives on a regular schedule (more than 3 times) and scheduled transfers.

## Findings
1. **Concentration:** 142 payees (0.6%) received 80% of all spend, but the top of that list is pension funds, government transfers and banks. Only $7.5B (37.9% of spend) is addressable, and within it **59 vendors (5.4%) received 80%**, which is where a procurement team would focus.
2. **Consolidation:** 23 department-category groups buy from 5+ vendors, with $2.86B spent outside each group's top vendor. The largest groups are construction (Aviation: 31 vendors, $1.52B), but public construction is usually bid project by project, so realistic consolidation opportunities are more likely in services, IT and supplies. An illustrative 5% scenario on the fragmented spend equals about $143M.
3. **Duplicate review:** 1,391 payment pairs ($34.1M) across 425 vendors were flagged for review. The largest is two $4.5M payments to the same vendor under the same contract, seven days apart. These are review leads, not confirmed errors.

## Recommendations
1. **Fix the source data:** remove or label the lines listed twice, and record a department for direct-voucher payments, which make up $9.0B and currently have none.
2. **Focus category strategy** on the 59 vendors that make up 80% of addressable spend, and look for consolidation outside construction, where several departments buy similar services.
3. **Review the largest flagged pairs** against invoices (three-way match), and add a same-vendor/same-amount check before payments are released.

## Limitations
- Categories come from keyword rules plus manual review of the top 100 payees; 16.9% of spend (5,938 small payees) is still uncategorized.
- Organization vs individual is a rule of thumb; it leans toward hiding names when unsure.
- Department-level results only cover payments with a department recorded (47.3%).
- The 5% savings figure is an illustrative scenario, not a measured result.
- Flagged payments may be legitimate (separate invoices, installments). This is a review list, not evidence of error.

## How to reproduce
1. Download the City of Chicago "Payments" CSV and save it as `data/payments_raw.csv`.
2. `pip install -r requirements.txt`, then `python3 clean_vendors.py`
3. Load the files in `output/` into MySQL 8 and run `sql/analysis.sql`.

## Files
| File | What it does |
|---|---|
| `clean_vendors.py` | Filters to individual payments, removes rows listed twice, standardizes vendor names, classifies payees, suggests categories |
| `sql/analysis.sql` | Tables, data load, and analysis queries (Q1–Q8) |
| `sample_data/` | A small fake sample for testing the script |