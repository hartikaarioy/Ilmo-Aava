from flask import Flask, request, make_response
import requests
import json
import os
from datetime import datetime

# -------------------------------------------------------------------
# Server configuration (reverse-proxied by NGINX)
# -------------------------------------------------------------------
API_BASE = os.getenv("AAVA_API_BASE", "https://integrations.aava-development.devaava.com").rstrip("/")
API_KEY = os.getenv("AAVA_API_KEY", "").strip()

# Optional: offline demo responses (set AAVA_OFFLINE=1)
OFFLINE = os.getenv("AAVA_OFFLINE", "").strip() == "1"

# Optional: enable automatic site->clinicId mapping if client does not provide clinicId
# (set AAVA_ENABLE_SITE_MAPPING=1)
ENABLE_SITE_MAPPING = os.getenv("AAVA_ENABLE_SITE_MAPPING", "").strip() == "1"
SITE_TO_CLINICID = {
    "Kamppi": os.getenv("AAVA_CLINICID_KAMPPI", "").strip(),
}

BIND_HOST = "127.0.0.1"
BIND_PORT = int(os.getenv("AAVA_PROXY_PORT", "5055"))

app = Flask(__name__)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _json(payload: dict, status: int = 200):
    resp = make_response(json.dumps(payload), status)
    resp.headers["Content-Type"] = "application/json"
    return resp


def _headers() -> dict:
    h = {"Content-Type": "application/json"}
    # Keep API key server-side only
    if API_KEY:
        h["x-api-key"] = API_KEY
    return h


def _resolve_clinic_id(body: dict) -> str:
    # 1) direct clinicId from client
    clinic_id = body.get("clinicId") or body.get("clinic") or ""
    clinic_id = str(clinic_id).strip() if clinic_id is not None else ""
    if clinic_id:
        return clinic_id

    # 2) optional site mapping
    if ENABLE_SITE_MAPPING:
        site = body.get("site") or ""
        site = str(site).strip() if site is not None else ""
        mapped = SITE_TO_CLINICID.get(site, "")
        mapped = str(mapped).strip() if mapped is not None else ""
        if mapped:
            return mapped

    return ""


@app.get("/")
def health():
    return "OK", 200


def _mock_appointments(body: dict) -> dict:
    return {
        "mock": True,
        "note": "Offline mode enabled (AAVA_OFFLINE=1).",
        "requested": {
            "ssn": body.get("hetu") or body.get("ssn") or "",
            "clinicId": body.get("clinicId") or "",
            "lang": body.get("language") or body.get("lang") or "fi",
        },
        "appointments": [],
    }


def _mock_checkin(body: dict) -> dict:
    return {"mock": True, "note": "Offline mode enabled (AAVA_OFFLINE=1).", "result": "CHECKIN_OK"}


@app.route("/api/appointments", methods=["POST", "OPTIONS"])
def api_appointments():
    # NGINX can answer OPTIONS; we support it here too for completeness.
    if request.method == "OPTIONS":
        resp = make_response("", 204)
        resp.headers["Allow"] = "OPTIONS, POST"
        return resp

    try:
        body = request.get_json(silent=True) or {}
        print(f"[{_now()}] IN  /api/appointments body={body}")

        if OFFLINE:
            return _json(_mock_appointments(body), 200)

        clinic_id = _resolve_clinic_id(body)
        if not clinic_id:
            # Aava requires clinicId always
            return _json(
                {
                    "error": "CLINIC_ID_MISSING",
                    "message": "clinicId is required by Aava get-appointments. Provide clinicId in request or enable site mapping.",
                },
                400,
            )

        payload = {
            "ssn": (body.get("hetu") or body.get("ssn") or "").strip(),
            "clinicId": clinic_id,  # string required
            "lang": (body.get("language") or body.get("lang") or "fi").strip(),
        }

        if not payload["ssn"]:
            return _json({"error": "SSN_MISSING", "message": "SSN/hetu is missing."}, 400)

        url = f"{API_BASE}/ilmo/get-appointments"
        headers = _headers()
        print(f"[{_now()}] OUT /ilmo/get-appointments url={url} payload={payload} headers_sent={list(headers.keys())}")

        r = requests.post(url, json=payload, headers=headers, timeout=20)
        print(f"[{_now()}] AAVA status={r.status_code} body_prefix={r.text[:400]!r}")

        resp = make_response(r.text, r.status_code)
        resp.headers["Content-Type"] = r.headers.get("Content-Type", "application/json")
        return resp

    except requests.exceptions.RequestException as e:
        print(f"[{_now()}] ERROR network /api/appointments: {e}")
        return _json({"error": "proxy_network_error", "detail": str(e)}, 502)
    except Exception as e:
        print(f"[{_now()}] ERROR exception /api/appointments: {e}")
        return _json({"error": "proxy_exception", "detail": str(e)}, 500)


@app.route("/api/checkin", methods=["POST", "OPTIONS"])
def api_checkin():
    if request.method == "OPTIONS":
        resp = make_response("", 204)
        resp.headers["Allow"] = "OPTIONS, POST"
        return resp

    try:
        body = request.get_json(silent=True) or {}
        print(f"[{_now()}] IN  /api/checkin body={body}")

        if OFFLINE:
            return _json(_mock_checkin(body), 200)

        appt_id = body.get("appointmentId")
        if appt_id is None or str(appt_id).strip() == "":
            return _json({"error": "APPOINTMENT_ID_MISSING", "message": "appointmentId missing."}, 400)

        # Keep as int if possible, otherwise send as-is
        appt_val = appt_id
        try:
            appt_val = int(appt_id)
        except Exception:
            appt_val = appt_id

        payload = {
            "appointmentId": appt_val,
            "ssn": (body.get("hetu") or body.get("ssn") or "").strip(),
            "lang": (body.get("language") or body.get("lang") or "fi").strip(),
        }

        url = f"{API_BASE}/ilmo/check-in-appointment"
        headers = _headers()
        print(f"[{_now()}] OUT /ilmo/check-in-appointment url={url} payload={payload} headers_sent={list(headers.keys())}")

        r = requests.post(url, json=payload, headers=headers, timeout=20)
        print(f"[{_now()}] AAVA status={r.status_code} body_prefix={r.text[:400]!r}")

        resp = make_response(r.text, r.status_code)
        resp.headers["Content-Type"] = r.headers.get("Content-Type", "application/json")
        return resp

    except requests.exceptions.RequestException as e:
        print(f"[{_now()}] ERROR network /api/checkin: {e}")
        return _json({"error": "proxy_network_error", "detail": str(e)}, 502)
    except Exception as e:
        print(f"[{_now()}] ERROR exception /api/checkin: {e}")
        return _json({"error": "proxy_exception", "detail": str(e)}, 500)


if __name__ == "__main__":
    print(f"[{_now()}] Starting server proxy on http://{BIND_HOST}:{BIND_PORT} (OFFLINE={OFFLINE}, ENABLE_SITE_MAPPING={ENABLE_SITE_MAPPING})")
    app.run(host=BIND_HOST, port=BIND_PORT, debug=False)
