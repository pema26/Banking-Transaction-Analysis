from pathlib import Path

from flask import Flask, render_template
from psycopg import OperationalError
from psycopg.errors import UndefinedTable
from psycopg.rows import dict_row

from db import connect


app = Flask(__name__)
RECURRING_SQL = (Path(__file__).with_name("sql") / "recurring.sql").read_text(encoding="utf-8")


@app.template_filter("gbp")
def format_money(amount):
    if amount < 0:
        return f"-£{-amount:,.2f}"
    return f"£{amount:,.2f}"


@app.get("/")
def dashboard():
    dataset = None
    months = []
    recurring = []
    try:
        with connect() as connection, connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("SELECT id, name FROM datasets ORDER BY name LIMIT 1")
            dataset = cursor.fetchone()
            if dataset is not None:
                cursor.execute("""
                    SELECT date_trunc('month', booked_on)::date AS month,
                           sum(credit) AS incoming, sum(debit) AS outgoing,
                           max(booked_on) AS last_date
                    FROM transactions
                    WHERE dataset_id = %s
                    GROUP BY month
                    ORDER BY month
                """, (dataset["id"],))
                months = cursor.fetchall()
                if months:
                    # Use the statement's last date so older statements still work.
                    params = {"dataset_id": dataset["id"], "as_of": months[-1]["last_date"]}
                    cursor.execute(RECURRING_SQL, params)
                    recurring = cursor.fetchall()
    except UndefinedTable:
        # The importer creates the tables on the first import.
        dataset = None
    except (OperationalError, ValueError):
        return render_template(
            "dashboard.html", error="Check DATABASE_URL and make sure PostgreSQL is running."
        ), 503

    return render_template(
        "dashboard.html", dataset=dataset, months=months, recurring=recurring,
    )


if __name__ == "__main__":
    app.run()
