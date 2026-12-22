import secrets
from datetime import date
from pathlib import Path

from flask import Flask, abort, redirect, render_template, request, session, url_for
from psycopg import Error
from psycopg.errors import UndefinedTable
from psycopg.rows import dict_row

from db import connect, read_reviews, save_review


app = Flask(__name__)
app.secret_key = secrets.token_hex(32)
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


def read_recurring(cursor, dataset_id, as_of):
    cursor.execute(RECURRING_SQL, {"dataset_id": dataset_id, "as_of": as_of})
    return cursor.fetchall()


@app.get("/")
def dashboard():
    months = []
    categories = []
    recurring = []
    reviews = {}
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
                period = (dataset["id"], date(year, 1, 1), date(year, 12, 31))
                cursor.execute("""
                    SELECT date_trunc('month', booked_on)::date AS month,
                           count(*) AS count, sum(credit) AS incoming, sum(debit) AS outgoing,
                           max(booked_on) AS last_date
                    FROM transactions
                    WHERE dataset_id = %s AND booked_on BETWEEN %s AND %s
                    GROUP BY month
                    ORDER BY month
                """, period)
                months = cursor.fetchall()
                if months:
                    cursor.execute("""
                        SELECT coalesce(nullif(regexp_replace(category,
                                   '^[[:space:]]+|[[:space:]]+$', '', 'g'), ''), 'Uncategorised')
                                   AS category_label,
                               sum(debit) AS outgoing
                        FROM transactions
                        WHERE dataset_id = %s AND booked_on BETWEEN %s AND %s AND debit > 0
                        GROUP BY category_label
                        ORDER BY outgoing DESC, category_label
                    """, period)
                    categories = cursor.fetchall()
                    # Earlier years can supply the first payments in a match.
                    recurring = read_recurring(cursor, dataset["id"], months[-1]["last_date"])
                    if recurring:
                        reviews = read_reviews(cursor, dataset["id"])
    except UndefinedTable:
        # The importer creates the tables on the first import.
        return render_template("dashboard.html", datasets=[])

    incoming = outgoing = count = peak = 0
    for month in months:
        incoming += month["incoming"]
        outgoing += month["outgoing"]
        count += month["count"]
        peak = max(peak, month["outgoing"])

    # The highest month sets the scale for the spending bars.
    for month in months:
        month["bar_width"] = round(100 * month["outgoing"] / peak, 1) if peak else 0

    if recurring and "review_token" not in session:
        session["review_token"] = secrets.token_urlsafe(24)
    return render_template(
        "dashboard.html", datasets=datasets, dataset=dataset, years=years,
        year=year, months=months, categories=categories, recurring=recurring, reviews=reviews,
        incoming=incoming, outgoing=outgoing, count=count,
    )


@app.post("/review")
def review_payment():
    token = session.get("review_token")
    submitted = request.form.get("review_token", "")
    if not token or not secrets.compare_digest(token.encode(), submitted.encode()):
        abort(400)

    dataset_id = request.form.get("dataset", type=int)
    year = request.form.get("year", type=int)
    number = request.form.get("transaction_number", type=int)
    status = request.form.get("status")
    if not dataset_id or not number or year is None or not 1 <= year <= 9999:
        abort(400)
    if status not in ("confirmed", "dismissed", "pending"):
        abort(400)

    try:
        with connect() as connection, connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("""
                SELECT max(booked_on) AS last_date
                FROM transactions
                WHERE dataset_id = %s AND booked_on BETWEEN %s AND %s
            """, (dataset_id, date(year, 1, 1), date(year, 12, 31)))
            as_of = cursor.fetchone()["last_date"]
            if as_of is None:
                abort(404)

            # Check the suggestion against the selected statement before saving.
            for payment in read_recurring(cursor, dataset_id, as_of):
                if payment["transaction_number"] == number:
                    save_review(connection, cursor, dataset_id, payment, status)
                    break
            else:
                abort(404)
    except UndefinedTable:
        abort(404)

    return redirect(url_for("dashboard", dataset=dataset_id, year=year, _anchor="recurring"), code=303)


@app.errorhandler(Error)
@app.errorhandler(ValueError)
def database_error(error):
    app.logger.error("Database request failed: %s", error)
    return render_template(
        "dashboard.html", error="Check DATABASE_URL and make sure PostgreSQL is running "
        "and your database user has access."
    ), 503


if __name__ == "__main__":
    app.run()
