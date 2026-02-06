from flask import Flask, request, make_response
import requests
import json
import os
from datetime import datetime

# --------------------------------------------------
# Configuration
# --------------------------------------------------
API_BASE = os.getenv(
    "AAVA_API_BASE",
    "https://integrations.aava-development.devaava.com"
).rstrip("/")
API_KEY = os.getenv("AAVA_API_KEY", "").strip()

BIND_HOST = "127.0.0.1"
BIND_PORT = int(os.getenv("AAVA_PROXY_PORT", "5055"))

OFFLINE = os.getenv("AAVA_OFFLINE", "") == "1"

# --------------------------------------------------
# ClinicId mapping via X-Branch (NGINX)
# --------------------------------------------------
BRANCH_TO_CLINICID = {
    "kamppi": os.getenv("AAVA_CLINICID_KAMPPI", "").strip(),
    "jarvenpaa": os.getenv("AAVA_CLINICID_JARVENPAA", "").strip(),
    "järvenpää": os.getenv("AAVA_CLINICID_JARVENPAA", "").strip(),
    "tapiola": os.getenv("AAVA_CLINICID_TAPIOLA", "").strip(),
}

app = Flask(__name__)

# --------------------------------------------------
# Helpers
# --------------------------------------------------
def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def json_response(payload, status=200):
    resp = make_response(json.dumps(payload), status)
    resp.headers["Content-Type"] = "application/json"
    return resp


def api_headers():
    h = {"Content-Type": "application/json"}
    if API_KEY:
        h["x-api-key"] = API_KEY
    return h


def get_branch():
    return (request.headers.get("X-Branch") or "").strip().lower()


def resolve_clinic_id(body: dict) -> str:
    # 1) Direct clinicId from client (optional)
    cid = str(body.get("clinicId", "")).strip()
    if cid:
        return cid

    # 2) X-Branch mapping (primary)
    branch = get_branch()
    if branch and BRANCH_TO_CLINICID.get(branch):
        return BRANCH_TO_CLINICID[branch]

    return ""


# --------------------------------------------------
# Health
# --------------------------------------------------
@app.get("/")
def health():
    return "OK", 200


# --------------------------------------------------
# Appointments
# --------------------------------------------------
@app.route("/api/appointments", methods=["POST"])
def api_appointments():
    body = request.get_json(silent=True) or {}
    branch = get_branch()

    print(f"[{now()}] IN /api/appointments branch={branch} body={body}")

    if OFFLINE:
        return json_response({"mock": True, "appointments": []})

    clinic_id = resolve_clinic_id(body)
    if not clinic_id:
        return json_response(
            {
                "error": "CLINIC_ID_MISSING",
                "message": "clinicId could not be resolved (X-Branch missing or unmapped)",
                "branch": branch,
            },
            400,
        )

    ssn = (body.get("hetu") or body.get("ssn") or "").strip()
    if not ssn:
        return json_response(
            {"error": "SSN_MISSING", "message": "hetu/ssn is required"},
            400,
        )

    payload = {
        "ssn": ssn,
        "clinicId": clinic_id,
        "lang": (body.get("lang") or "fi"),
    }

    url = f"{API_BASE}/ilmo/get-appointments"
    r = requests.post(url, json=payload, headers=api_headers(), timeout=20)

    print(f"[{now()}] AAVA {r.status_code} {r.text[:300]}")

    resp = make_response(r.text, r.status_code)
    resp.headers["Content-Type"] = r.headers.get(
        "Content-Type", "application/json"
    )
    return resp


# --------------------------------------------------
# Check-in
# --------------------------------------------------
@app.route("/api/checkin", methods=["POST"])
def api_checkin():
    body = request.get_json(silent=True) or {}
    branch = get_branch()

    print(f"[{now()}] IN /api/checkin branch={branch} body={body}")

    if OFFLINE:
        return json_response({"mock": True, "result": "CHECKIN_OK"})

    appointment_id = body.get("appointmentId")
    if appointment_id is None:
        return json_response(
            {"error": "APPOINTMENT_ID_MISSING"}, 400
        )

    ssn = (body.get("hetu") or body.get("ssn") or "").strip()
    if not ssn:
        return json_response(
            {
                "error": "PAYLOAD_VALIDATION_FAILED",
                "details": [{"loc": ["ssn"], "msg": "Field required"}],
            },
            400,
        )

    payload = {
        "appointmentId": appointment_id,
        "ssn": ssn,
        "lang": (body.get("lang") or "fi"),
    }

    url = f"{API_BASE}/ilmo/check-in-appointment"
    r = requests.post(url, json=payload, headers=api_headers(), timeout=20)

    print(f"[{now()}] AAVA {r.status_code} {r.text[:300]}")

    resp = make_response(r.text, r.status_code)
    resp.headers["Content-Type"] = r.headers.get(
        "Content-Type", "application/json"
    )
    return resp


# --------------------------------------------------
# Run
# --------------------------------------------------
if __name__ == "__main__":
    print(
        f"[{now()}] proxy_aava starting on {BIND_HOST}:{BIND_PORT} | "
        f"branch-map={ {k:v for k,v in BRANCH_TO_CLINICID.items() if v} }"
    )
    app.run(host=BIND_HOST, port=BIND_PORT)
