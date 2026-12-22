import os
from pathlib import Path

import psycopg


def connect():
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise ValueError("Set DATABASE_URL before importing into PostgreSQL")
    return psycopg.connect(url, connect_timeout=5)


def ensure_schema(connection):
    schema = Path(__file__).with_name("sql") / "schema.sql"
    # Two requests can otherwise both try to create the same tables.
    connection.execute("SELECT pg_advisory_xact_lock(hashtext('payment_review_schema'))")
    connection.execute(schema.read_text(encoding="utf-8"))
    connection.commit()


def normalise_labels(kind, category):
    return kind.strip().upper() or "UNKNOWN", category.strip() or "Uncategorised"


def save_transactions(dataset, transactions):
    dataset = dataset.strip()
    if not 1 <= len(dataset) <= 80:
        raise ValueError("dataset name must be between 1 and 80 characters")

    with connect() as connection:
        ensure_schema(connection)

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
            number, day, kind, description, debit, credit, balance, category = row
            # Older imports may have kept spaces or blank labels in these fields.
            kind, category = normalise_labels(kind, category)
            existing[number] = (day, kind, description, debit, credit, balance, category)

        new_rows = []
        for transaction in transactions:
            number = transaction["number"]
            kind, category = normalise_labels(transaction["kind"], transaction["category"])
            values = (
                transaction["booked_on"], kind, transaction["description"],
                transaction["debit"], transaction["credit"], transaction["balance"], category,
            )
            if number in existing:
                if existing[number] != values:
                    raise ValueError(f"Transaction {number} already exists with different values")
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


def reviews_table_exists(cursor):
    cursor.execute("SELECT to_regclass('payment_reviews') IS NOT NULL AS ready")
    return cursor.fetchone()["ready"]


def read_reviews(cursor, dataset_id):
    if not reviews_table_exists(cursor):
        return {}

    cursor.execute("""
        SELECT merchant_key, kind, status FROM payment_reviews WHERE dataset_id = %s
    """, (dataset_id,))
    reviews = {}
    for row in cursor:
        reviews[(row["merchant_key"], row["kind"])] = row["status"]
    return reviews


def save_review(connection, cursor, dataset_id, payment, status):
    # Accounts imported before reviews were added can keep their existing data.
    if not reviews_table_exists(cursor):
        ensure_schema(connection)

    key = (dataset_id, payment["merchant_key"], payment["kind"])
    if status == "pending":
        cursor.execute("""
            DELETE FROM payment_reviews WHERE dataset_id = %s AND merchant_key = %s AND kind = %s
        """, key)
    else:
        cursor.execute("""
            INSERT INTO payment_reviews (dataset_id, merchant_key, kind, status)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (dataset_id, merchant_key, kind)
            DO UPDATE SET status = EXCLUDED.status
        """, (*key, status))
