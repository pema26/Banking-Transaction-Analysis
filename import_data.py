import argparse
import csv
from datetime import date
from decimal import Decimal
from pathlib import Path


def read_amount(value, default=None):
    if value.strip() == "":
        return default
    return Decimal(value)


def read_transactions(path):
    transactions = []
    zero = Decimal("0.00")

    with path.open(encoding="utf-8-sig", newline="") as statement:
        for row in csv.DictReader(statement):
            # In a statement, an empty debit or credit means no money moved that way.
            transaction = {
                "number": int(row["Transaction Number"]),
                "booked_on": date.fromisoformat(row["Transaction Date"]),
                "kind": row["Transaction Type"],
                "description": row["Transaction Description"],
                "debit": read_amount(row["Debit Amount"], zero),
                "credit": read_amount(row["Credit Amount"], zero),
                "balance": read_amount(row["Balance"]),
                "category": row["Category"],
            }
            transactions.append(transaction)

    return transactions


def main():
    sample = Path(__file__).with_name("data") / "sample.csv"
    parser = argparse.ArgumentParser(description="Read a bank statement CSV.")
    parser.add_argument("path", nargs="?", type=Path, default=sample)
    args = parser.parse_args()

    transactions = read_transactions(args.path)
    print(f"Read {len(transactions)} transactions.")


if __name__ == "__main__":
    main()
