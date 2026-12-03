-- =====================================================================
-- Vendor Spend & Payment Review Analysis  (MySQL 8)
-- Run one statement at a time in MySQL Workbench (click inside it, press Cmd+Enter)
-- =====================================================================
CREATE DATABASE IF NOT EXISTS vendor_payments;
USE vendor_payments;

CREATE TABLE payments (
  payment_id      INT PRIMARY KEY,
  voucher_number  VARCHAR(40),
  check_date      DATE,
  amount          DECIMAL(14,2),
  department_name VARCHAR(150),
  contract_number VARCHAR(60),
  vendor_name_raw VARCHAR(255),
  vendor_clean    VARCHAR(255)
);

CREATE TABLE vendor_categories (
  vendor_clean       VARCHAR(255) PRIMARY KEY,
  payee_type         VARCHAR(20),
  total_spend        DECIMAL(16,2),
  payment_count      INT,
  suggested_category VARCHAR(60),
  final_category     VARCHAR(60)
);

-- Categories left out of parts of the analysis. Edit this list if you add or rename categories.
--   'Not negotiable'   = spend procurement can't negotiate (pensions, tax transfers, debt payments, individuals)
--   'Unknown category' = not categorized yet
CREATE TABLE excluded_categories (category VARCHAR(60) PRIMARY KEY, reason VARCHAR(30));
INSERT INTO excluded_categories VALUES
  ('Pensions & Retirement Funds', 'Not negotiable'),
  ('Government & Tax Transfers',  'Not negotiable'),
  ('Financial & Debt Service',    'Not negotiable'),
  ('Payments to Individuals',     'Not negotiable'),
  ('Legal Settlements',           'Not negotiable'),
  ('Grants & Community Programs', 'Not negotiable'),
  ('Airline & Concession Agreements', 'Not negotiable'),
  ('Uncategorized',               'Unknown category');

-- ---------------------------------------------------------------------
-- Load the CSVs
-- 1) Turn on local file loading first (see HOW_TO_RUN.md, step 7)
-- 2) Replace YOUR_NAME below with your Mac username (or paste the full path:
--    in Finder, right-click the file, hold Option, choose "Copy ... as Pathname")
-- ---------------------------------------------------------------------
SET GLOBAL local_infile = 1;

LOAD DATA LOCAL INFILE '/Users/auroraprela/Downloads/vendor-spend-analysis/output/payments_clean.csv'
INTO TABLE payments
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 LINES;

LOAD DATA LOCAL INFILE '/Users/auroraprela/Downloads/vendor-spend-analysis/output/vendor_categories.csv'
INTO TABLE vendor_categories
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 LINES;

-- Excel can add hidden line-ending characters when you re-save a CSV. This removes them.
SET SQL_SAFE_UPDATES = 0;
UPDATE vendor_categories
SET final_category = TRIM(REPLACE(final_category, '\r', '')),
    payee_type     = TRIM(payee_type);
SET SQL_SAFE_UPDATES = 1;

-- Quick check: row counts should match what clean_vendors.py printed
SELECT (SELECT COUNT(*) FROM payments) AS payments_loaded,
       (SELECT COUNT(*) FROM vendor_categories) AS payees_loaded;

CREATE INDEX idx_vendor_amount ON payments (vendor_clean, amount);

-- ---------------------------------------------------------------------
-- Q1. Overview
-- ---------------------------------------------------------------------
SELECT COUNT(*)                     AS payments,
       SUM(amount)                  AS total_spend,
       COUNT(DISTINCT vendor_clean) AS payees,
       MIN(check_date)              AS first_date,
       MAX(check_date)              AS last_date
FROM payments;

-- Q1b. Data quality: contract payments vs direct vouchers ("DV"),
--      and how often a department is recorded
SELECT CASE WHEN contract_number = 'DV' THEN 'Direct voucher' ELSE 'Contract payment' END AS payment_type,
       COUNT(*)                                          AS payments,
       SUM(amount)                                       AS spend,
       ROUND(AVG(department_name <> 'NOT RECORDED'), 3)  AS share_with_department
FROM payments
GROUP BY payment_type;

-- Q1c. Organizations vs likely individuals
SELECT c.payee_type,
       COUNT(DISTINCT p.vendor_clean) AS payees,
       COUNT(*)                       AS payments,
       SUM(p.amount)                  AS spend
FROM payments p
JOIN vendor_categories c ON p.vendor_clean = c.vendor_clean
GROUP BY c.payee_type;

-- ---------------------------------------------------------------------
-- Q2. Pareto: how many payees receive 80% of all spend?
-- ---------------------------------------------------------------------
WITH v AS (
  SELECT vendor_clean, SUM(amount) AS spend
  FROM payments
  GROUP BY vendor_clean
),
ranked AS (
  SELECT vendor_clean, spend,
         ROW_NUMBER() OVER (ORDER BY spend DESC) AS vendor_rank,
         SUM(spend) OVER (ORDER BY spend DESC ROWS UNBOUNDED PRECEDING)
           / SUM(spend) OVER ()                  AS cumulative_share
  FROM v
)
SELECT MIN(vendor_rank)                                      AS payees_for_80_pct,
       (SELECT COUNT(*) FROM v)                              AS total_payees,
       ROUND(100 * MIN(vendor_rank) / (SELECT COUNT(*) FROM v), 1) AS pct_of_payees
FROM ranked
WHERE cumulative_share >= 0.80;

-- Q2b. Full Pareto table for the dashboard's Pareto chart (export as pareto.csv).
--      Set Workbench's row limit to "Don't Limit" first.
--      No names are included - the chart only needs rank and cumulative share.
WITH v AS (
  SELECT vendor_clean, SUM(amount) AS spend
  FROM payments
  GROUP BY vendor_clean
)
SELECT ROW_NUMBER() OVER (ORDER BY spend DESC)     AS vendor_rank,
       spend,
       SUM(spend) OVER (ORDER BY spend DESC ROWS UNBOUNDED PRECEDING)
         / SUM(spend) OVER ()                      AS cumulative_share
FROM v
ORDER BY vendor_rank;

-- Q2c. Same Pareto, but only "addressable" vendor spend:
--      organizations in categories procurement can actually negotiate
WITH v AS (
  SELECT p.vendor_clean, SUM(p.amount) AS spend
  FROM payments p
  JOIN vendor_categories c ON p.vendor_clean = c.vendor_clean
  WHERE c.payee_type = 'Organization'
    AND c.final_category NOT IN (SELECT category FROM excluded_categories)
  GROUP BY p.vendor_clean
),
ranked AS (
  SELECT vendor_clean, spend,
         ROW_NUMBER() OVER (ORDER BY spend DESC) AS vendor_rank,
         SUM(spend) OVER (ORDER BY spend DESC ROWS UNBOUNDED PRECEDING)
           / SUM(spend) OVER ()                  AS cumulative_share
  FROM v
)
SELECT MIN(vendor_rank)                                      AS vendors_for_80_pct,
       (SELECT COUNT(*) FROM v)                              AS addressable_vendors,
       (SELECT SUM(spend) FROM v)                            AS addressable_spend,
       ROUND(100 * MIN(vendor_rank) / (SELECT COUNT(*) FROM v), 1) AS pct_of_vendors
FROM ranked
WHERE cumulative_share >= 0.80;

-- ---------------------------------------------------------------------
-- Q3. Spend by category: number of payees and how concentrated each category is
-- ---------------------------------------------------------------------
WITH cv AS (
  SELECT COALESCE(c.final_category, 'Uncategorized') AS category,
         p.vendor_clean,
         SUM(p.amount) AS spend
  FROM payments p
  LEFT JOIN vendor_categories c ON p.vendor_clean = c.vendor_clean
  GROUP BY COALESCE(c.final_category, 'Uncategorized'), p.vendor_clean
)
SELECT category,
       COUNT(*)                         AS payees,
       SUM(spend)                       AS spend,
       ROUND(MAX(spend) / SUM(spend), 3) AS top_payee_share
FROM cv
GROUP BY category
ORDER BY spend DESC;

-- ---------------------------------------------------------------------
-- Q4. Consolidation opportunities: department + category groups buying from 5+ vendors
--     (organizations only, department recorded, addressable categories only)
-- ---------------------------------------------------------------------
WITH dcv AS (
  SELECT p.department_name, c.final_category AS category, p.vendor_clean,
         SUM(p.amount) AS spend
  FROM payments p
  JOIN vendor_categories c ON p.vendor_clean = c.vendor_clean
  WHERE c.payee_type = 'Organization'
    AND p.department_name <> 'NOT RECORDED'
    AND c.final_category NOT IN (SELECT category FROM excluded_categories)
  GROUP BY p.department_name, c.final_category, p.vendor_clean
)
SELECT department_name, category,
       COUNT(*)                          AS vendors,
       SUM(spend)                        AS spend,
       ROUND(MAX(spend) / SUM(spend), 3) AS top_vendor_share,
       SUM(spend) - MAX(spend)           AS spend_outside_top_vendor
FROM dcv
GROUP BY department_name, category
HAVING COUNT(*) >= 5
ORDER BY spend_outside_top_vendor DESC
LIMIT 25;

-- ---------------------------------------------------------------------
-- Q5. Illustrative savings scenario (an ASSUMPTION, not a finding):
--     if consolidation saved 5% on spend not already with each group's top vendor
-- ---------------------------------------------------------------------
SET @savings_rate = 0.05;

WITH dcv AS (
  SELECT p.department_name, c.final_category AS category, p.vendor_clean,
         SUM(p.amount) AS spend
  FROM payments p
  JOIN vendor_categories c ON p.vendor_clean = c.vendor_clean
  WHERE c.payee_type = 'Organization'
    AND p.department_name <> 'NOT RECORDED'
    AND c.final_category NOT IN (SELECT category FROM excluded_categories)
  GROUP BY p.department_name, c.final_category, p.vendor_clean
),
groups_5plus AS (
  SELECT department_name, category, SUM(spend) AS spend, MAX(spend) AS top_vendor_spend
  FROM dcv
  GROUP BY department_name, category
  HAVING COUNT(*) >= 5
)
SELECT COUNT(*)                                                AS consolidation_groups,
       ROUND(SUM(spend - top_vendor_spend), 2)                 AS spend_outside_top_vendor,
       ROUND(SUM(spend - top_vendor_spend) * @savings_rate, 2) AS estimated_savings
FROM groups_5plus;

-- ---------------------------------------------------------------------
-- Q6. Possible duplicate payments, saved as a VIEW so Q6a and Q6b can reuse it.
--     A pair is flagged when ALL of these are true:
--       - same vendor, same amount, paid within 7 days of each other
--       - two DIFFERENT voucher numbers (two separate payments)
--       - amount is $1,000 or more (focus on amounts that matter)
--       - the vendor received that exact amount 3 times or fewer in the whole period
--         (amounts paid more often are usually scheduled charges like rent or rental rates)
--       - organization in a category procurement deals with (scheduled transfers like
--         pensions, tax and debt payments repeat the same amounts by design)
--     Flagged pairs are FOR REVIEW - they can be legitimate.
-- ---------------------------------------------------------------------
-- Helper table: how many times each vendor received each exact amount
CREATE TABLE vendor_amount_counts AS
SELECT vendor_clean, amount, COUNT(*) AS times_paid
FROM payments
GROUP BY vendor_clean, amount;

ALTER TABLE vendor_amount_counts ADD PRIMARY KEY (vendor_clean, amount);

CREATE VIEW flagged_pairs AS
SELECT a.vendor_clean,
       a.amount,
       ac.times_paid,
       a.voucher_number AS voucher_1, a.check_date AS date_1,
       b.voucher_number AS voucher_2, b.check_date AS date_2,
       a.contract_number,
       DATEDIFF(b.check_date, a.check_date) AS days_apart
FROM payments a
JOIN payments b
  ON  a.vendor_clean   = b.vendor_clean
  AND a.amount         = b.amount
  AND a.payment_id     < b.payment_id
  AND a.voucher_number <> b.voucher_number
  AND b.check_date BETWEEN a.check_date AND a.check_date + INTERVAL 7 DAY
JOIN vendor_categories c
  ON a.vendor_clean = c.vendor_clean
JOIN vendor_amount_counts ac
  ON ac.vendor_clean = a.vendor_clean AND ac.amount = a.amount
WHERE a.amount >= 1000
  AND ac.times_paid <= 3
  AND c.payee_type = 'Organization'
  AND c.final_category NOT IN (SELECT category FROM excluded_categories WHERE reason = 'Not negotiable')
  AND a.voucher_number NOT IN ('Multiple', '')
  AND b.voucher_number NOT IN ('Multiple', '');

-- Q6a. The full review list, biggest first (for YOUR review - keep it private)
SELECT *
FROM flagged_pairs
ORDER BY amount DESC;

-- Q6c. Top 25 for the dashboard and GitHub (export as duplicates_top25.csv).
--      Check every vendor name first - if one is a person's name, change their
--      payee_type to 'Likely individual' (see HOW_TO_RUN.md step 6c) and rerun.
SELECT *
FROM flagged_pairs
ORDER BY amount DESC
LIMIT 25;

-- Q6b. Summary of the flagged pairs
SELECT COUNT(*)                     AS flagged_pairs,
       COUNT(DISTINCT vendor_clean) AS vendors,
       SUM(amount)                  AS dollars_flagged
FROM flagged_pairs;

-- ---------------------------------------------------------------------
-- Q7. Monthly spend trend (for the dashboard)
-- ---------------------------------------------------------------------
SELECT DATE_FORMAT(check_date, '%Y-%m') AS month,
       SUM(amount)                      AS spend,
       COUNT(*)                         AS payments
FROM payments
GROUP BY DATE_FORMAT(check_date, '%Y-%m')
ORDER BY month;

-- ---------------------------------------------------------------------
-- Q8. Public vendor list for GitHub: the top 100 organizations you reviewed by hand
--     (export as vendor_categories_public.csv)
-- ---------------------------------------------------------------------
SELECT vendor_clean, total_spend, payment_count, final_category
FROM vendor_categories
WHERE payee_type = 'Organization'
ORDER BY total_spend DESC
LIMIT 100;
