import os
import unittest
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import psycopg
from openpyxl import Workbook
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app import app
from db import connect, save_transactions
from import_data import MONEYDATA_COLUMNS, MONEYDATA_SHEET, read_transactions


SAMPLE = Path(__file__).resolve().parents[1] / "data" / "sample.csv"


class WorkbookTests(unittest.TestCase):
    def write_workbook(self, path, dates):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = MONEYDATA_SHEET
        sheet.append(MONEYDATA_COLUMNS)
        for number, value in enumerate(dates, start=1):
            sheet.append((number, value, "DD", "Music Plan", 8.99, None, None, "Bills"))
        workbook.save(path)
        workbook.close()

    def test_date_cells_are_corrected_and_text_dates_keep_their_order(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "sample.xlsx"
            self.write_workbook(path, [datetime(2022, 12, 7), "11/07/2022"])
            first, second = read_transactions(path)
            self.assertEqual(first["booked_on"], date(2022, 7, 12))
            self.assertEqual(second["booked_on"], date(2022, 7, 11))

    def test_bad_date_order_names_the_workbook_row(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "out_of_order.xlsx"
            self.write_workbook(path, ["11/07/2022", datetime(2022, 12, 7)])
            with self.assertRaisesRegex(ValueError, "Workbook row 3"):
                read_transactions(path)


@unittest.skipUnless(os.environ.get("DATABASE_URL"), "Set DATABASE_URL to run PostgreSQL tests")
class PostgreSQLTests(unittest.TestCase):
    def setUp(self):
        url = os.environ["DATABASE_URL"]
        schema = "payment_review_test_" + uuid4().hex
        with psycopg.connect(url) as connection:
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        self.addCleanup(self.drop_schema, url, schema)

        test_url = make_conninfo(url, options=f"-csearch_path={schema}")
        environment = patch.dict(os.environ, {"DATABASE_URL": test_url})
        environment.start()
        self.addCleanup(environment.stop)

    def drop_schema(self, url, schema):
        with psycopg.connect(url) as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))

    def test_conflicting_import_rolls_back_the_batch(self):
        sample = read_transactions(SAMPLE)
        self.assertEqual(save_transactions("Demo", sample), 7)
        new_row = dict(sample[0], number=8)
        conflicting_row = dict(sample[0], description="Changed name")
        with self.assertRaisesRegex(ValueError, "Transaction 1 already exists"):
            save_transactions("Demo", [new_row, conflicting_row])
        with connect() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM transactions").fetchone()[0], 7)

    def test_import_dashboard_and_review(self):
        sample = read_transactions(SAMPLE)
        self.assertEqual(save_transactions("Demo", sample), 7)
        self.assertEqual(save_transactions("Demo", sample), 0)
        self.assertEqual(save_transactions("Other", sample), 7)
        with connect() as connection:
            ids = dict(connection.execute("SELECT name, id FROM datasets"))

        client = app.test_client()
        page = client.get("/", query_string={"dataset": ids["Demo"], "year": 2024})
        self.assertEqual(page.status_code, 200)
        self.assertIn("Music Plan (DD)", page.text)
        self.assertIn("-£125.49", page.text)

        form = {"dataset": ids["Demo"], "year": 2024, "transaction_number": 7, "status": "confirmed"}
        self.assertEqual(client.post("/review", data=form).status_code, 400)
        with client.session_transaction() as session:
            form["review_token"] = session["review_token"]

        result = client.post("/review", data=form, follow_redirects=True)
        self.assertIn("Review status: Confirmed", result.text)
        other = client.get("/", query_string={"dataset": ids["Other"], "year": 2024})
        self.assertIn("Review status: Pending", other.text)

        form["status"] = "pending"
        result = client.post("/review", data=form, follow_redirects=True)
        self.assertIn("Review status: Pending", result.text)
