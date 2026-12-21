import argparse
import csv
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zipfile import BadZipFile

import psycopg
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from db import save_transactions


MONEYDATA_SHEET = "Anonymized Original with Catego"
MONEYDATA_COLUMNS = (
    "Transaction Number", "Transaction Date", "Transaction Type",
    "Transaction Description", "Debit Amount", "Credit Amount", "Balance", "Category",
)


def read_amount(row, column, default=None):
    value = row[column].strip()
    if value == "":
        return default

    try:
        amount = Decimal(value)
    except InvalidOperation as error:
        raise ValueError(f"{column} must be a valid amount") from error
    if not amount.is_finite() or not -10**12 < amount < 10**12:
        raise ValueError(f"{column} is outside the supported range")
    if amount != amount.quantize(Decimal("0.01")):
        raise ValueError(f"{column} must be in whole pennies")
    return amount


def read_transaction(row):
    if None in row or None in row.values():
        raise ValueError("the row has the wrong number of columns")

    number = int(row["Transaction Number"])
    if not 1 <= number <= 2_147_483_647:
        raise ValueError("transaction number must fit in a positive PostgreSQL integer")

    description = row["Transaction Description"].strip()
    if not description:
        raise ValueError("transaction description is empty")

    # In a statement, an empty debit or credit means no money moved that way.
    zero = Decimal("0.00")
    debit = read_amount(row, "Debit Amount", zero)
    credit = read_amount(row, "Credit Amount", zero)
    if debit < zero or credit < zero:
        raise ValueError("debit and credit cannot be negative")
    if (debit > zero) == (credit > zero):
        raise ValueError("enter exactly one positive debit or credit")

    return {
        "number": number,
        "booked_on": date.fromisoformat(row["Transaction Date"].strip()),
        "kind": row["Transaction Type"],
        "description": description,
        "debit": debit,
        "credit": credit,
        "balance": read_amount(row, "Balance"),
        "category": row["Category"],
    }


def read_transactions(path):
    if path.suffix.lower() == ".xlsx":
        return read_moneydata(path)

    transactions = []
    seen_numbers = set()

    with path.open(encoding="utf-8-sig", newline="") as statement:
        reader = csv.DictReader(statement, strict=True)
        try:
            header = reader.fieldnames or []
            # DictReader would overwrite values from columns with the same name.
            if len(header) != len(set(header)):
                raise ValueError("column names must be unique")

            for row in reader:
                transaction = read_transaction(row)
                number = transaction["number"]
                if number in seen_numbers:
                    raise ValueError(f"transaction number {number} appears twice")
                seen_numbers.add(number)
                transactions.append(transaction)
        except KeyError as error:
            raise ValueError(f"CSV line {reader.line_num}: missing column {error}") from error
        except (ValueError, csv.Error) as error:
            raise ValueError(f"CSV line {reader.line_num}: {error}") from error

    if not transactions:
        raise ValueError("the statement contains no transactions")
    return transactions


def moneydata_date(value):
    if isinstance(value, date):
        # This workbook swaps the day and month in Excel date cells.
        return date(value.year, value.day, value.month)
    return datetime.strptime(str(value).strip(), "%d/%m/%Y").date()


def read_moneydata(path):
    transactions = []
    seen_numbers = set()
    previous_date = None

    with closing(load_workbook(path, read_only=True, data_only=True)) as workbook:
        if MONEYDATA_SHEET not in workbook.sheetnames:
            raise ValueError("Excel import expects the original MoneyData worksheet")
        rows = iter(workbook[MONEYDATA_SHEET].values)
        header = next(rows, ())
        if header[:len(MONEYDATA_COLUMNS)] != MONEYDATA_COLUMNS:
            raise ValueError("MoneyData column names do not match the original workbook")

        for line, values in enumerate(rows, start=2):
            values = values[:len(MONEYDATA_COLUMNS)]
            if all(value is None or value == "" for value in values):
                continue

            row = {}
            for column, value in zip(MONEYDATA_COLUMNS, values):
                row[column] = "" if value is None else str(value)
            try:
                row["Transaction Date"] = moneydata_date(values[1]).isoformat()
                row["Transaction Type"] = row["Transaction Type"].strip().upper() or "UNKNOWN"
                row["Category"] = row["Category"].strip() or "Uncategorised"
                transaction = read_transaction(row)
                number = transaction["number"]
                booked_on = transaction["booked_on"]
                if number in seen_numbers:
                    raise ValueError(f"transaction number {number} appears twice")
                if previous_date is not None and booked_on > previous_date:
                    raise ValueError("expected newest-first dates after correcting Excel cells")
            except (IndexError, KeyError, ValueError) as error:
                raise ValueError(f"Workbook row {line}: {error}") from error

            transactions.append(transaction)
            seen_numbers.add(number)
            previous_date = booked_on

    if not transactions:
        raise ValueError("the workbook contains no transactions")
    return transactions


def main():
    sample = Path(__file__).with_name("data") / "sample.csv"
    parser = argparse.ArgumentParser(description="Read a statement CSV or the MoneyData workbook.")
    parser.add_argument("path", nargs="?", type=Path, default=sample)
    parser.add_argument("--dataset", help="Save the statement under this account name.")
    args = parser.parse_args()

    try:
        transactions = read_transactions(args.path)
        # Without --dataset, read the CSV without saving it.
        if args.dataset is None:
            print(f"Read {len(transactions)} transactions.")
            return

        added = save_transactions(args.dataset, transactions)
    except (OSError, ValueError, BadZipFile, InvalidFileException, psycopg.Error) as error:
        parser.exit(1, f"Import failed: {error}\n")

    print(f"Added {added} transactions. Skipped {len(transactions) - added} already present.")


if __name__ == "__main__":
    main()
