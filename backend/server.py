from dotenv import load_dotenv
from pathlib import Path
ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

import os
import io
import uuid
import logging
import bcrypt
import jwt
import requests
from datetime import datetime, timezone, timedelta, date
from typing import List, Optional, Literal

from fastapi import FastAPI, APIRouter, HTTPException, Depends, UploadFile, File, Form, Header, Query
from fastapi.responses import Response, StreamingResponse
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel, Field

from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

# ---------- Config ----------
MONGO_URL = os.environ['MONGO_URL']
DB_NAME = os.environ['DB_NAME']
JWT_SECRET = os.environ['JWT_SECRET']
JWT_ALGORITHM = "HS256"
EMERGENT_KEY = os.environ.get("EMERGENT_LLM_KEY")
APP_NAME = os.environ.get("APP_NAME", "ems-app")
STORAGE_URL = "https://integrations.emergentagent.com/objstore/api/v1/storage"
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")

# WhatsApp config
WA_API_BASE = os.environ.get("WHATSAPP_API_BASE", "https://crm.abhiit.com/api/meta/v19.0")
WA_PHONE_NUMBER_ID = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
WA_TOKEN = os.environ.get("WHATSAPP_TOKEN", "")
WA_DEFAULT_CC = os.environ.get("WHATSAPP_DEFAULT_CC", "91")

MONTHLY_SALARY = 5000.0
DAYS_PER_MONTH = 30
PER_DAY_SALARY = round(MONTHLY_SALARY / DAYS_PER_MONTH, 2)  # 166.67
PER_HOUR_SALARY = round(PER_DAY_SALARY / 4, 2)  # 41.67

client = AsyncIOMotorClient(MONGO_URL)
db = client[DB_NAME]

app = FastAPI()
api_router = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# ---------- Storage ----------
storage_key = None

# ---------- WhatsApp ----------
def _normalize_phone(raw: str) -> str:
    """Digits only; prepend default country code if 10 digits; strip leading 0."""
    if not raw:
        return ""
    digits = "".join(ch for ch in str(raw) if ch.isdigit())
    if not digits:
        return ""
    if len(digits) == 10:
        digits = WA_DEFAULT_CC + digits
    elif digits.startswith("0") and len(digits) == 11:
        digits = WA_DEFAULT_CC + digits[1:]
    return digits

def send_whatsapp_template(to_phone: str, template_name: str, body_params: list) -> dict:
    """Send a WhatsApp template message. Non-blocking friendly: swallow errors."""
    if not WA_TOKEN or not WA_PHONE_NUMBER_ID or not to_phone:
        logger.warning(f"WA skipped · token/phone missing · to={to_phone} tpl={template_name}")
        return {"ok": False, "reason": "missing_config"}
    normalized = _normalize_phone(to_phone)
    if not normalized:
        return {"ok": False, "reason": "invalid_phone"}
    url = f"{WA_API_BASE}/{WA_PHONE_NUMBER_ID}/messages"
    payload = {
        "to": normalized,
        "recipient_type": "individual",
        "type": "template",
        "template": {
            "language": {"policy": "deterministic", "code": "en"},
            "name": template_name,
            "components": [
                {
                    "type": "body",
                    "parameters": [{"type": "text", "text": str(p)} for p in body_params],
                }
            ],
        },
    }
    try:
        resp = requests.post(
            url,
            headers={"Authorization": f"Bearer {WA_TOKEN}", "Content-Type": "application/json"},
            json=payload,
            timeout=15,
        )
        if resp.status_code >= 400:
            logger.warning(f"WA {template_name} failed · {resp.status_code} · {resp.text[:300]}")
            return {"ok": False, "status": resp.status_code, "error": resp.text[:300]}
        logger.info(f"WA {template_name} sent to {normalized}")
        return {"ok": True, "response": resp.json() if resp.text else {}}
    except Exception as e:
        logger.warning(f"WA {template_name} exception · {e}")
        return {"ok": False, "error": str(e)}

def _safe_send_wa(to_phone, template, params):
    """Fire-and-forget wrapper. Errors never break the main flow."""
    try:
        return send_whatsapp_template(to_phone, template, params)
    except Exception as e:
        logger.warning(f"WA safe-send failed: {e}")
        return {"ok": False}


def init_storage():
    global storage_key
    if storage_key:
        return storage_key
    try:
        resp = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": EMERGENT_KEY}, timeout=30)
        resp.raise_for_status()
        storage_key = resp.json()["storage_key"]
        logger.info("Storage initialized")
        return storage_key
    except Exception as e:
        logger.error(f"Storage init failed: {e}")
        return None

def put_object(path: str, data: bytes, content_type: str) -> dict:
    key = init_storage()
    resp = requests.put(
        f"{STORAGE_URL}/objects/{path}",
        headers={"X-Storage-Key": key, "Content-Type": content_type},
        data=data, timeout=120,
    )
    resp.raise_for_status()
    return resp.json()

def get_object(path: str):
    key = init_storage()
    resp = requests.get(
        f"{STORAGE_URL}/objects/{path}",
        headers={"X-Storage-Key": key}, timeout=60,
    )
    resp.raise_for_status()
    return resp.content, resp.headers.get("Content-Type", "application/octet-stream")

# ---------- Auth Helpers ----------
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False

def create_access_token(user_id: str, role: str) -> str:
    payload = {
        "sub": user_id,
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(days=7),
        "type": "access",
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

async def get_current_user(authorization: Optional[str] = Header(None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = authorization[7:]
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0, "password_hash": 0})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user

async def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user

# ---------- Models ----------
EmployeeType = Literal["intern", "part-time", "full-time"]

class LoginIn(BaseModel):
    identifier: str  # email or username
    password: str

class EmployeeCreate(BaseModel):
    full_name: str
    personal_email: str
    phone: str
    alt_phone: Optional[str] = ""
    aadhaar_number: str
    aadhaar_file_path: Optional[str] = ""
    company_email: str
    address: str
    employee_type: EmployeeType
    joining_date: str  # ISO
    leaving_date: Optional[str] = ""  # intern only
    notice_period_months: Optional[int] = 0  # pt/ft only
    photo_file_path: Optional[str] = ""
    username: str
    password: str
    monthly_salary: float = 5000.0

class EmployeeUpdate(BaseModel):
    full_name: Optional[str] = None
    personal_email: Optional[str] = None
    phone: Optional[str] = None
    alt_phone: Optional[str] = None
    aadhaar_number: Optional[str] = None
    aadhaar_file_path: Optional[str] = None
    company_email: Optional[str] = None
    address: Optional[str] = None
    employee_type: Optional[EmployeeType] = None
    joining_date: Optional[str] = None
    leaving_date: Optional[str] = None
    notice_period_months: Optional[int] = None
    photo_file_path: Optional[str] = None
    monthly_salary: Optional[float] = None

class ReimbursementCreate(BaseModel):
    item_name: str
    amount: float
    bill_file_path: Optional[str] = ""
    date: str

class SalaryTransferIn(BaseModel):
    employee_id: str
    month: int
    year: int
    bonus: float = 0.0
    deduction: float = 0.0

# ---------- Startup ----------
@app.on_event("startup")
async def startup():
    await db.users.create_index("email", unique=True)
    await db.users.create_index("username", unique=True)
    await db.employees.create_index("employee_id", unique=True)
    await db.employees.create_index("username", unique=True)
    await db.attendance.create_index([("employee_id", 1), ("date", 1)], unique=True)

    # seed admin
    existing = await db.users.find_one({"email": ADMIN_EMAIL})
    if not existing:
        await db.users.insert_one({
            "id": str(uuid.uuid4()),
            "email": ADMIN_EMAIL,
            "username": "admin",
            "password_hash": hash_password(ADMIN_PASSWORD),
            "name": "Administrator",
            "role": "admin",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        logger.info("Admin user seeded")

    init_storage()

@app.on_event("shutdown")
async def shutdown_db():
    client.close()

# ---------- Auth Routes ----------
@api_router.post("/auth/login")
async def login(body: LoginIn):
    ident = body.identifier.strip().lower()
    user = await db.users.find_one({"$or": [{"email": ident}, {"username": ident}]})
    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = create_access_token(user["id"], user["role"])
    return {
        "access_token": token,
        "user": {
            "id": user["id"],
            "email": user.get("email"),
            "username": user.get("username"),
            "name": user.get("name"),
            "role": user.get("role"),
            "employee_id": user.get("employee_id"),
        },
    }

@api_router.get("/auth/me")
async def me(user: dict = Depends(get_current_user)):
    return user

# ---------- File Routes ----------
@api_router.post("/files/upload")
async def upload_file(file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    data = await file.read()
    ext = file.filename.split(".")[-1].lower() if file.filename and "." in file.filename else "bin"
    path = f"{APP_NAME}/uploads/{user['id']}/{uuid.uuid4()}.{ext}"
    content_type = file.content_type or "application/octet-stream"
    try:
        result = put_object(path, data, content_type)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Upload failed: {e}")
    await db.files.insert_one({
        "id": str(uuid.uuid4()),
        "storage_path": result["path"],
        "original_filename": file.filename,
        "content_type": content_type,
        "size": result.get("size", len(data)),
        "uploaded_by": user["id"],
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"path": result["path"], "content_type": content_type, "filename": file.filename}

@api_router.get("/files/{path:path}")
async def download_file(
    path: str,
    authorization: Optional[str] = Header(None),
    auth: Optional[str] = Query(None),
):
    # Accept token via query param (for img tag) or header
    token = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization[7:]
    elif auth:
        token = auth
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token")
    record = await db.files.find_one({"storage_path": path, "is_deleted": False})
    if not record:
        raise HTTPException(status_code=404, detail="File not found")
    try:
        data, ctype = get_object(path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Download failed: {e}")
    return Response(content=data, media_type=record.get("content_type", ctype))

# ---------- Employee Routes ----------
async def _generate_employee_id() -> str:
    count = await db.employees.count_documents({})
    return f"EMP{1000 + count + 1}"

def _clean_employee(emp: dict) -> dict:
    emp.pop("_id", None)
    return emp

@api_router.post("/employees")
async def create_employee(body: EmployeeCreate, admin: dict = Depends(require_admin)):
    # Unique username check for users
    if await db.users.find_one({"username": body.username}):
        raise HTTPException(status_code=400, detail="Username already exists")
    if await db.employees.find_one({"personal_email": body.personal_email}):
        raise HTTPException(status_code=400, detail="Personal email already used")

    emp_id = await _generate_employee_id()
    emp_doc_id = str(uuid.uuid4())
    user_doc_id = str(uuid.uuid4())

    employee_doc = {
        "id": emp_doc_id,
        "employee_id": emp_id,
        "full_name": body.full_name,
        "personal_email": body.personal_email.lower(),
        "phone": body.phone,
        "alt_phone": body.alt_phone or "",
        "aadhaar_number": body.aadhaar_number,
        "aadhaar_file_path": body.aadhaar_file_path or "",
        "company_email": body.company_email.lower(),
        "address": body.address,
        "employee_type": body.employee_type,
        "joining_date": body.joining_date,
        "leaving_date": body.leaving_date or "",
        "notice_period_months": body.notice_period_months or 0,
        "photo_file_path": body.photo_file_path or "",
        "username": body.username.lower(),
        "user_id": user_doc_id,
        "monthly_salary": float(body.monthly_salary) if body.monthly_salary else 5000.0,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.employees.insert_one(employee_doc)

    await db.users.insert_one({
        "id": user_doc_id,
        "email": body.personal_email.lower(),
        "username": body.username.lower(),
        "password_hash": hash_password(body.password),
        "name": body.full_name,
        "role": "employee",
        "employee_id": emp_id,
        "employee_doc_id": emp_doc_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return _clean_employee(dict(employee_doc))

@api_router.get("/employees")
async def list_employees(admin: dict = Depends(require_admin)):
    items = await db.employees.find({}, {"_id": 0}).sort("created_at", -1).to_list(1000)
    return items

@api_router.get("/employees/{employee_id}")
async def get_employee(employee_id: str, user: dict = Depends(get_current_user)):
    if user["role"] != "admin" and user.get("employee_id") != employee_id:
        raise HTTPException(status_code=403, detail="Forbidden")
    emp = await db.employees.find_one({"employee_id": employee_id}, {"_id": 0})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    return emp

@api_router.patch("/employees/{employee_id}")
async def update_employee(employee_id: str, body: EmployeeUpdate, admin: dict = Depends(require_admin)):
    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    res = await db.employees.update_one({"employee_id": employee_id}, {"$set": updates})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Employee not found")
    emp = await db.employees.find_one({"employee_id": employee_id}, {"_id": 0})
    return emp

@api_router.delete("/employees/{employee_id}")
async def delete_employee(employee_id: str, admin: dict = Depends(require_admin)):
    emp = await db.employees.find_one({"employee_id": employee_id})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    await db.employees.delete_one({"employee_id": employee_id})
    await db.users.delete_one({"id": emp["user_id"]})
    return {"ok": True}

# ---------- Attendance ----------
@api_router.post("/attendance/clock-in")
async def clock_in(user: dict = Depends(get_current_user)):
    if user["role"] != "employee":
        raise HTTPException(status_code=403, detail="Employees only")
    emp_id = user["employee_id"]
    today = date.today().isoformat()
    existing = await db.attendance.find_one({"employee_id": emp_id, "date": today})
    if existing and existing.get("login_time"):
        raise HTTPException(status_code=400, detail="Already clocked in today")
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    if existing:
        await db.attendance.update_one({"_id": existing["_id"]}, {"$set": {"login_time": now_iso}})
    else:
        await db.attendance.insert_one({
            "id": str(uuid.uuid4()),
            "employee_id": emp_id,
            "date": today,
            "login_time": now_iso,
            "logout_time": "",
            "working_hours": 0.0,
        })
    rec = await db.attendance.find_one({"employee_id": emp_id, "date": today}, {"_id": 0})
    # WhatsApp notify
    emp = await db.employees.find_one({"employee_id": emp_id}, {"_id": 0, "phone": 1, "full_name": 1})
    if emp and emp.get("phone"):
        _safe_send_wa(
            emp["phone"],
            "logged_in",
            [emp.get("full_name", ""), today, now.strftime("%H:%M:%S")],
        )
    return rec

@api_router.post("/attendance/clock-out")
async def clock_out(user: dict = Depends(get_current_user)):
    if user["role"] != "employee":
        raise HTTPException(status_code=403, detail="Employees only")
    emp_id = user["employee_id"]
    today = date.today().isoformat()
    existing = await db.attendance.find_one({"employee_id": emp_id, "date": today})
    if not existing or not existing.get("login_time"):
        raise HTTPException(status_code=400, detail="Not clocked in")
    if existing.get("logout_time"):
        raise HTTPException(status_code=400, detail="Already clocked out today")
    now = datetime.now(timezone.utc)
    login_dt = datetime.fromisoformat(existing["login_time"])
    hours = round((now - login_dt).total_seconds() / 3600, 2)
    await db.attendance.update_one(
        {"_id": existing["_id"]},
        {"$set": {"logout_time": now.isoformat(), "working_hours": hours}},
    )
    rec = await db.attendance.find_one({"employee_id": emp_id, "date": today}, {"_id": 0})
    # WhatsApp notify
    emp = await db.employees.find_one({"employee_id": emp_id}, {"_id": 0, "phone": 1, "full_name": 1})
    if emp and emp.get("phone"):
        _safe_send_wa(
            emp["phone"],
            "loggeddd_out",
            [emp.get("full_name", ""), today, now.strftime("%H:%M:%S")],
        )
    return rec

@api_router.get("/attendance/today")
async def attendance_today(user: dict = Depends(get_current_user)):
    if user["role"] != "employee":
        return {}
    today = date.today().isoformat()
    rec = await db.attendance.find_one({"employee_id": user["employee_id"], "date": today}, {"_id": 0})
    return rec or {}

@api_router.get("/attendance/history")
async def attendance_history(employee_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    eid = employee_id if (user["role"] == "admin" and employee_id) else user.get("employee_id")
    if not eid:
        return []
    items = await db.attendance.find({"employee_id": eid}, {"_id": 0}).sort("date", -1).to_list(500)
    return items

# ---------- Reimbursements ----------
@api_router.post("/reimbursements")
async def submit_reimbursement(body: ReimbursementCreate, user: dict = Depends(get_current_user)):
    if user["role"] != "employee":
        raise HTTPException(status_code=403, detail="Employees only")
    doc = {
        "id": str(uuid.uuid4()),
        "employee_id": user["employee_id"],
        "employee_name": user.get("name"),
        "item_name": body.item_name,
        "amount": body.amount,
        "bill_file_path": body.bill_file_path or "",
        "date": body.date,
        "status": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.reimbursements.insert_one(doc)
    doc.pop("_id", None)
    return doc

@api_router.get("/reimbursements")
async def list_reimbursements(
    status: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    q = {}
    if user["role"] == "employee":
        q["employee_id"] = user["employee_id"]
    if status:
        q["status"] = status
    items = await db.reimbursements.find(q, {"_id": 0}).sort("created_at", -1).to_list(1000)
    return items

@api_router.post("/reimbursements/{rid}/approve")
async def approve_reimb(rid: str, admin: dict = Depends(require_admin)):
    res = await db.reimbursements.update_one({"id": rid}, {"$set": {"status": "approved", "reviewed_at": datetime.now(timezone.utc).isoformat()}})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Not found")
    return {"ok": True}

@api_router.post("/reimbursements/{rid}/reject")
async def reject_reimb(rid: str, admin: dict = Depends(require_admin)):
    res = await db.reimbursements.update_one({"id": rid}, {"$set": {"status": "rejected", "reviewed_at": datetime.now(timezone.utc).isoformat()}})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Not found")
    return {"ok": True}

# ---------- Salary ----------
def _calc_salary_from_attendance(records: list, monthly_salary: float = MONTHLY_SALARY) -> dict:
    per_day = round(monthly_salary / DAYS_PER_MONTH, 2)
    per_hour = round(per_day / 4, 2)
    full_days = 0
    partial_hours = 0.0
    for r in records:
        h = r.get("working_hours", 0) or 0
        if h >= 4:
            full_days += 1
        elif h >= 3:
            full_days += 1
        elif h > 0:
            partial_hours += h
    base = round(full_days * per_day + partial_hours * per_hour, 2)
    return {
        "full_days": full_days,
        "partial_hours": round(partial_hours, 2),
        "base_salary": base,
        "per_day": per_day,
        "per_hour": per_hour,
        "monthly_salary": monthly_salary,
    }

@api_router.get("/salary/calculate/{employee_id}")
async def calculate_salary(employee_id: str, month: int, year: int, user: dict = Depends(get_current_user)):
    if user["role"] != "admin" and user.get("employee_id") != employee_id:
        raise HTTPException(status_code=403, detail="Forbidden")
    emp = await db.employees.find_one({"employee_id": employee_id}, {"_id": 0})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    monthly = float(emp.get("monthly_salary") or MONTHLY_SALARY)
    prefix = f"{year:04d}-{month:02d}"
    records = await db.attendance.find({"employee_id": employee_id, "date": {"$regex": f"^{prefix}"}}, {"_id": 0}).to_list(500)
    calc = _calc_salary_from_attendance(records, monthly)
    reimbs = await db.reimbursements.find({"employee_id": employee_id, "status": "approved", "date": {"$regex": f"^{prefix}"}}, {"_id": 0}).to_list(500)
    reimb_total = round(sum(r["amount"] for r in reimbs), 2)
    return {
        "employee_id": employee_id,
        "employee_name": emp.get("full_name"),
        "employee_type": emp.get("employee_type"),
        "month": month,
        "year": year,
        **calc,
        "reimbursement_total": reimb_total,
        "reimbursements": reimbs,
        "attendance_records": records,
    }

@api_router.post("/salary/request")
async def salary_request(month: int = Form(...), year: int = Form(...), user: dict = Depends(get_current_user)):
    if user["role"] != "employee":
        raise HTTPException(status_code=403, detail="Employees only")
    existing = await db.salary_requests.find_one({"employee_id": user["employee_id"], "month": month, "year": year})
    if existing:
        return {"ok": True, "message": "Request already exists"}
    await db.salary_requests.insert_one({
        "id": str(uuid.uuid4()),
        "employee_id": user["employee_id"],
        "employee_name": user.get("name"),
        "month": month,
        "year": year,
        "status": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"ok": True}

@api_router.get("/salary/requests")
async def list_salary_requests(user: dict = Depends(get_current_user)):
    q = {}
    if user["role"] == "employee":
        q["employee_id"] = user["employee_id"]
    items = await db.salary_requests.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
    return items

@api_router.post("/salary/transfer")
async def transfer_salary(body: SalaryTransferIn, admin: dict = Depends(require_admin)):
    emp = await db.employees.find_one({"employee_id": body.employee_id}, {"_id": 0})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    monthly = float(emp.get("monthly_salary") or MONTHLY_SALARY)
    # Calculate
    prefix = f"{body.year:04d}-{body.month:02d}"
    records = await db.attendance.find({"employee_id": body.employee_id, "date": {"$regex": f"^{prefix}"}}, {"_id": 0}).to_list(500)
    calc = _calc_salary_from_attendance(records, monthly)
    reimbs = await db.reimbursements.find({"employee_id": body.employee_id, "status": "approved", "date": {"$regex": f"^{prefix}"}}, {"_id": 0}).to_list(500)
    reimb_total = round(sum(r["amount"] for r in reimbs), 2)
    total = round(calc["base_salary"] + reimb_total + body.bonus - body.deduction, 2)

    now = datetime.now(timezone.utc)
    paid_at = now + timedelta(hours=24)
    payment = {
        "id": str(uuid.uuid4()),
        "employee_id": body.employee_id,
        "employee_name": emp["full_name"],
        "month": body.month,
        "year": body.year,
        "monthly_salary": monthly,
        "full_days": calc["full_days"],
        "partial_hours": calc["partial_hours"],
        "base_salary": calc["base_salary"],
        "reimbursement_total": reimb_total,
        "bonus": body.bonus,
        "deduction": body.deduction,
        "total": total,
        "status": "processing",
        "initiated_at": now.isoformat(),
        "paid_at_scheduled": paid_at.isoformat(),
    }
    await db.payments.insert_one(payment)
    # Mark salary request as processing
    await db.salary_requests.update_one(
        {"employee_id": body.employee_id, "month": body.month, "year": body.year},
        {"$set": {"status": "processing", "processed_at": now.isoformat()}},
    )
    # WhatsApp notify
    if emp.get("phone"):
        _safe_send_wa(
            emp["phone"],
            "salary_credited",
            [emp.get("full_name", ""), f"Rs.{total:.2f}", now.strftime("%d-%m-%Y")],
        )
    payment.pop("_id", None)
    return payment

async def _auto_complete_payments():
    """Mark payments as paid if 24 hours passed."""
    now = datetime.now(timezone.utc)
    cursor = db.payments.find({"status": "processing"}, {"_id": 0})
    async for p in cursor:
        try:
            scheduled = datetime.fromisoformat(p["paid_at_scheduled"])
            if now >= scheduled:
                await db.payments.update_one({"id": p["id"]}, {"$set": {"status": "paid", "paid_at": now.isoformat()}})
                await db.salary_requests.update_one(
                    {"employee_id": p["employee_id"], "month": p["month"], "year": p["year"]},
                    {"$set": {"status": "paid"}},
                )
        except Exception:
            continue

@api_router.get("/salary/payments")
async def list_payments(user: dict = Depends(get_current_user)):
    await _auto_complete_payments()
    q = {}
    if user["role"] == "employee":
        q["employee_id"] = user["employee_id"]
    items = await db.payments.find(q, {"_id": 0}).sort("initiated_at", -1).to_list(1000)
    return items

# ---------- Payslip PDF ----------
@api_router.get("/payslip/{payment_id}")
async def payslip_pdf(payment_id: str, user: dict = Depends(get_current_user), auth: Optional[str] = Query(None)):
    # Allow query auth too
    p = await db.payments.find_one({"id": payment_id}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Payment not found")
    if user["role"] != "admin" and user.get("employee_id") != p["employee_id"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    emp = await db.employees.find_one({"employee_id": p["employee_id"]}, {"_id": 0}) or {}

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20*mm, rightMargin=20*mm, topMargin=18*mm, bottomMargin=18*mm)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("title", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=20, textColor=colors.HexColor("#002FA7"), spaceAfter=6)
    subtitle = ParagraphStyle("sub", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#71717A"), spaceAfter=16, leading=12)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=11, textColor=colors.HexColor("#09090B"), spaceBefore=12, spaceAfter=6)
    normal = ParagraphStyle("n", parent=styles["Normal"], fontSize=9, leading=12)

    story = []
    story.append(Paragraph("PAYSLIP", title_style))
    story.append(Paragraph(f"Payment ID: {p['id']}<br/>Issued: {datetime.now(timezone.utc).strftime('%d %b %Y')}", subtitle))

    # Employee info
    info = [
        ["Employee ID", p["employee_id"]],
        ["Name", p.get("employee_name", "")],
        ["Type", emp.get("employee_type", "")],
        ["Company Email", emp.get("company_email", "")],
        ["Month / Year", f"{p['month']:02d} / {p['year']}"],
    ]
    info_style = TableStyle([
        ("BOX", (0,0), (-1,-1), 0.5, colors.HexColor("#E4E4E7")),
        ("INNERGRID", (0,0), (-1,-1), 0.25, colors.HexColor("#E4E4E7")),
        ("FONTNAME", (0,0), (0,-1), "Helvetica-Bold"),
        ("FONTSIZE", (0,0), (-1,-1), 9),
        ("BACKGROUND", (0,0), (0,-1), colors.HexColor("#F4F4F5")),
        ("LEFTPADDING", (0,0), (-1,-1), 8),
        ("RIGHTPADDING", (0,0), (-1,-1), 8),
        ("TOPPADDING", (0,0), (-1,-1), 6),
        ("BOTTOMPADDING", (0,0), (-1,-1), 6),
    ])
    t = Table(info, colWidths=[60*mm, 110*mm])
    t.setStyle(info_style)
    story.append(t)
    story.append(Paragraph("ATTENDANCE SUMMARY", h2))
    att = [
        ["Full Days", str(p["full_days"])],
        ["Partial Hours", str(p["partial_hours"])],
        ["Per Day Rate", f"Rs. {PER_DAY_SALARY}"],
        ["Per Hour Rate", f"Rs. {PER_HOUR_SALARY}"],
    ]
    t2 = Table(att, colWidths=[60*mm, 110*mm])
    t2.setStyle(info_style)
    story.append(t2)

    story.append(Paragraph("SALARY BREAKDOWN", h2))
    rows = [
        ["Description", "Amount (INR)"],
        ["Base Salary", f"{p['base_salary']:.2f}"],
        ["Reimbursements", f"{p['reimbursement_total']:.2f}"],
        ["Bonus", f"{p['bonus']:.2f}"],
        ["Deduction", f"-{p['deduction']:.2f}"],
        ["TOTAL PAID", f"{p['total']:.2f}"],
    ]
    t3 = Table(rows, colWidths=[110*mm, 60*mm])
    t3.setStyle(TableStyle([
        ("BOX", (0,0), (-1,-1), 0.5, colors.HexColor("#09090B")),
        ("INNERGRID", (0,0), (-1,-1), 0.25, colors.HexColor("#E4E4E7")),
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#09090B")),
        ("TEXTCOLOR", (0,0), (-1,0), colors.white),
        ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"),
        ("FONTSIZE", (0,0), (-1,-1), 9),
        ("ALIGN", (1,0), (1,-1), "RIGHT"),
        ("BACKGROUND", (0,-1), (-1,-1), colors.HexColor("#002FA7")),
        ("TEXTCOLOR", (0,-1), (-1,-1), colors.white),
        ("FONTNAME", (0,-1), (-1,-1), "Helvetica-Bold"),
        ("LEFTPADDING", (0,0), (-1,-1), 8),
        ("RIGHTPADDING", (0,0), (-1,-1), 8),
        ("TOPPADDING", (0,0), (-1,-1), 6),
        ("BOTTOMPADDING", (0,0), (-1,-1), 6),
    ]))
    story.append(t3)
    story.append(Spacer(1, 16))
    status_text = f"Status: {p.get('status','').upper()}"
    if p.get("paid_at"):
        status_text += f" &nbsp;&nbsp; Paid at: {p['paid_at'][:19].replace('T',' ')} UTC"
    story.append(Paragraph(status_text, normal))
    story.append(Spacer(1, 20))
    story.append(Paragraph("This is a system-generated payslip.", subtitle))
    doc.build(story)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=payslip_{p['employee_id']}_{p['month']}_{p['year']}.pdf"},
    )

# ---------- Admin Attendance ----------
@api_router.get("/admin/attendance/today-status")
async def admin_attendance_today_status(admin: dict = Depends(require_admin)):
    today = date.today().isoformat()
    employees = await db.employees.find({}, {"_id": 0}).to_list(1000)
    records = await db.attendance.find({"date": today}, {"_id": 0}).to_list(1000)
    by_emp = {r["employee_id"]: r for r in records}
    out = []
    for e in employees:
        rec = by_emp.get(e["employee_id"])
        if rec and rec.get("login_time") and not rec.get("logout_time"):
            status = "logged_in"
        elif rec and rec.get("logout_time"):
            status = "completed"
        else:
            status = "absent"
        out.append({
            "employee_id": e["employee_id"],
            "full_name": e["full_name"],
            "employee_type": e["employee_type"],
            "company_email": e["company_email"],
            "status": status,
            "login_time": (rec or {}).get("login_time", ""),
            "logout_time": (rec or {}).get("logout_time", ""),
            "working_hours": (rec or {}).get("working_hours", 0),
        })
    return out

@api_router.get("/admin/attendance/report")
async def admin_attendance_report(
    employee_id: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    admin: dict = Depends(require_admin),
):
    q = {}
    if employee_id:
        q["employee_id"] = employee_id
    if from_date or to_date:
        dr = {}
        if from_date:
            dr["$gte"] = from_date
        if to_date:
            dr["$lte"] = to_date
        q["date"] = dr
    records = await db.attendance.find(q, {"_id": 0}).sort("date", -1).to_list(5000)
    # attach employee names
    emp_ids = list({r["employee_id"] for r in records})
    emps = await db.employees.find({"employee_id": {"$in": emp_ids}}, {"_id": 0, "employee_id": 1, "full_name": 1}).to_list(1000)
    name_map = {e["employee_id"]: e["full_name"] for e in emps}
    for r in records:
        r["full_name"] = name_map.get(r["employee_id"], "")
    return records

@api_router.get("/admin/employee-detail/{employee_id}")
async def admin_employee_detail(employee_id: str, admin: dict = Depends(require_admin)):
    emp = await db.employees.find_one({"employee_id": employee_id}, {"_id": 0})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    today = date.today()
    cm_prefix = f"{today.year:04d}-{today.month:02d}"
    current_month_attendance = await db.attendance.find(
        {"employee_id": employee_id, "date": {"$regex": f"^{cm_prefix}"}}, {"_id": 0}
    ).sort("date", -1).to_list(200)
    # Last month
    lm = (today.replace(day=1) - timedelta(days=1))
    last_month_payment = await db.payments.find_one(
        {"employee_id": employee_id, "month": lm.month, "year": lm.year}, {"_id": 0}
    )
    return {
        "employee": emp,
        "current_month_attendance": current_month_attendance,
        "current_month": {"month": today.month, "year": today.year},
        "last_month": {"month": lm.month, "year": lm.year},
        "last_month_payment": last_month_payment,
    }

# ---------- Admin Stats ----------
@api_router.get("/admin/stats")
async def admin_stats(admin: dict = Depends(require_admin)):
    await _auto_complete_payments()
    total_employees = await db.employees.count_documents({})
    pending_reimbs = await db.reimbursements.count_documents({"status": "pending"})
    pending_requests = await db.salary_requests.count_documents({"status": "pending"})
    processing = await db.payments.count_documents({"status": "processing"})
    today = date.today().isoformat()
    today_present = await db.attendance.count_documents({"date": today, "login_time": {"$ne": ""}})
    return {
        "total_employees": total_employees,
        "pending_reimbursements": pending_reimbs,
        "pending_salary_requests": pending_requests,
        "processing_payments": processing,
        "today_present": today_present,
    }

@api_router.post("/admin/whatsapp/test")
async def whatsapp_test(to: str, admin: dict = Depends(require_admin)):
    """Admin-only: send a test 'logged_in' template to verify config."""
    res = send_whatsapp_template(to, "logged_in", ["Test User", date.today().isoformat(), datetime.now().strftime("%H:%M:%S")])
    return res

@api_router.get("/")
async def root():
    return {"service": "EMS", "status": "ok"}

app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)
