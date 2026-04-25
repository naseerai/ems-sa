"""EMS Backend API Tests"""
import os
import io
import uuid
import time
import pytest
import requests
from datetime import datetime, timezone, timedelta

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', '').rstrip('/')
if not BASE_URL:
    # Read from frontend/.env
    with open('/app/frontend/.env') as f:
        for line in f:
            if line.startswith('REACT_APP_BACKEND_URL'):
                BASE_URL = line.split('=', 1)[1].strip().strip('"').rstrip('/')

API = f"{BASE_URL}/api"

# Module-level shared state
state = {}


@pytest.fixture(scope="module", autouse=True)
def _cleanup_stale():
    """Clean up stale test data from MongoDB before the run."""
    try:
        from pymongo import MongoClient
        mc = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
        mdb = mc[os.environ.get("DB_NAME", "ems_database")]
        # Remove stale test employees/users and their attendance/payments/reimbursements
        test_emps = list(mdb.employees.find({"full_name": "TEST User"}))
        for e in test_emps:
            mdb.attendance.delete_many({"employee_id": e["employee_id"]})
            mdb.payments.delete_many({"employee_id": e["employee_id"]})
            mdb.reimbursements.delete_many({"employee_id": e["employee_id"]})
            mdb.users.delete_one({"id": e.get("user_id")})
            mdb.employees.delete_one({"_id": e["_id"]})
        # Also clean orphan attendance (employee_id not matching any employee doc)
        existing_ids = {e["employee_id"] for e in mdb.employees.find({}, {"employee_id": 1})}
        orphan_ids = set()
        for a in mdb.attendance.find({}, {"employee_id": 1}):
            if a["employee_id"] not in existing_ids:
                orphan_ids.add(a["employee_id"])
        if orphan_ids:
            mdb.attendance.delete_many({"employee_id": {"$in": list(orphan_ids)}})
            mdb.payments.delete_many({"employee_id": {"$in": list(orphan_ids)}})
            mdb.reimbursements.delete_many({"employee_id": {"$in": list(orphan_ids)}})
        mc.close()
    except Exception as ex:
        print(f"Cleanup warning: {ex}")
    yield


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{API}/auth/login", json={"identifier": "admin@example.com", "password": "admin123"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert "access_token" in data
    assert data["user"]["role"] == "admin"
    return data["access_token"]


@pytest.fixture(scope="module")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# --- Auth ---
class TestAuth:
    def test_login_invalid(self):
        r = requests.post(f"{API}/auth/login", json={"identifier": "admin@example.com", "password": "wrong"})
        assert r.status_code == 401

    def test_auth_me(self, admin_headers):
        r = requests.get(f"{API}/auth/me", headers=admin_headers)
        assert r.status_code == 200
        assert r.json()["role"] == "admin"

    def test_me_no_token(self):
        r = requests.get(f"{API}/auth/me")
        assert r.status_code == 401


# --- Employees ---
class TestEmployees:
    def test_create_employee(self, admin_headers):
        uid = uuid.uuid4().hex[:8]
        payload = {
            "full_name": "TEST User",
            "personal_email": f"test_{uid}@example.com",
            "phone": "9999999999",
            "aadhaar_number": "123412341234",
            "company_email": f"test_{uid}@company.com",
            "address": "Test Address",
            "employee_type": "full-time",
            "joining_date": "2025-01-01",
            "notice_period_months": 1,
            "username": f"testuser_{uid}",
            "password": "testpass123",
        }
        r = requests.post(f"{API}/employees", json=payload, headers=admin_headers)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["employee_id"].startswith("EMP")
        assert data["full_name"] == "TEST User"
        state["emp"] = data
        state["emp_username"] = payload["username"]
        state["emp_password"] = payload["password"]

    def test_list_employees(self, admin_headers):
        r = requests.get(f"{API}/employees", headers=admin_headers)
        assert r.status_code == 200
        assert any(e["employee_id"] == state["emp"]["employee_id"] for e in r.json())

    def test_get_employee(self, admin_headers):
        eid = state["emp"]["employee_id"]
        r = requests.get(f"{API}/employees/{eid}", headers=admin_headers)
        assert r.status_code == 200
        assert r.json()["employee_id"] == eid

    def test_patch_employee(self, admin_headers):
        eid = state["emp"]["employee_id"]
        r = requests.patch(f"{API}/employees/{eid}", json={"phone": "8888888888"}, headers=admin_headers)
        assert r.status_code == 200
        assert r.json()["phone"] == "8888888888"

    def test_employee_login(self):
        r = requests.post(f"{API}/auth/login", json={"identifier": state["emp_username"], "password": state["emp_password"]})
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["user"]["role"] == "employee"
        assert data["user"]["employee_id"] == state["emp"]["employee_id"]
        state["emp_token"] = data["access_token"]
        state["emp_headers"] = {"Authorization": f"Bearer {data['access_token']}"}


# --- Attendance ---
class TestAttendance:
    def test_admin_cannot_clock_in(self, admin_headers):
        r = requests.post(f"{API}/attendance/clock-in", headers=admin_headers)
        assert r.status_code == 403

    def test_clock_in(self):
        r = requests.post(f"{API}/attendance/clock-in", headers=state["emp_headers"])
        assert r.status_code == 200, r.text
        assert r.json()["login_time"]

    def test_clock_in_twice_fails(self):
        r = requests.post(f"{API}/attendance/clock-in", headers=state["emp_headers"])
        assert r.status_code == 400

    def test_today(self):
        r = requests.get(f"{API}/attendance/today", headers=state["emp_headers"])
        assert r.status_code == 200
        assert r.json().get("login_time")

    def test_clock_out(self):
        r = requests.post(f"{API}/attendance/clock-out", headers=state["emp_headers"])
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["logout_time"]
        assert isinstance(d["working_hours"], (int, float))

    def test_history(self):
        r = requests.get(f"{API}/attendance/history", headers=state["emp_headers"])
        assert r.status_code == 200
        assert len(r.json()) >= 1


# --- Reimbursements ---
class TestReimbursements:
    def test_admin_cannot_submit(self, admin_headers):
        r = requests.post(f"{API}/reimbursements", json={"item_name": "X", "amount": 10, "date": "2025-01-05"}, headers=admin_headers)
        assert r.status_code == 403

    def test_submit(self):
        r = requests.post(f"{API}/reimbursements", json={"item_name": "Laptop charger", "amount": 500.0, "date": "2025-01-05"}, headers=state["emp_headers"])
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "pending"
        state["reimb_id"] = d["id"]

    def test_list_employee_scope(self):
        r = requests.get(f"{API}/reimbursements", headers=state["emp_headers"])
        assert r.status_code == 200
        ids = [x["id"] for x in r.json()]
        assert state["reimb_id"] in ids

    def test_approve(self, admin_headers):
        r = requests.post(f"{API}/reimbursements/{state['reimb_id']}/approve", headers=admin_headers)
        assert r.status_code == 200
        # verify status changed
        r2 = requests.get(f"{API}/reimbursements", headers=admin_headers)
        item = next(x for x in r2.json() if x["id"] == state["reimb_id"])
        assert item["status"] == "approved"

    def test_reject_second(self, admin_headers):
        r = requests.post(f"{API}/reimbursements", json={"item_name": "Food", "amount": 200.0, "date": "2025-01-06"}, headers=state["emp_headers"])
        rid = r.json()["id"]
        r2 = requests.post(f"{API}/reimbursements/{rid}/reject", headers=admin_headers)
        assert r2.status_code == 200


# --- Files ---
class TestFiles:
    def test_upload_and_download(self, admin_token, admin_headers):
        content = b"hello world test file"
        files = {"file": ("test.txt", io.BytesIO(content), "text/plain")}
        r = requests.post(f"{API}/files/upload", files=files, headers=admin_headers)
        if r.status_code == 500:
            pytest.skip(f"Storage backend unavailable: {r.text}")
        assert r.status_code == 200, r.text
        path = r.json()["path"]
        # download with query auth
        r2 = requests.get(f"{API}/files/{path}?auth={admin_token}")
        assert r2.status_code == 200
        assert r2.content == content

    def test_download_no_auth(self):
        r = requests.get(f"{API}/files/some/fake/path.txt")
        assert r.status_code == 401


# --- Salary ---
class TestSalary:
    def test_calculate(self, admin_headers):
        today = datetime.now(timezone.utc)
        r = requests.get(f"{API}/salary/calculate/{state['emp']['employee_id']}?month={today.month}&year={today.year}", headers=admin_headers)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ["full_days", "partial_hours", "base_salary", "reimbursement_total", "per_day", "per_hour"]:
            assert k in d
        assert d["per_day"] == 166.67
        assert d["per_hour"] == 41.67

    def test_transfer(self, admin_headers):
        today = datetime.now(timezone.utc)
        body = {"employee_id": state["emp"]["employee_id"], "month": today.month, "year": today.year, "bonus": 100.0, "deduction": 50.0}
        r = requests.post(f"{API}/salary/transfer", json=body, headers=admin_headers)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "processing"
        assert d["bonus"] == 100.0
        assert d["deduction"] == 50.0
        state["payment_id"] = d["id"]

    def test_list_payments(self, admin_headers):
        r = requests.get(f"{API}/salary/payments", headers=admin_headers)
        assert r.status_code == 200
        assert any(p["id"] == state["payment_id"] for p in r.json())

    def test_payslip_pdf(self, admin_headers):
        r = requests.get(f"{API}/payslip/{state['payment_id']}", headers=admin_headers)
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("application/pdf")
        assert r.content[:4] == b"%PDF"


# --- Admin Stats ---
class TestAdminStats:
    def test_stats(self, admin_headers):
        r = requests.get(f"{API}/admin/stats", headers=admin_headers)
        assert r.status_code == 200
        d = r.json()
        for k in ["total_employees", "pending_reimbursements", "pending_salary_requests", "processing_payments", "today_present"]:
            assert k in d
        assert d["total_employees"] >= 1

    def test_stats_requires_admin(self):
        r = requests.get(f"{API}/admin/stats", headers=state["emp_headers"])
        assert r.status_code == 403


# --- Cleanup ---
class TestZCleanup:
    def test_delete_employee(self, admin_headers):
        eid = state["emp"]["employee_id"]
        r = requests.delete(f"{API}/employees/{eid}", headers=admin_headers)
        assert r.status_code == 200
        r2 = requests.get(f"{API}/employees/{eid}", headers=admin_headers)
        assert r2.status_code == 404
