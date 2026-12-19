import argparse
import csv
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

import psycopg

from db import save_transactions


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


def main():
    sample = Path(__file__).with_name("data") / "sample.csv"
    parser = argparse.ArgumentParser(description="Read a bank statement CSV.")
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
    except (OSError, ValueError, psycopg.Error) as error:
        parser.exit(1, f"Import failed: {error}\n")

    print(f"Added {added} transactions. Skipped {len(transactions) - added} already present.")


if __name__ == "__main__":
    main()
