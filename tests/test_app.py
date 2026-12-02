"""End-to-end tests with a fake AI provider.  Run:  python -m unittest discover -s tests -v"""
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ["DATAPILOT_DATA"] = tempfile.mkdtemp()
os.environ["ALLOW_LOCAL_PROVIDERS"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from app import db, files, providers
from app.main import app
from app.pipelines.common import smart_types, spreadsheet_safe
from app.pipelines.documents import run_readonly_sql

SEEN = []


class FakeAI(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, body, code=200):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        SEEN.append((self.path, dict(self.headers)))
        self.reply({"data": [{"id": "fake-model"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append((self.path, dict(self.headers)))
        anthropic = self.path.endswith("/messages")
        system = body["system"] if anthropic else body["messages"][0]["content"]
        if "plan data science" in system:
            text = '{"steps":[{"id":"ask_data","params":{"question":"total by region"},"reason":"question"},{"id":"bogus"}]}'
        elif "SQLite" in system:
            text = '{"sql":"SELECT region, SUM(revenue) AS total FROM data GROUP BY region","explanation":"x"}'
        else:
            text = "Fake **answer** [p. 1]"
        self.reply({"content": [{"type": "text", "text": text}]} if anthropic else {"choices": [{"message": {"content": text}}]})


def sales_csv(n=400):
    rng = np.random.default_rng(1)
    df = pd.DataFrame({
        "order_id": [f"A{i:05d}" for i in range(n)],
        "date": pd.date_range("2024-01-01", periods=n, freq="2D").strftime("%Y-%m-%d"),
        "region": rng.choice(["North", "South", "East", "West"], n),
        "segment": rng.choice(["Retail", "Business"], n),
        "units": rng.integers(1, 40, n),
        "discount": rng.uniform(0, 0.3, n).round(2),
    })
    df["revenue"] = (df.units * 25 * (1 - df.discount) + rng.normal(0, 20, n) + np.arange(n) * 0.5).round(2)
    df["churned"] = np.where(df.discount + rng.normal(0, 0.05, n) > 0.18, "yes", "no")
    df.loc[::17, "units"] = np.nan
    df.loc[::53, "region"] = None
    return pd.concat([df, df.head(5)]).to_csv(index=False).encode()


def make_pdf(lines):
    content = "BT /F1 12 Tf 50 750 Td 16 TL " + " ".join(f"({l}) Tj T*" for l in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(content)} >>\nstream\n{content}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    x = len(out)
    out += f"xref\n0 6\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offs)
    return (out + f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{x}\n%%EOF").encode()


H = {"X-Requested-With": "datapilot"}


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeAI)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.fake = f"http://127.0.0.1:{cls.server.server_port}/v1"
        cls.c = TestClient(app, headers=H)
        r = cls.c.post("/api/auth/register", json={"email": "A@x.com", "password": "password123", "name": "Asha"})
        assert r.status_code == 200, r.text

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def upload(self, name, raw):
        r = self.c.post("/api/datasets", files={"file": (name, raw)})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def run_steps(self, ds, steps, conn=None, purpose="test"):
        r = self.c.post("/api/run", json={"dataset_id": ds["id"], "purpose": purpose, "steps": steps, "connection_id": conn})
        self.assertEqual(r.status_code, 200, r.text)
        for s in r.json()["sections"]:
            self.assertTrue(s["ok"], f"{s['id']}: {s.get('error')}")
        return r.json()

    def connect(self, provider="custom"):
        r = self.c.post("/api/connections", json={"provider": provider, "api_key": "sk-secret-123456", "base_url": self.fake, "model": "fake-model"})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["connection"]["id"]

    def test_auth_and_persistence(self):
        self.c.put("/api/prefs", json={"purpose": "remember me"})
        other = TestClient(app, headers=H)
        self.assertEqual(other.get("/api/me").status_code, 401)
        self.assertEqual(other.post("/api/auth/login", json={"email": "a@x.com", "password": "wrongpass"}).status_code, 401)
        self.assertEqual(other.post("/api/auth/login", json={"email": "a@x.com", "password": "password123"}).status_code, 200)
        self.assertEqual(other.get("/api/me").json()["prefs"]["purpose"], "remember me")
        other.post("/api/auth/logout")
        self.assertEqual(other.get("/api/me").status_code, 401)
        self.assertNotIn("password123", db.one("SELECT pw_hash FROM users WHERE email='a@x.com'")["pw_hash"])

    def test_login_throttle_and_csrf(self):
        c = TestClient(app, headers=H)
        codes = [c.post("/api/auth/login", json={"email": "z@x.com", "password": "nopenope"}).status_code for _ in range(10)]
        self.assertEqual(codes[-1], 429)
        self.assertEqual(TestClient(app).post("/api/auth/logout").status_code, 403)

    def test_keys_encrypted_and_users_isolated(self):
        cid = self.connect()
        self.assertNotIn("sk-secret", self.c.get("/api/connections").text)
        self.assertNotIn("sk-secret", db.one("SELECT key_enc FROM connections WHERE id=?", (cid,))["key_enc"])
        self.assertEqual(self.c.post(f"/api/connections/{cid}/test").status_code, 200)
        ds = self.upload("s.csv", sales_csv(40))
        run = self.run_steps(ds, [{"id": "convert", "params": {"format": "csv"}}])
        b = TestClient(app, headers=H)
        b.post("/api/auth/register", json={"email": "b@x.com", "password": "password123"})
        self.assertEqual(b.get("/api/datasets").json(), [])
        self.assertEqual(b.get(f"/api/runs/{run['id']}").status_code, 404)
        self.assertEqual(b.get(f"/api/runs/{run['id']}/files/converted.csv").status_code, 404)
        self.assertEqual(b.post(f"/api/connections/{cid}/test").status_code, 404)
        self.assertEqual(self.c.get(f"/api/runs/{run['id']}/files/converted.csv").status_code, 200)

    def test_all_table_pipelines(self):
        ds = self.upload("sales.csv", sales_csv())
        run = self.run_steps(ds, [
            {"id": "clean", "params": {}}, {"id": "profile", "params": {}}, {"id": "statistics", "params": {}},
            {"id": "dashboard", "params": {}}, {"id": "predict", "params": {"target": "churned"}},
            {"id": "forecast", "params": {"value": "revenue", "frequency": "MS", "horizon": "6"}},
            {"id": "cluster", "params": {}}, {"id": "anomaly", "params": {}}, {"id": "convert", "params": {"format": "parquet"}}])
        self.assertEqual(len(run["sections"]), 9)
        reg = self.run_steps(ds, [{"id": "predict", "params": {"target": "revenue"}}])
        self.assertIn("regression", reg["sections"][0]["blocks"][0]["text"])
        r = self.c.post("/api/dashboard", json={"dataset_id": ds["id"], "table": "data", "params": {"measure": "revenue"}, "filters": {"region": "North"}})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertLess(r.json()[0]["items"][0]["value"], 200)

    def test_excel_json_and_text_analysis(self):
        buf = io.BytesIO()
        with pd.ExcelWriter(buf) as w:
            pd.DataFrame({"review": [f"The delivery was {x} and support helped me quickly" for x in ["slow", "fast", "late"] * 8]}).to_excel(w, sheet_name="Reviews", index=False)
            pd.DataFrame({"a": [1, 2]}).to_excel(w, sheet_name="Other", index=False)
        ds = self.upload("book.xlsx", buf.getvalue())
        self.assertEqual(len(ds["summary"]["tables"]), 2)
        self.run_steps(ds, [{"id": "text_analysis", "params": {"column": "review"}}])
        js = self.upload("a.json", json.dumps([{"a": 1, "b": {"c": 2}}]).encode())
        self.assertIn("b.c", [c["name"] for c in js["summary"]["tables"][0]["columns"]])

    def test_documents(self):
        ds = self.upload("policy.pdf", make_pdf([
            "Leave policy. Employees receive twenty four days of paid leave each year.",
            "Remote work is allowed on two days every week with manager approval.",
            "Travel expenses must be submitted within thirty days of the trip."]))
        run = self.run_steps(ds, [{"id": "read_document", "params": {}}, {"id": "summarize", "params": {}},
                                  {"id": "document_qa", "params": {"question": "How many days of paid leave?"}}])
        self.assertIn("twenty four", json.dumps(run["sections"][2]))
        cid = self.connect()
        ai = self.run_steps(ds, [{"id": "summarize", "params": {}}, {"id": "document_qa", "params": {"question": "paid leave?"}}], cid)
        self.assertIn("Fake", ai["sections"][1]["blocks"][0]["text"])

    def test_ai_planner_sql_and_anthropic_format(self):
        ds = self.upload("s.csv", sales_csv(60))
        for provider in ("custom", "anthropic"):
            SEEN.clear()
            cid = self.connect(provider)
            plan = self.c.post("/api/plan", json={"dataset_id": ds["id"], "purpose": "total by region", "connection_id": cid}).json()
            self.assertEqual((plan["planner"], [s["id"] for s in plan["steps"]]), ("ai", ["ask_data"]))
            run = self.run_steps(ds, plan["steps"], cid)
            self.assertIn("SELECT", json.dumps(run))
            path, headers = SEEN[-1]
            low = {k.lower(): v for k, v in headers.items()}
            self.assertEqual("x-api-key" in low, provider == "anthropic")
            self.assertTrue(path.endswith("/messages" if provider == "anthropic" else "/chat/completions"))

    def test_rule_router(self):
        ds = self.upload("s.csv", sales_csv(60))
        def ids(p):
            return [s["id"] for s in self.c.post("/api/plan", json={"dataset_id": ds["id"], "purpose": p}).json()["steps"]]
        self.assertEqual(ids("Clean this data and build a dashboard"), ["clean", "dashboard"])
        self.assertEqual(ids("forecast revenue for the next 6 months"), ["forecast"])
        self.assertEqual(ids("predict churned"), ["predict"])
        self.assertEqual(ids("segment similar customers"), ["cluster"])
        self.assertEqual(ids("hello"), ["profile"])
        step = self.c.post("/api/plan", json={"dataset_id": ds["id"], "purpose": "forecast revenue for the next 6 months"}).json()["steps"][0]
        self.assertEqual((step["params"]["frequency"], step["params"]["horizon"]), ("MS", "6"))

    def test_forecast_periods(self):
        ds = self.upload("s.csv", sales_csv())
        for params in ({"value": "revenue"}, {"value": "revenue", "frequency": "MS", "horizon": "6"}):
            run = self.run_steps(ds, [{"id": "forecast", "params": params}])
            blocks = run["sections"][0]["blocks"]
            table = next(b for b in blocks if b["type"] == "table" and b["title"] == "Forecast")
            self.assertTrue(all(r[0].endswith(("-01",)) for r in table["rows"]) or "frequency" not in params)
            self.assertNotIn("filled by interpolation", json.dumps(blocks))
        self.assertIn("looks incomplete", json.dumps(blocks))
        self.assertEqual(table["rows"][0][0], "2026-03-01")

    def test_safety(self):
        df = pd.DataFrame({"a": [1]})
        self.assertEqual(run_readonly_sql({"data": df}, "SELECT SUM(a) s FROM data").iloc[0, 0], 1)
        for bad in ("DELETE FROM data", "ATTACH DATABASE '/tmp/x.db' AS x", "PRAGMA table_info(data)",
                    "SELECT load_extension('x')", "SELECT 1; DROP TABLE data"):
            with self.assertRaises(Exception, msg=bad):
                run_readonly_sql({"data": df}, bad)
        self.assertEqual(spreadsheet_safe(pd.DataFrame({"a": ["=1+1", "-5"]}))["a"].tolist(), ["'=1+1", "-5"])
        os.environ["ALLOW_LOCAL_PROVIDERS"] = "0"
        try:
            for url in ("http://127.0.0.1:1/v1", "https://10.0.0.1/v1", "http://169.254.169.254/latest", "file:///etc/passwd"):
                with self.assertRaises(providers.ProviderError, msg=url):
                    providers.check_url(url)
        finally:
            os.environ["ALLOW_LOCAL_PROVIDERS"] = "1"
        bomb = b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "xx">]><a>&x;</a>'
        for name, raw in (("a.xml", bomb), ("a.exe", b"MZ\x00\x00\x01"), ("a.pdf", b"not a pdf")):
            with self.assertRaises(files.ParseError, msg=name):
                files.parse(name, raw)

    def test_type_conversion_keeps_data(self):
        df, _, flags = smart_types(pd.DataFrame({
            "code": ["001", "002"] * 10, "money": ["₹1,20,000", "Rs. 500"] * 10,
            "mixed": ["5"] * 19 + ["five"], "when": ["25/12/2025", "01/02/2025"] * 10}))
        self.assertEqual(df.code.iloc[0], "001")
        self.assertEqual(df.money.tolist()[:2], [120000, 500])
        self.assertEqual(df.mixed.iloc[-1], "five")
        self.assertTrue(flags)
        self.assertEqual(df.when.iloc[1].month, 2)
        iso = smart_types(pd.DataFrame({"d": ["2025-02-03", "2025-02-04"], "z": ["2025-02-03T10:00:00+00:00"] * 2}))[0]
        self.assertEqual((iso.d.iloc[0].month, iso.d.iloc[0].day), (2, 3))
        self.assertIsNone(iso.z.dt.tz)


if __name__ == "__main__":
    unittest.main()
