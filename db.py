import os
from pathlib import Path

import psycopg


def connect():
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise ValueError("Set DATABASE_URL before importing into PostgreSQL.")
    return psycopg.connect(url, connect_timeout=5)


def save_transactions(dataset, transactions):
    dataset = dataset.strip()
    if not 1 <= len(dataset) <= 80:
        raise ValueError("dataset name must be between 1 and 80 characters")

    schema = Path(__file__).with_name("sql") / "schema.sql"
    with connect() as connection:
        # Two first imports can otherwise both try to create the same tables.
        connection.execute("SELECT pg_advisory_xact_lock(hashtext('payment_review_schema'))")
        connection.execute(schema.read_text(encoding="utf-8"))
        connection.commit()

        connection.execute(
            "INSERT INTO datasets (name) VALUES (%s) ON CONFLICT (name) DO NOTHING",
            (dataset,),
        )
        # Lock this account until the duplicate check and insert are both finished.
        row = connection.execute(
            "SELECT id FROM datasets WHERE name = %s FOR UPDATE", (dataset,),
        ).fetchone()
        dataset_id = row[0]

        existing = {}
        for row in connection.execute("""
            SELECT transaction_number, booked_on, kind, description, debit, credit, balance, category
            FROM transactions WHERE dataset_id = %s
        """, (dataset_id,)):
            existing[row[0]] = row[1:]

        new_rows = []
        for transaction in transactions:
            number = transaction["number"]
            values = (
                transaction["booked_on"], transaction["kind"], transaction["description"],
                transaction["debit"], transaction["credit"], transaction["balance"],
                transaction["category"],
            )
            if number in existing:
                if existing[number] != values:
                    raise ValueError(f"Transaction {number} already exists with different values.")
                continue
            new_rows.append((dataset_id, number, *values))

        if new_rows:
            with connection.cursor() as cursor:
                cursor.executemany("""
                    INSERT INTO transactions (
                        dataset_id, transaction_number, booked_on, kind, description,
                        debit, credit, balance, category
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, new_rows)

    return len(new_rows)
