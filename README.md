# Banking Transaction Analysis

A local dashboard for reviewing monthly cash flow and spotting possible recurring payments in bank statements. It uses Python and Flask for the app, PostgreSQL for storage and queries, and Jinja for the HTML.

Choose an account and year to see monthly totals. Each recurring-payment suggestion shows the three transactions behind it. You can confirm, dismiss, or reset a suggestion and see the saved decision the next time you open the page.

## Run the demo on Windows

Requires Python 3.10 or newer and a running PostgreSQL server. Run the PowerShell commands from the root of this repo.

### 1. Set up PostgreSQL

If you already have a local database and a role that can create its tables, use their connection details. For a new setup, open PostgreSQL's SQL Shell (psql), connect as your PostgreSQL administrator, and run:

```text
CREATE ROLE payment_app LOGIN;
\password payment_app
CREATE DATABASE payment_review OWNER payment_app;
\q
```

When psql prompts for a password, choose one for the new `payment_app` role. The `\q` command exits psql after the database is created.

### 2. Install the project dependencies

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 3. Connect, import, and start Flask

Use the password for `payment_app` when prompted. PowerShell keeps the connection setting for this terminal session.

```powershell
$secret = Read-Host 'Password for payment_app' -AsSecureString
$password = [System.Net.NetworkCredential]::new('', $secret).Password
$encoded = [Uri]::EscapeDataString($password)
$env:DATABASE_URL = "postgresql://payment_app:$($encoded)@127.0.0.1:5432/payment_review"
Remove-Variable secret, password, encoded

.\.venv\Scripts\python.exe import_data.py data/sample.csv --dataset Demo
.\.venv\Scripts\python.exe app.py
```

Open the dashboard and choose **Demo**, then **2024**. The year summary shows £12.50 in, £155.97 out, −£143.47 net, and 7 transactions. The March row shows £12.50 in and £137.99 out. Music Plan shows payments of £8.99, £8.99, and £12.99. Try confirming it, refreshing the page, and resetting it.

The first import creates the tables and adds seven synthetic transactions. Repeating it with the same dataset adds zero. Set `DATABASE_URL` again if you open a new terminal. On macOS or Linux, use `python3 -m venv .venv` and `./.venv/bin/python` for the Python commands, and set `DATABASE_URL` in your shell before running the importer and app.

## Import another statement

Use the column headers from [data/sample.csv](data/sample.csv), UTF-8 encoding, and dates in `YYYY-MM-DD` format. Use pounds with at most two decimal places and leave the empty side of a debit or credit blank. Each row needs a description and a positive transaction number that stays the same when you export the same account again.

```powershell
.\.venv\Scripts\python.exe import_data.py data/my_statement.csv --dataset "Current account"
```

Use a separate dataset name for each account. A transaction number is unique within its account. If an existing number comes back with different values, the entire import is rejected. Run the importer without `--dataset` to validate a file and print its row count. The `data` directory tracks the synthetic sample and the published MoneyData workbook. Other statements in that folder stay local.

### Import the published MoneyData workbook

The [bundled workbook](data/laramee26openBankTransactionData.xlsx) is Robert Laramee's anonymised *Bank Transactions Dataset*, version 1, available under CC BY 4.0. [Mendeley Data record](https://data.mendeley.com/datasets/dnxtg6n4rv/1)

```powershell
.\.venv\Scripts\python.exe import_data.py data/laramee26openBankTransactionData.xlsx --dataset MoneyData
```

In this workbook, Excel date cells have the day and month swapped. The importer corrects those cells and checks that the corrected rows run newest first. Text cells already use day/month/year. The CSV reader handles ISO dates on its own.

| Check | Result |
| --- | --- |
| First import | 6,567 transactions |
| Identical reimport | 0 new transactions |
| Date range | 27 July 2015 to 25 July 2022 |
| Total debits | £511,178.92 |
| Total credits | £503,203.29 |
| Recurring suggestions as of 25 July 2022 | 8 |

## How it works

- The importer reads CSV or MoneyData rows and validates dates, transaction numbers, and amounts with Python's `Decimal`. [import_data.py](import_data.py)
- PostgreSQL stores transaction amounts as `numeric` and saves each import in one transaction. [db.py](db.py)
- The recurring query groups eligible debits by normalised description and payment type. `LAG()` looks back at the two preceding payments. Both gaps must be 25–35 days and the three payments must fall in different months. The latest match must end within 75 days of the selected year's last recorded transaction. [sql/recurring.sql](sql/recurring.sql)
- Flask loads the selected account and year. When you submit a review, Flask checks that the suggestion belongs to that view and redirects back after saving. A review applies to that merchant and payment type across years for the same account. [app.py](app.py)

Similar descriptions can group separate purchases, and an extra payment between two bills can hide a pattern. The dashboard shows the supporting transactions so you can make the decision yourself.

## Run the tests

From a terminal with `DATABASE_URL` set, run:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests check date handling on a small synthetic workbook and verify the published workbook's row count, dates, totals, and reimport. They also check dashboard totals, suggestion order, and saved reviews. The PostgreSQL tests create and remove a temporary schema, so use a role with permission to create schemas. You can run the workbook tests with `DATABASE_URL` unset. The database tests will be skipped.
