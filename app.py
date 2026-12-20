from datetime import date
from pathlib import Path

from flask import Flask, abort, render_template, request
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


def select_dataset(datasets, selected_id):
    for dataset in datasets:
        if str(dataset["id"]) == selected_id:
            return dataset
    abort(404)


@app.get("/")
def dashboard():
    months = []
    recurring = []
    try:
        with connect() as connection, connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("SELECT id, name FROM datasets ORDER BY name")
            datasets = cursor.fetchall()
            if not datasets:
                return render_template("dashboard.html", datasets=[])

            selected_id = request.args.get("dataset", str(datasets[0]["id"]))
            dataset = select_dataset(datasets, selected_id)
            cursor.execute("""
                SELECT DISTINCT extract(year FROM booked_on)::int AS year
                FROM transactions
                WHERE dataset_id = %s
                ORDER BY year DESC
            """, (dataset["id"],))
            years = []
            for row in cursor:
                years.append(row["year"])

            year = request.args.get("year", type=int)
            if years and year not in years:
                year = years[0]
            if years:
                cursor.execute("""
                    SELECT date_trunc('month', booked_on)::date AS month,
                           sum(credit) AS incoming, sum(debit) AS outgoing,
                           max(booked_on) AS last_date
                    FROM transactions
                    WHERE dataset_id = %s AND booked_on BETWEEN %s AND %s
                    GROUP BY month
                    ORDER BY month
                """, (dataset["id"], date(year, 1, 1), date(year, 12, 31)))
                months = cursor.fetchall()
                if months:
                    # Earlier years can supply the first payments in a match.
                    params = {"dataset_id": dataset["id"], "as_of": months[-1]["last_date"]}
                    cursor.execute(RECURRING_SQL, params)
                    recurring = cursor.fetchall()
    except UndefinedTable:
        # The importer creates the tables on the first import.
        return render_template("dashboard.html", datasets=[])
    except (OperationalError, ValueError):
        return render_template(
            "dashboard.html", error="Check DATABASE_URL and make sure PostgreSQL is running."
        ), 503

    return render_template(
        "dashboard.html", datasets=datasets, dataset=dataset, years=years,
        year=year, months=months, recurring=recurring,
    )


if __name__ == "__main__":
    app.run()
