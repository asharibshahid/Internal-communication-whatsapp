# --- ElevenLabs API Integration ---
from elevenlabs_api import tts_to_mp3 , stt_from_mp3
# WhatsApp Lead Agent Bot (Single File)
#
# SETUP NOTES:
# 1. .env file me yeh values daalein:
#    WA_TOKEN=EAAG...                 # WhatsApp access token
#    WA_PHONE_ID=728827243646756      # aapka WA phone number ID
#    BOSS_WA_ID=9232XXXXXXXXX         # boss ka WhatsApp number, country code ke sath, '+' ke bina
#    VERIFY_TOKEN=abc                 # jo aap webhook verify me daloge
#    OPENAI_API_KEY=sk-...            # OpenAI key
#    FOLLOWUP_MINUTES=30              # default one-time follow-up
#    GOOGLE_API_KEY=AIza...           # Gemini API key
#    GEMINI_TEXT_MODEL=gemini-1.5-pro # Gemini text model
#    GEMINI_VISION_MODEL=gemini-1.5-pro # Gemini vision model
#    DELIVERY_DEFAULT=auto            # text | voice | auto
#
# 2. employees.json banayein (example):
#    {"Ali": {"msisdn": "923001234567", "pref": "text"}, "Sara": {"msisdn": "923331234567", "pref": "voice"}, "Bilal": {"msisdn": "923451234567", "pref": "auto"}}
#
# 3. Dependencies install karein (uv se):
#    uv add python-dotenv openai pdfminer.six reportlab pillow imageio-ffmpeg pydub audioop-lts requests google-generativeai
#
# 4. WhatsApp App me webhook URL set karein (e.g., with ngrok):
#    Callback URL: https://<your-ngrok-subdomain>.ngrok-free.app/webhook
#    Verify Token: abc (same as .env)
#
# FEATURES:
# - Boss commands: @tasks/@send, reports (text/pdf/voice), employee mapping
# - Employee updates: Done/Delay commands with progress tracking
# - AI analysis: Images, PDFs, voice transcription
# - Delivery preferences: text/voice/auto per employee
# - Voice forwarding: Forward last voice notes to boss
# - Debouncing: Prevents duplicate webhook processing
# - Professional Roman-Urdu messaging


import os
import warnings


# --- Standard Library Imports ---
import json
import http.server
import socketserver
import threading
import base64
from pathlib import Path
from datetime import datetime, timezone
import re
from urllib.parse import urlparse, parse_qs

# --- Third-party Imports ---
import requests
from openai import OpenAI
from pdfminer.high_level import extract_text
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image as ReportLabImage
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from PIL import Image
import google.generativeai as genai
import io
import time
from dotenv import load_dotenv
load_dotenv(override=True)
# --- Global Configuration & Constants ---
PORT = 8000
HOST = "0.0.0.0"

# Professional Roman-Urdu Phrases
PHRASES = {
    "emp_ack": "Update receive ho gaya. Shukriya.",
    "done_ack": "Update note kar liya. Shukriya.",
    "delay_ack": "Delay note kar liya hai."
}

# Environment Variables
WA_TOKEN = os.getenv("WA_TOKEN")
print(WA_TOKEN)
WA_PHONE_ID = os.getenv("WA_PHONE_ID")
BOSS_WA_ID = os.getenv("BOSS_WA_ID")
VERIFY_TOKEN = os.getenv("VERIFY_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
GEMINI_TEXT_MODEL = os.getenv("GEMINI_TEXT_MODEL", "gemini-1.5-pro")
GEMINI_VISION_MODEL = os.getenv("GEMINI_TEXT_MODEL", "gemini-1.5-pro")
DELIVERY_DEFAULT = os.getenv("DELIVERY_DEFAULT", "auto")
try:
    FOLLOWUP_MINUTES = int(os.getenv("FOLLOWUP_MINUTES", 30))
except ValueError:
    FOLLOWUP_MINUTES = 30

# OpenAI Client
client = OpenAI(api_key=OPENAI_API_KEY)

# --- Gemini (primary) + GPT-4o (fallback) router ---
class ModelRouter:
    def __init__(self, openai_client):
        self.client = openai_client
        self.google_key = os.getenv("GOOGLE_API_KEY") or ""
        self.gemini_text = os.getenv("GEMINI_TEXT_MODEL", "gemini-1.5-pro")
        self.gemini_vision = os.getenv("GEMINI_VISION_MODEL", "gemini-1.5-pro")
        if self.google_key:
            genai.configure(api_key=self.google_key)

    # ---- Gemini helpers ----
    def _gemini_text(self, prompt: str) -> str:
        if not self.google_key:
            raise RuntimeError("No GOOGLE_API_KEY")
        m = genai.GenerativeModel(self.gemini_text)
        r = m.generate_content(prompt)
        return (getattr(r, "text", "") or "").strip()

    def _gemini_vision(self, prompt: str, image_bytes: bytes, mime="image/jpeg") -> str:
        if not self.google_key:
            raise RuntimeError("No GOOGLE_API_KEY")
        m = genai.GenerativeModel(self.gemini_vision)
        r = m.generate_content([prompt, {"mime_type": mime, "data": image_bytes}])
        return (getattr(r, "text", "") or "").strip()

    # ---- OpenAI helpers (fallbacks) ----
    def _gpt_text(self, sys: str, user: str, model="gpt-4o") -> str:
        r = self.client.chat.completions.create(
            model=model,
            messages=[{"role":"system","content":sys},{"role":"user","content":user}],
            max_tokens=800,
        )
        return r.choices[0].message.content.strip()

    def _gpt_vision(self, sys: str, image_bytes: bytes) -> str:
        data_url = "data:image/jpeg;base64," + base64.b64encode(image_bytes).decode("utf-8")
        r = self.client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role":"system","content":sys},
                {"role":"user","content":[
                    {"type":"text","text":"Image analysis please."},
                    {"type":"image_url","image_url":{"url":data_url}}
                ]}
            ],
            max_tokens=600
        )
        return r.choices[0].message.content.strip()

    # ---- Public API ----
    def summarize_text(self, sys_style: str, user_prompt: str) -> str:
        try:
            return self._gemini_text(f"{sys_style}\n\n{user_prompt}")
        except Exception:
            try:
                return self._gpt_text(sys_style, user_prompt, model="gpt-4o")
            except Exception:
                return "Temporary analysis issue."

    def summarize_pdf_text(self, sys_style: str, pdf_text: str) -> str:
        chunk = pdf_text[:12000]
        try:
            return self._gemini_text(f"{sys_style}\n\n{chunk}")
        except Exception:
            try:
                return self._gpt_text(sys_style, chunk, model="gpt-4o")
            except Exception:
                return "Temporary PDF analysis issue."

    def analyze_image(self, sys_style: str, image_bytes: bytes) -> str:
        try:
            return self._gemini_vision(sys_style, image_bytes)
        except Exception:
            try:
                return self._gpt_vision(sys_style, image_bytes)
            except Exception:
                return "Temporary image analysis issue."

ROUTER = ModelRouter(client)

# Prompts
GLOBAL_STYLE = "Roman Urdu (Karachi), short & professional. Sirf kaam ki baat. Over-explain nahi. Agar info na mile to seedha keh do."
IMG_PROMPT = "Is tasveer ki seedhi analysis Roman-Urdu me bullets (max 10) likho. Agar text/404/UX issues nazar aayen to mention karo. Tone simple."
PDF_PROMPT = "Roman-Urdu me chhoti summary 3 headings me do: Summary / Action Items / Risks. Sirf kaam ki baat."
TEXT_PROMPT = "Boss ke sawal ka seedha jawab 1–2 lines me. Agar info na ho to batao aur ek clear next step suggest karo."
VOICE_PROMPT = "Transcript ko saf rakho; filler hatao; unclear jagah best guess."

# File Paths
STORAGE_PATHS = {
    "employees": Path("./employees.json"),
    "tasks": Path("./tasks.jsonl"),
    "events": Path("./events.jsonl"),
    "reports": Path("./reports/"),
    "reports_out": Path("./reports/out/"),
    "media": Path("./media/"),
    "seen_ids": Path("./.seen_ids.json"),
    "last_voice": Path("./last_voice.json"),
    "voice_arm": Path("./voice_arm.json")
}

# In-memory state
CAPTURE_STATE = {"on": False, "name": None, "buffer": []}
FOLLOWUP_TIMERS = {}
LAST_MEDIA = {"type": None, "id": None, "filename": None, "sender": None}
SEEN_MESSAGE_IDS = set()  # Track seen message IDs for debouncing

# --- File & Directory Setup ---
def setup_storage():
    """Create necessary files and directories if they don't exist."""
    for path in STORAGE_PATHS.values():
        if path.suffix:  # It's a file
            if not path.parent.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                if path.suffix == ".json":
                    if path.name == ".seen_ids.json":
                        path.write_text("[]", encoding="utf-8")
                    elif path.name == "last_voice.json":
                        path.write_text("{}", encoding="utf-8")
                    elif path.name == "voice_arm.json":
                        path.write_text("{}", encoding="utf-8")
                    else:
                        path.write_text("{}", encoding="utf-8")
                else:
                    path.touch()
        else:  # It's a directory
            path.mkdir(parents=True, exist_ok=True)
    
    # Load existing seen message IDs
    global SEEN_MESSAGE_IDS
    try:
        with open(STORAGE_PATHS["seen_ids"], "r", encoding="utf-8") as f:
            SEEN_MESSAGE_IDS = set(json.load(f))
    except (FileNotFoundError, json.JSONDecodeError):
        SEEN_MESSAGE_IDS = set()

def save_seen_message_id(msg_id):
    """Save a message ID to the seen set and persist to disk."""
    global SEEN_MESSAGE_IDS
    SEEN_MESSAGE_IDS.add(msg_id)
    try:
        with open(STORAGE_PATHS["seen_ids"], "w", encoding="utf-8") as f:
            json.dump(list(SEEN_MESSAGE_IDS), f, ensure_ascii=False)
    except Exception as e:
        print(f"Error saving seen IDs: {e}")

def is_message_seen(msg_id):
    """Check if a message ID has already been processed."""
    return msg_id in SEEN_MESSAGE_IDS

def now_iso():
    return datetime.now(timezone.utc).isoformat()

def save_last_voice(name, file_path):
    """Save the path and timestamp of the last voice note for an employee."""
    try:
        with open(STORAGE_PATHS["last_voice"], "r", encoding="utf-8") as f:
            last_voice_data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        last_voice_data = {}
    
    last_voice_data[name] = {
        "path": str(file_path),
        "timestamp": now_iso()
    }
    
    try:
        with open(STORAGE_PATHS["last_voice"], "w", encoding="utf-8") as f:
            json.dump(last_voice_data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Error saving last voice data: {e}")

def get_last_voice(name):
    """Get the last voice note path for an employee."""
    try:
        with open(STORAGE_PATHS["last_voice"], "r", encoding="utf-8") as f:
            last_voice_data = json.load(f)
        return last_voice_data.get(name, {}).get("path")
    except (FileNotFoundError, json.JSONDecodeError):
        return None

def get_voice_arm_state():
    """Get current voice arm state."""
    try:
        with open(STORAGE_PATHS["voice_arm"], "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"armed": False, "targets": [], "ts": None}

def set_voice_arm_state(armed, targets=None):
    """Set voice arm state."""
    state = {
        "armed": armed,
        "targets": targets or [],
        "ts": int(time.time()) if armed else None
    }
    try:
        with open(STORAGE_PATHS["voice_arm"], "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Error saving voice arm state: {e}")

def parse_name_list(names_str: str) -> list:
    """Parse comma-separated names into a list."""
    if not names_str.strip():
        return []
    
    # Split by comma, trim spaces, filter empty
    names = [name.strip() for name in names_str.split(",") if name.strip()]
    
    # Title case normalization (but keep original for exact matching)
    normalized = []
    for name in names:
        if name:
            normalized.append(name)
    
    return normalized

def get_employee_by_name(name: str, employees: dict) -> tuple:
    """Get employee data by name (case-insensitive)."""
    # First try exact match
    if name in employees:
        return name, employees[name]
    
    # Then try case-insensitive match
    for emp_name, emp_data in employees.items():
        if emp_name.lower() == name.lower():
            return emp_name, emp_data
    
    return None, None

def mask_msisdn(msisdn: str) -> str:
    """Mask MSISDN for display (e.g., 923001234567 -> 923***4567)."""
    if len(msisdn) >= 7:
        return msisdn[:3] + "***" + msisdn[-4:]
    return msisdn

def append_jsonl(path, data):
    data["timestamp"] = now_iso()
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(data, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"Error writing to {path}: {e}")

def read_jsonl(path):
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8") as f:
        return [json.loads(line) for line in f]

def load_employees():
    try:
        with open(STORAGE_PATHS["employees"], "r", encoding="utf-8") as f:
            raw = json.load(f)
            upgraded = {}
            default_pref = os.getenv("DELIVERY_DEFAULT", "auto")
            for name, val in raw.items():
                if isinstance(val, str):
                    upgraded[name] = {"msisdn": val, "pref": default_pref}
                else:
                    val.setdefault("pref", default_pref)
                    upgraded[name] = val
            return upgraded
    except (FileNotFoundError, json.JSONDecodeError):
        return {}

def deliver_to_employee(name: str, msg_text: str, override: str = None) -> dict:
    emps = load_employees()
    e = emps.get(name)
    if not e:
        return {"ok": False, "err": f"{name} not in employees.json"}
    msisdn = e["msisdn"]
    mode = (override or e.get("pref") or os.getenv("DELIVERY_DEFAULT","auto")).lower()

    if mode == "voice":
        outp = STORAGE_PATHS["media"] / f"tts_{name}_{int(time.time())}.mp3"
        ok = tts_to_file(msg_text, outp)  # your existing TTS writer (OpenAI tts-1)
        if ok:
            # Use new robust audio sending
            result = whatsapp_send_audio(msisdn, outp, mark_as_voice=True)
            if result["ok"]:
                return {"ok": True, "mode":"voice"}
            else:
                # Fallback to text on audio failure
                whatsapp_send_text(msisdn, msg_text)
                # Notify boss about fallback
                if BOSS_WA_ID:
                    whatsapp_send_text(BOSS_WA_ID, f"Voice delivery fail {name}. Text bhej diya.")
                return {"ok": True, "mode":"text_fallback"}
        # TTS failed, fallback to text
        whatsapp_send_text(msisdn, msg_text)
        return {"ok": True, "mode":"text_fallback"}

    if mode == "text":
        whatsapp_send_text(msisdn, msg_text)
        return {"ok": True, "mode":"text"}

    # auto = default to text (simple, predictable)
    whatsapp_send_text(msisdn, msg_text)
    return {"ok": True, "mode":"text_auto"}

def update_boss_number(new_boss_id):
    """Update the boss WhatsApp ID at runtime."""
    global BOSS_WA_ID
    BOSS_WA_ID = new_boss_id
    # Also update environment variable for this session
    os.environ["BOSS_WA_ID"] = new_boss_id

def save_task_record(name, title, due_text):
    task_data = {"name": name, "title": title, "due": due_text, "status": "pending"}
    append_jsonl(STORAGE_PATHS["tasks"], task_data)
    append_jsonl(STORAGE_PATHS["events"], {"kind": "TASK_SAVE", "name": name, "title": title, "due": due_text})

def mark_done_in_tasks(name, title, notes, minutes):
    tasks = read_jsonl(STORAGE_PATHS["tasks"])
    task_found = False
    updated_tasks = []
    for task in tasks:
        if task.get("name") == name and task.get("title") == title and task.get("status") == "pending":
            task["status"] = "completed"
            task["notes"] = notes
            task["minutes"] = minutes
            task["completed_at"] = now_iso()
            task_found = True
        updated_tasks.append(task)

    if not task_found:
        # Create a new task if not found (or if already completed)
        new_task = {
            "name": name, "title": title, "status": "completed",
            "notes": notes, "minutes": minutes, "completed_at": now_iso()
        }
        updated_tasks.append(new_task)
        append_jsonl(STORAGE_PATHS["events"], {"kind": "TASK_COMPLETED_NEW", "name": name, "title": title})
    else:
        append_jsonl(STORAGE_PATHS["events"], {"kind": "TASK_COMPLETED_UPDATE", "name": name, "title": title})
    
    # Rewrite the tasks.jsonl file
    # This is a simple approach. For very large files, a more efficient update might be needed.
    with open(STORAGE_PATHS["tasks"], "w", encoding="utf-8") as f:
        for task in updated_tasks:
            # Remove timestamp added by append_jsonl for consistency before rewriting
            task.pop("timestamp", None)
            f.write(json.dumps(task, ensure_ascii=False) + "\n")

def write_report(name, header, text):
    report_path = STORAGE_PATHS["reports"] / f"{name}.txt"
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    full_text = f"\n--- {timestamp} | {header} ---\n{text}\n"
    with open(report_path, "a", encoding="utf-8") as f:
        f.write(full_text)

def read_report(name, tail_chars=10000):
    report_path = STORAGE_PATHS["reports"] / f"{name}.txt"
    if not report_path.exists():
        return ""
    with open(report_path, "r", encoding="utf-8") as f:
        return f.read()[-tail_chars:]

# --- WhatsApp Helper Functions ---
def whatsapp_send_text(to_msisdn: str, text: str):
    token = os.getenv("WA_TOKEN") or ""
    phone_id = os.getenv("WA_PHONE_ID") or ""
    url = f"https://graph.facebook.com/v23.0/{phone_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to_msisdn,
        "type": "text",
        "text": {"body": text}
    }
    headers = {"Authorization": f"Bearer {token}"}
    # debug mask
    if token:
        print("WA_TOKEN(use):", token[:8] + "..." + token[-6:])
    else:
        print("WA_TOKEN(use): NONE")

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=30)
        try:
            data = resp.json()
        except Exception:
            data = {"status_code": resp.status_code, "text": resp.text}

        # log every call
        append_jsonl(STORAGE_PATHS["events"], {
            "at": now_iso(), "kind": "WA_SEND", "to": to_msisdn,
            "payload": payload, "resp": data
        })

        if resp.status_code >= 400:
            handle_whatsapp_error(data, to_msisdn)  # ALWAYS dict-like
        return data

    except requests.RequestException as e:
        # network-level error
        data = {"error": {"message": str(e), "code": -1}}
        append_jsonl(STORAGE_PATHS["events"], {
            "at": now_iso(), "kind": "WA_SEND_ERR", "to": to_msisdn, "err": str(e)
        })
        # yahan koi user-msg dubara mat bhejna
        return data

def handle_whatsapp_error(error_info, to_msisdn: str):
    # error_info kabhi dict, kabhi raw string ho sakta hai — normalize:
    if isinstance(error_info, str):
        try:
            error_info = json.loads(error_info)
        except Exception:
            error_info = {"error": {"message": error_info}}

    err = error_info.get("error", {}) or {}
    code = err.get("code")
    sub  = err.get("error_subcode")
    msg  = err.get("message") or "Unknown error"

    append_jsonl(STORAGE_PATHS["events"], {
        "at": now_iso(), "kind": "WA_ERR",
        "code": code, "subcode": sub, "message": msg
    })

    # SPECIFIC HANDLING:
    if code == 190:
        # Token expired/invalid
        # NOTE: Yahan user ko dobara whatsapp_send_text na call karo; sirf boss ko later inform karna ho to safe jagah pe karo
        print("WA ERROR 190: Token invalid/expired. Refresh WA_TOKEN.")
        return

    if code == 131047:
        # 24h session window band
        print("WA ERROR 131047: 24h session khatam. Template chahiye.")
        return

    if code == 10 or code == 200 or code == 294:  # generic permission/limit
        print(f"WA PERMISSION/LIMIT ERROR: {msg}")
        return

    # default
    print(f"WA ERROR: {code} / {sub} → {msg}")

def wa_get_media_url(media_id):
    url = f"https://graph.facebook.com/v23.0/{media_id}"
    headers = {"Authorization": f"Bearer {WA_TOKEN}"}
    try:
        response = requests.get(url, headers=headers)
        response.raise_for_status()
        return response.json().get("url")
    except requests.exceptions.RequestException:
        return None

def wa_download_media(media_id, out_path):
    media_url = wa_get_media_url(media_id)
    if not media_url:
        return None
    headers = {"Authorization": f"Bearer {WA_TOKEN}"}
    try:
        response = requests.get(media_url, headers=headers)
        response.raise_for_status()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "wb") as f:
            f.write(response.content)
        return out_path
    except requests.exceptions.RequestException:
        return None

def wa_upload_audio(file_path: Path) -> str | None:
    """Upload audio file to WhatsApp Cloud API and return media ID."""
    url = f"https://graph.facebook.com/v23.0/{WA_PHONE_ID}/media"
    headers = {"Authorization": f"Bearer {WA_TOKEN}"}
    
    try:
        with open(file_path, 'rb') as audio_file:
            files = {
                'file': (file_path.name, audio_file, detect_audio_mime(file_path))
            }
            data = {"messaging_product": "whatsapp"}
            
            response = requests.post(url, headers=headers, files=files, data=data, timeout=30)
            
            if response.status_code >= 400:
                # Log error details
                error_data = {
                    "kind": "WA_MEDIA_ERR",
                    "file": str(file_path),
                    "status": response.status_code,
                    "response": response.text,
                    "timestamp": now_iso()
                }
                try:
                    error_data["response_json"] = response.json()
                except:
                    pass
                append_jsonl(STORAGE_PATHS["events"], error_data)
                
                print(f"Audio upload failed: {response.status_code} - {response.text}")
                return None
            
            result = response.json()
            return result.get("id")
            
    except Exception as e:
        error_data = {
            "kind": "WA_MEDIA_ERR", 
            "file": str(file_path),
            "error": str(e),
            "timestamp": now_iso()
        }
        append_jsonl(STORAGE_PATHS["events"], error_data)
        print(f"Audio upload exception: {e}")
        return None

def wa_upload_media(file_path):
    url = f"https://graph.facebook.com/v23.0/{WA_PHONE_ID}/media"
    headers = {"Authorization": f"Bearer {WA_TOKEN}"}
    files = {
        'file': (file_path.name, open(file_path, 'rb'), 'application/octet-stream'),
        'messaging_product': (None, 'whatsapp')
    }
    try:
        response = requests.post(url, headers=headers, files=files)
        response.raise_for_status()
        return response.json().get("id")
    except requests.exceptions.RequestException:
        return None

def wa_send_document(to_msisdn, media_id, filename):
    url = f"https://graph.facebook.com/v23.0/{WA_PHONE_ID}/messages"
    headers = {"Authorization": f"Bearer {WA_TOKEN}", "Content-Type": "application/json"}
    payload = {
        "messaging_product": "whatsapp",
        "to": to_msisdn,
        "type": "document",
        "document": {"id": media_id, "filename": filename}
    }
    requests.post(url, headers=headers, json=payload)

def whatsapp_send_audio(to_msisdn: str, file_path: Path, mark_as_voice: bool = False) -> dict:
    """Send audio file via WhatsApp with robust error handling."""
    # Normalize MSISDN
    to_msisdn = to_msisdn.strip()
    
    # Upload audio first
    media_id = wa_upload_audio(file_path)
    if not media_id:
        return {"ok": False, "stage": "upload"}
    
    # Prepare send payload
    payload = {
        "messaging_product": "whatsapp",
        "to": to_msisdn,
        "type": "audio",
        "audio": {"id": media_id}
    }
    
    # Add voice flag if supported and requested
    if mark_as_voice:
        payload["audio"]["voice"] = True
    
    url = f"https://graph.facebook.com/v23.0/{WA_PHONE_ID}/messages"
    headers = {"Authorization": f"Bearer {WA_TOKEN}", "Content-Type": "application/json"}
    
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=30)
        
        if response.status_code >= 400:
            # Log error details
            error_data = {
                "kind": "WA_SEND_AUDIO_ERR",
                "to": to_msisdn,
                "file": str(file_path),
                "payload": payload,
                "status": response.status_code,
                "response": response.text,
                "timestamp": now_iso()
            }
            try:
                error_data["response_json"] = response.json()
            except:
                pass
            append_jsonl(STORAGE_PATHS["events"], error_data)
            
            print(f"Audio send failed: {response.status_code} - {response.text}")
            return {"ok": False, "stage": "send"}
        
        # Log success
        append_jsonl(STORAGE_PATHS["events"], {
            "kind": "WA_SEND_AUDIO",
            "to": to_msisdn,
            "file": str(file_path),
            "media_id": media_id,
            "timestamp": now_iso()
        })
        
        return {"ok": True}
        
    except Exception as e:
        error_data = {
            "kind": "WA_SEND_AUDIO_ERR",
            "to": to_msisdn,
            "file": str(file_path),
            "error": str(e),
            "timestamp": now_iso()
        }
        append_jsonl(STORAGE_PATHS["events"], error_data)
        print(f"Audio send exception: {e}")
        return {"ok": False, "stage": "send"}

def wa_send_audio(to_msisdn, media_id):
    url = f"https://graph.facebook.com/v23.0/{WA_PHONE_ID}/messages"
    headers = {"Authorization": f"Bearer {WA_TOKEN}", "Content-Type": "application/json"}
    payload = {
        "messaging_product": "whatsapp",
        "to": to_msisdn,
        "type": "audio",
        "audio": {"id": media_id}
    }
    requests.post(url, headers=headers, json=payload)

# --- OpenAI Helper Functions ---
def analyze_image_with_ai(image_path):
    try:
        with Image.open(image_path) as img:
            img = img.convert("RGB")
            if max(img.size) > 1280:
                img.thumbnail((1280, 1280))
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=92)
            img_bytes = buf.getvalue()
            raw = ROUTER.analyze_image(f"{GLOBAL_STYLE}\n{IMG_PROMPT}", img_bytes)
            lines = [ln.strip() for ln in raw.splitlines() if ln.strip()][:10]
            return "\n".join(lines) if lines else "No clear findings."
    except Exception as e:
        append_jsonl(STORAGE_PATHS["events"], {"error": "AI_ERR", "details": str(e)})
        return "Image analysis me temporary issue hai."

def analyze_pdf_with_ai(pdf_path):
    try:
        text = extract_text(pdf_path)[:12000]
        if not text.strip():
            return "PDF se text nahi mila."
        return ROUTER.summarize_pdf_text(f"{GLOBAL_STYLE}\n{PDF_PROMPT}", text)
    except Exception as e:
        append_jsonl(STORAGE_PATHS["events"], {"error": "AI_ERR", "details": str(e)})
        return "PDF analysis me temporary issue hai."


def transcribe_audio(audio_path):
    try:
        transcript = stt_from_mp3(audio_path)
        return transcript
    except Exception as e:
        append_jsonl(STORAGE_PATHS["events"], {"error": "AI_ERR", "details": str(e)})
        return "Audio transcription me temporary issue hai."

def detect_audio_mime(file_path: Path) -> str:
    """Detect MIME type for audio files based on extension."""
    ext = file_path.suffix.lower()
    mime_map = {
        ".mp3": "audio/mpeg",
        ".ogg": "audio/ogg", 
        ".opus": "audio/ogg",
        ".m4a": "audio/mp4",
        ".mp4": "audio/mp4",
        ".aac": "audio/aac"
    }
    return mime_map.get(ext, "audio/mpeg")  # Default to MP3 for generated files


def tts_to_file(text, out_path):
    try:
        result = tts_to_mp3(text, out_path)
        if result and out_path.exists() and out_path.stat().st_size < 16 * 1024 * 1024:
            return out_path
        else:
            print(f"Warning: TTS file too large or not created: {out_path}")
            return None
    except Exception as e:
        append_jsonl(STORAGE_PATHS["events"], {"error": "AI_ERR", "details": str(e)})
        return None

# --- Core Logic & Command Handling ---
def polish_to_employee(name, body):
    lines = [f"- {line.strip()}" for line in body.splitlines() if line.strip()]
    formatted_body = "\n".join(lines)
    return f"Assalam o Alaikum {name},\nNeeche assignment hai:\n{formatted_body}\n\nProgress par yahin update bhej dein.\n— RollingStones Bot"

def build_ai_summary_text(name):
    try:
        report_content = read_report(name)
        if not report_content.strip():
            return f"'{name}' ki report abhi tak submit nahi hui."
        user = "Is report ko 3–4 lines me concise executive summary Roman-Urdu me do. Kaam ki baat, direct."
        return ROUTER.summarize_text(GLOBAL_STYLE, user + "\n\n" + report_content)
    except Exception as e:
        append_jsonl(STORAGE_PATHS["events"], {"error": "AI_ERR", "details": str(e)})
        return "Report summary banane me temporary issue hai."

def make_report_pdf(name, summary_text, image_notes, pdf_notes, out_path):
    doc = SimpleDocTemplate(str(out_path))
    styles = getSampleStyleSheet()
    story = []

    story.append(Paragraph(f"<b>Report — {name}</b>", styles['h1']))
    story.append(Paragraph(f"<i>{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</i>", styles['h3']))
    story.append(Spacer(1, 0.2 * inch))

    story.append(Paragraph("<b>Executive Summary:</b>", styles['h2']))
    story.append(Paragraph(summary_text, styles['Normal']))
    story.append(Spacer(1, 0.2 * inch))

    if image_notes:
        story.append(Paragraph("<b>Image Analysis:</b>", styles['h2']))
        for note in image_notes:
            story.append(Paragraph(note, styles['Normal']))
        story.append(Spacer(1, 0.2 * inch))

    if pdf_notes:
        story.append(Paragraph("<b>PDF Analysis:</b>", styles['h2']))
        for note in pdf_notes:
            story.append(Paragraph(note, styles['Normal']))
        story.append(Spacer(1, 0.2 * inch))

    story.append(Paragraph("— RollingStones Bot", styles['Normal']))

    try:
        doc.build(story)
        return out_path
    except Exception as e:
        append_jsonl(STORAGE_PATHS["events"], {"error": "PDF_GEN_ERR", "details": str(e)})
        return None

def make_report_pdf_all(summary_per_employee, out_path):
    doc = SimpleDocTemplate(str(out_path))
    styles = getSampleStyleSheet()
    story = []

    story.append(Paragraph("<b>Combined Employee Report</b>", styles['h1']))
    story.append(Paragraph(f"<i>{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</i>", styles['h3']))
    story.append(Spacer(1, 0.2 * inch))

    for name, summary in summary_per_employee.items():
        story.append(Paragraph(f"<b>Report for {name}:</b>", styles['h2']))
        story.append(Paragraph(summary, styles['Normal']))
        story.append(Spacer(1, 0.1 * inch))
    
    story.append(Paragraph("— RollingStones Bot", styles['Normal']))

    try:
        doc.build(story)
        return out_path
    except Exception as e:
        append_jsonl(STORAGE_PATHS["events"], {"error": "PDF_GEN_ERR_ALL", "details": str(e)})
        return None

def send_pdf_to_boss(file_path, label_name):
    if not file_path or not file_path.exists():
        whatsapp_send_text(BOSS_WA_ID, f"Boss, {label_name} report file nahi mili.")
        return False
    
    medi_id = wa_upload_media(file_path)
    if medi_id:
        wa_send_document(BOSS_WA_ID, medi_id, file_path.name)
        whatsapp_send_text(BOSS_WA_ID, f"{label_name} report bhej di gai hai.")
        return True
    else:
        whatsapp_send_text(BOSS_WA_ID, f"{label_name} report upload nahi ho saki.")
        return False

def schedule_followup(name, msisdn):
    cancel_followup(name)
    def send_followup():
        whatsapp_send_text(msisdn, f"Salam {name}, apne kaam ka short update bhej dein. Shukriya.")
        del FOLLOWUP_TIMERS[name]
    
    timer = threading.Timer(FOLLOWUP_MINUTES * 60, send_followup)
    FOLLOWUP_TIMERS[name] = timer
    timer.start()

def cancel_followup(name):
    if name in FOLLOWUP_TIMERS:
        FOLLOWUP_TIMERS[name].cancel()
        del FOLLOWUP_TIMERS[name]

def handle_boss_command(text, from_msisdn):
    global CAPTURE_STATE
    
    # Log boss intent for debugging
    append_jsonl(STORAGE_PATHS["events"], {
        "kind": "BOSS_INTENT", 
        "text": text, 
        "from": from_msisdn,
        "timestamp": now_iso()
    })
    
    # A. Capture/Assign commands
    if re.match(r'^@tasks\s+(\w+)$', text, re.IGNORECASE):
        match = re.match(r'^@tasks\s+(\w+)$', text, re.IGNORECASE)
        name = match.group(1).capitalize()
        employees = load_employees()
        if name in employees:
            CAPTURE_STATE = {"on": True, "name": name, "buffer": []}
            whatsapp_send_text(from_msisdn, f"Task capture for {name} shuru. Lines bhejein. '@send' se forward karein.")
        else:
            whatsapp_send_text(from_msisdn, f"'{name}' map nahi. Use: map {name} 923XXXXXXXXX")
        return

    # A2. Multi-recipient @tasks
    if re.match(r'^@tasks\s+([^|:]+)$', text, re.IGNORECASE):
        match = re.match(r'^@tasks\s+([^|:]+)$', text, re.IGNORECASE)
        names_str = match.group(1).strip()
        
        names = parse_name_list(names_str)
        employees = load_employees()
        valid_names = []
        invalid_names = []
        
        for name in names:
            emp_name, emp_data = get_employee_by_name(name, employees)
            if emp_data:
                valid_names.append(emp_name)
            else:
                invalid_names.append(name)
        
        if valid_names:
            CAPTURE_STATE = {"on": True, "name": ", ".join(valid_names), "buffer": [], "multi": True, "targets": valid_names}
            whatsapp_send_text(from_msisdn, f"Task capture for {', '.join(valid_names)} shuru. Lines bhejein. '@send' se forward karein.")
            
            if invalid_names:
                whatsapp_send_text(from_msisdn, f"Skip: {', '.join(invalid_names)} (map nahi mile).")
        else:
            whatsapp_send_text(from_msisdn, f"Koi valid names nahi mile. Use: map <Name> 923XXXXXXXXX")
        return

    # A3. @voice command
    if re.match(r'^@voice\s+([^|:]+)$', text, re.IGNORECASE):
        match = re.match(r'^@voice\s+([^|:]+)$', text, re.IGNORECASE)
        names_str = match.group(1).strip()
        
        names = parse_name_list(names_str)
        employees = load_employees()
        valid_names = []
        invalid_names = []
        
        for name in names:
            emp_name, emp_data = get_employee_by_name(name, employees)
            if emp_data:
                valid_names.append(emp_name)
            else:
                invalid_names.append(name)
        
        if valid_names:
            set_voice_arm_state(True, valid_names)
            whatsapp_send_text(from_msisdn, f"Voice routing ON: {', '.join(valid_names)}.")
            
            if invalid_names:
                whatsapp_send_text(from_msisdn, f"Skip: {', '.join(invalid_names)} (map nahi mile).")
        else:
            whatsapp_send_text(from_msisdn, f"Koi valid names nahi mile. Use: map <Name> 923XXXXXXXXX")
        return

    if CAPTURE_STATE["on"] and re.match(r'^@send$', text, re.IGNORECASE):
        name = CAPTURE_STATE["name"]
        employees = load_employees()
        
        # Check if this is a multi-recipient task
        if CAPTURE_STATE.get("multi") and CAPTURE_STATE.get("targets"):
            targets = CAPTURE_STATE["targets"]
            body = "\n".join(CAPTURE_STATE["buffer"])
            
            sent_names = []
            skip_names = []
            
            for target_name in targets:
                if target_name in employees:
                    polished_message = polish_to_employee(target_name, body)
                    delivery_result = deliver_to_employee(target_name, polished_message)
                    if delivery_result["ok"]:
                        write_report(target_name, "BOSS -> EMPLOYEE (multi-tasks)", body)
                        schedule_followup(target_name, employees[target_name]["msisdn"])
                        sent_names.append(target_name)
                    else:
                        skip_names.append(f"{target_name} (send fail)")
                else:
                    skip_names.append(f"{target_name} (map nahi mila)")
            
            # Send confirmation
            if sent_names:
                followup_msg = f"Follow-up {FOLLOWUP_MINUTES} min baad (jahan set ho)."
                whatsapp_send_text(from_msisdn, f"Bhej diya: {', '.join(sent_names)}. {followup_msg}")
            
            if skip_names:
                whatsapp_send_text(from_msisdn, f"Skip: {', '.join(skip_names)}.")
        else:
            # Single recipient (existing logic)
            if name in employees:
                body = "\n".join(CAPTURE_STATE["buffer"])
                polished_message = polish_to_employee(name, body)
                delivery_result = deliver_to_employee(name, polished_message)
                
                if delivery_result["ok"]:
                    write_report(name, "BOSS -> EMPLOYEE (forwarded instruction)", body)
                    schedule_followup(name, employees[name]["msisdn"])
                    whatsapp_send_text(from_msisdn, f"{name} ko message bhej diya. Follow-up {FOLLOWUP_MINUTES} min baad.")
                else:
                    whatsapp_send_text(from_msisdn, f"Send fail {name}. Token/session ya mapping check karein.")
            else:
                whatsapp_send_text(from_msisdn, f"'{name}' map nahi. Use: map {name} 923XXXXXXXXX")
        
        CAPTURE_STATE = {"on": False, "name": None, "buffer": []}
        return

    # A4. Transcribe command
    if re.match(r'^transcribe\s+(\w+)\s+(yes|no)$', text, re.IGNORECASE):
        match = re.match(r'^transcribe\s+(\w+)\s+(yes|no)$', text, re.IGNORECASE)
        name = match.group(1).capitalize()
        should_transcribe = match.group(2).lower() == "yes"
        
        if should_transcribe:
            last_voice_path = get_last_voice(name)
            if last_voice_path and Path(last_voice_path).exists():
                transcript = transcribe_audio(Path(last_voice_path))
                write_report(name, "VOICE -> TRANSCRIPT (boss approved)", transcript)
                whatsapp_send_text(from_msisdn, "Transcript save ho gayi.")
            else:
                whatsapp_send_text(from_msisdn, f"{name} ki last voice nahi mili.")
        else:
            whatsapp_send_text(from_msisdn, "Ok, transcript skip.")
        return

    if CAPTURE_STATE["on"]:
        CAPTURE_STATE["buffer"].append(text)
        total_lines = len(CAPTURE_STATE["buffer"])
        whatsapp_send_text(from_msisdn, f"Line add ho gayi (total {total_lines}). '@send' bhejein.")
        return

    # B. Quick Assign (single-shot)
    if re.match(r'^assign\s+(\w+)\s*[|:]\s*(.+)$', text, re.IGNORECASE):
        match = re.match(r'^assign\s+(\w+)\s*[|:]\s*(.+)$', text, re.IGNORECASE)
        name = match.group(1).capitalize()
        message = match.group(2).strip()
        employees = load_employees()
        if name in employees:
            polished_message = polish_to_employee(name, message)
            delivery_result = deliver_to_employee(name, polished_message)
            if delivery_result["ok"]:
                write_report(name, "BOSS -> EMPLOYEE (quick assign)", message)
                schedule_followup(name, employees[name]["msisdn"])
                whatsapp_send_text(from_msisdn, f"Message {name} ko bhej diya.")
            else:
                whatsapp_send_text(from_msisdn, f"Send fail {name}. Token/session ya mapping check karein.")
        else:
            whatsapp_send_text(from_msisdn, f"'{name}' map nahi. Use: map {name} 923XXXXXXXXX")
        return

    # B2. Multi-recipient Assign
    if re.match(r'^assign\s+([^|:]+)\s*[|:]\s*(.+)$', text, re.IGNORECASE):
        match = re.match(r'^assign\s+([^|:]+)\s*[|:]\s*(.+)$', text, re.IGNORECASE)
        names_str = match.group(1).strip()
        message = match.group(2).strip()
        
        names = parse_name_list(names_str)
        if len(names) == 1:
            # Single name, handle as before
            name = names[0]
            employees = load_employees()
            if name in employees:
                polished_message = polish_to_employee(name, message)
                delivery_result = deliver_to_employee(name, polished_message)
                if delivery_result["ok"]:
                    write_report(name, "BOSS -> EMPLOYEE (quick assign)", message)
                    schedule_followup(name, employees[name]["msisdn"])
                    whatsapp_send_text(from_msisdn, f"Message {name} ko bhej diya.")
                else:
                    whatsapp_send_text(from_msisdn, f"Send fail {name}. Token/session ya mapping check karein.")
            else:
                whatsapp_send_text(from_msisdn, f"'{name}' map nahi. Use: map {name} 923XXXXXXXXX")
            return
        
        # Multi-recipient
        employees = load_employees()
        sent_names = []
        skip_names = []
        
        for name in names:
            emp_name, emp_data = get_employee_by_name(name, employees)
            if emp_data:
                polished_message = polish_to_employee(emp_name, message)
                delivery_result = deliver_to_employee(emp_name, polished_message)
                if delivery_result["ok"]:
                    write_report(emp_name, "BOSS -> EMPLOYEE (multi-assign)", message)
                    schedule_followup(emp_name, emp_data["msisdn"])
                    sent_names.append(emp_name)
                else:
                    skip_names.append(f"{name} (send fail)")
            else:
                skip_names.append(f"{name} (map nahi mila)")
        
        # Send confirmation
        if sent_names:
            followup_msg = f"Follow-up {FOLLOWUP_MINUTES} min baad (jahan set ho)."
            whatsapp_send_text(from_msisdn, f"Bhej diya: {', '.join(sent_names)}. {followup_msg}")
        
        if skip_names:
            whatsapp_send_text(from_msisdn, f"Skip: {', '.join(skip_names)}.")
        return

    # B3. Multi-recipient Ask
    if re.match(r'^ask\s+([^|:]+)\s+(.+)$', text, re.IGNORECASE):
        match = re.match(r'^ask\s+([^|:]+)\s+(.+)$', text, re.IGNORECASE)
        names_str = match.group(1).strip()
        question = match.group(2).strip()
        
        names = parse_name_list(names_str)
        employees = load_employees()
        sent_names = []
        skip_names = []
        
        for name in names:
            emp_name, emp_data = get_employee_by_name(name, employees)
            if emp_data:
                message = f"Boss ne poocha: \"{question}\" — Meharbani apna short update bhej dein."
                delivery_result = deliver_to_employee(emp_name, message)
                if delivery_result["ok"]:
                    schedule_followup(emp_name, emp_data["msisdn"])
                    sent_names.append(emp_name)
                else:
                    skip_names.append(f"{name} (send fail)")
            else:
                skip_names.append(f"{name} (map nahi mila)")
        
        # Send confirmation
        if sent_names:
            followup_msg = f"Follow-up {FOLLOWUP_MINUTES} min baad (jahan set ho)."
            whatsapp_send_text(from_msisdn, f"Bhej diya: {', '.join(sent_names)}. {followup_msg}")
        
        if skip_names:
            whatsapp_send_text(from_msisdn, f"Skip: {', '.join(skip_names)}.")
        return

    # B4. Multi-recipient Status
    if re.match(r'^status\s+([^|:]+)$', text, re.IGNORECASE):
        match = re.match(r'^status\s+([^|:]+)$', text, re.IGNORECASE)
        names_str = match.group(1).strip()
        
        names = parse_name_list(names_str)
        employees = load_employees()
        sent_names = []
        skip_names = []
        
        for name in names:
            emp_name, emp_data = get_employee_by_name(name, employees)
            if emp_data:
                message = "Kaam ka status?"
                delivery_result = deliver_to_employee(emp_name, message)
                if delivery_result["ok"]:
                    schedule_followup(emp_name, emp_data["msisdn"])
                    sent_names.append(emp_name)
                else:
                    skip_names.append(f"{name} (send fail)")
            else:
                skip_names.append(f"{name} (map nahi mila)")
        
        # Send confirmation
        if sent_names:
            followup_msg = f"Follow-up {FOLLOWUP_MINUTES} min baad (jahan set ho)."
            whatsapp_send_text(from_msisdn, f"Bhej diya: {', '.join(sent_names)}. {followup_msg}")
        
        if skip_names:
            whatsapp_send_text(from_msisdn, f"Skip: {', '.join(skip_names)}.")
        return

    # B5. Multi-recipient Followup
    if re.match(r'^followup\s+([^|:]+)$', text, re.IGNORECASE):
        match = re.match(r'^followup\s+([^|:]+)$', text, re.IGNORECASE)
        names_str = match.group(1).strip()
        
        names = parse_name_list(names_str)
        employees = load_employees()
        sent_names = []
        skip_names = []
        
        for name in names:
            emp_name, emp_data = get_employee_by_name(name, employees)
            if emp_data:
                message = f"Salam {emp_name}, apne kaam ka short update bhej dein. Shukriya."
                delivery_result = deliver_to_employee(emp_name, message)
                if delivery_result["ok"]:
                    schedule_followup(emp_name, emp_data["msisdn"])
                    sent_names.append(emp_name)
                else:
                    skip_names.append(f"{name} (send fail)")
            else:
                skip_names.append(f"{name} (map nahi mila)")
        
        # Send confirmation
        if sent_names:
            followup_msg = f"Follow-up {FOLLOWUP_MINUTES} min baad (jahan set ho)."
            whatsapp_send_text(from_msisdn, f"Bhej diya: {', '.join(sent_names)}. {followup_msg}")
        
        if skip_names:
            whatsapp_send_text(from_msisdn, f"Skip: {', '.join(skip_names)}.")
        return

    # C. Ask / Status Check (natural language)
    ask_patterns = [
        r'^ask\s+(\w+)\s+(.+)$',
        r'^status\s+(\w+)$',
        r'^pooch\s+(\w+)\s+(.+)$',
        r'^(\w+)\s+se\s+pooch[yi]*\s+(.+)$',
        r'^(\w+)\s+ka\s+status\s+pooch[yi]*$',
        r'^(\w+)\s+se\s+pooch[yi]*\s+kaam\s+hua\s+ya\s+nah\??$'
    ]
    
    for pattern in ask_patterns:
        match = re.match(pattern, text, re.IGNORECASE)
        if match:
            if len(match.groups()) == 2:
                name = match.group(1).capitalize()
                question = match.group(2).strip()
            else:
                name = match.group(1).capitalize()
                question = "kaam ka status?"
            
            employees = load_employees()
            if name in employees:
                message = f"Boss ne poocha: \"{question}\" — Meharbani apna short update bhej dein."
                delivery_result = deliver_to_employee(name, message)
                if delivery_result["ok"]:
                    schedule_followup(name, employees[name]["msisdn"])
                    whatsapp_send_text(from_msisdn, f"Message {name} ko bhej diya.")
                else:
                    whatsapp_send_text(from_msisdn, f"Send fail {name}. Token/session ya mapping check karein.")
            else:
                whatsapp_send_text(from_msisdn, f"'{name}' map nahi. Use: map {name} 923XXXXXXXXX")
            return

    # D. Contact / Number
    if re.match(r'^(?:number|contact)\s+(\w+)$', text, re.IGNORECASE):
        match = re.match(r'^(?:number|contact)\s+(\w+)$', text, re.IGNORECASE)
        name = match.group(1).capitalize()
        employees = load_employees()
        if name in employees:
            whatsapp_send_text(from_msisdn, f"{name}: {employees[name]['msisdn']}")
        else:
            whatsapp_send_text(from_msisdn, f"'{name}' map nahi. Use: map {name} 923XXXXXXXXX")
        return

    # E. Delivery Preference
    if re.match(r'^pref\s+(\w+)\s+(text|voice|auto)$', text, re.IGNORECASE):
        match = re.match(r'^pref\s+(\w+)\s+(text|voice|auto)$', text, re.IGNORECASE)
        name = match.group(1).capitalize()
        pref = match.group(2).lower()
        
        employees = load_employees()
        if name not in employees:
            whatsapp_send_text(from_msisdn, f"'{name}' map nahi. Use: map {name} 923XXXXXXXXX")
            return
        
        employees[name]["pref"] = pref
        try:
            with open(STORAGE_PATHS["employees"], "w", encoding="utf-8") as f:
                json.dump(employees, f, ensure_ascii=False, indent=2)
            whatsapp_send_text(from_msisdn, f"{name} ki preference '{pref}' set ho gayi.")
        except Exception as e:
            whatsapp_send_text(from_msisdn, f"Preference save karne me issue: {e}")
        return

    # F. Mapping
    if re.match(r'^map\s+(\w+)\s+(\d+)$', text, re.IGNORECASE):
        match = re.match(r'^map\s+(\w+)\s+(\d+)$', text, re.IGNORECASE)
        name = match.group(1).capitalize()
        msisdn = match.group(2).strip()
        employees = load_employees()
        employees[name] = {"msisdn": msisdn, "pref": os.getenv("DELIVERY_DEFAULT", "auto")}
        
        try:
            with open(STORAGE_PATHS["employees"], "w", encoding="utf-8") as f:
                json.dump(employees, f, ensure_ascii=False, indent=2)
            whatsapp_send_text(from_msisdn, f"{name} ko {msisdn} se map kar diya gaya hai.")
        except Exception as e:
            whatsapp_send_text(from_msisdn, f"Mapping save karne me issue: {e}")
        return

    # G. Voice Forward
    if re.match(r'^forward\s+(?:last\s+)?voice\s+(\w+)$', text, re.IGNORECASE):
        match = re.match(r'^forward\s+(?:last\s+)?voice\s+(\w+)$', text, re.IGNORECASE)
        name = match.group(1).capitalize()
        last_voice_path = get_last_voice(name)
        
        if not last_voice_path or not Path(last_voice_path).exists():
            whatsapp_send_text(from_msisdn, f"{name} ke last voice ka record nahi mila.")
            return
        
        voice_file = Path(last_voice_path)
        result = whatsapp_send_audio(from_msisdn, voice_file, mark_as_voice=True)
        if result["ok"]:
            whatsapp_send_text(from_msisdn, f"Voice note {name} ko bhej di gai hai.")
        else:
            if result["stage"] == "upload":
                whatsapp_send_text(from_msisdn, "Audio upload fail. Token ya MIME check karein.")
            else:
                whatsapp_send_text(from_msisdn, "Send fail. Session/testers ya permission check karein.")
        return

    # H. Reports
    if re.match(r'^report\s+(\w+)\s+(text|pdf|voice)$', text, re.IGNORECASE):
        match = re.match(r'^report\s+(\w+)\s+(text|pdf|voice)$', text, re.IGNORECASE)
        name = match.group(1).capitalize()
        report_format = match.group(2).lower()
        
        employees = load_employees()
        if name not in employees:
            whatsapp_send_text(from_msisdn, f"'{name}' map nahi. Use: map {name} 923XXXXXXXXX")
            return

        if report_format == "text":
            summary = build_ai_summary_text(name)
            whatsapp_send_text(from_msisdn, summary)
        elif report_format == "pdf":
            summary = build_ai_summary_text(name)
            report_content = read_report(name)
            image_notes = re.findall(r"IMAGE -> ANALYSIS\n(.*?)(?=\n---|\Z)", report_content, re.DOTALL)[-3:]
            pdf_notes = re.findall(r"PDF -> ANALYSIS:.*?\n(.*?)(?=\n---|\Z)", report_content, re.DOTALL)[-3:]
            
            out_path = STORAGE_PATHS["reports_out"] / f"{name}_report_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf"
            if make_report_pdf(name, summary, image_notes, pdf_notes, out_path):
                send_pdf_to_boss(out_path, name)
            else:
                whatsapp_send_text(from_msisdn, f"{name} ki PDF report banane me issue hai.")
        elif report_format == "voice":
            summary = build_ai_summary_text(name)
            tts_path = STORAGE_PATHS["reports_out"] / f"{name}_report_{datetime.now().strftime('%Y%m%d_%H%M')}.mp3"
            if tts_to_file(summary, tts_path):
                result = whatsapp_send_audio(from_msisdn, tts_path, mark_as_voice=False)
                if result["ok"]:
                    whatsapp_send_text(from_msisdn, f"{name} ki summary voice note me bhej di gai hai.")
                else:
                    if result["stage"] == "upload":
                        whatsapp_send_text(from_msisdn, "Audio upload fail. Token ya MIME check karein.")
                    else:
                        whatsapp_send_text(from_msisdn, "Send fail. Session/testers ya permission check karein.")
            else:
                whatsapp_send_text(from_msisdn, "Voice summary banane me issue hai.")
        return

    # H2. Combined Reports (all employees)
    if re.match(r'^report\s+all\s+(text|pdf)$', text, re.IGNORECASE):
        match = re.match(r'^report\s+all\s+(text|pdf)$', text, re.IGNORECASE)
        report_format = match.group(1).lower()
        employees = load_employees()
        
        if report_format == "text":
            all_summaries = {}
            for name in employees.keys():
                summary = build_ai_summary_text(name)
                all_summaries[name] = summary
            
            combined_text = "\n\n".join([f"--- {name} ---\n{summary}" for name, summary in all_summaries.items()])
            for i in range(0, len(combined_text), 3500):
                whatsapp_send_text(from_msisdn, combined_text[i:i+3500])
            whatsapp_send_text(from_msisdn, "Combined text reports bhej di gai hain.")
        elif report_format == "pdf":
            all_summaries = {}
            for name in employees.keys():
                summary = build_ai_summary_text(name)
                all_summaries[name] = summary
            
            out_path = STORAGE_PATHS["reports_out"] / f"combined_report_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf"
            if make_report_pdf_all(all_summaries, out_path):
                send_pdf_to_boss(out_path, "Combined")
            else:
                whatsapp_send_text(from_msisdn, "Combined PDF report banane me issue hai.")
        return

    # I. Boss Identity
    if re.match(r'^setboss\s+(\d+)$', text, re.IGNORECASE):
        match = re.match(r'^setboss\s+(\d+)$', text, re.IGNORECASE)
        new_boss_id = match.group(1).strip()
        update_boss_number(new_boss_id)
        whatsapp_send_text(from_msisdn, f"Boss number set ho gaya: {new_boss_id}. Ab aap commands use kar sakte hain.")
        whatsapp_send_text(new_boss_id, "Aap ko boss ke tor par confirm kar diya gaya hai.")
        return

    # J. Docs command
    if re.match(r'^docs?$', text, re.IGNORECASE):
        docs_text = """Bot Use – Shortcut

assign Hira, Ali | Banner fix
ask Hira Kaam hua?
@tasks Ali … @send
@voice Hira (then send audio)
report Ali pdf|text|voice
employees, pref Ali voice

Agar voice aayegi to aap se poochun ga: transcript chahiye?"""
        whatsapp_send_text(from_msisdn, docs_text)
        return

    # K. Employees list
    if re.match(r'^employees?$', text, re.IGNORECASE):
        employees = load_employees()
        if not employees:
            whatsapp_send_text(from_msisdn, "Koi employees map nahi hain. Use: map <Name> <msisdn>")
            return
        
        employee_list = []
        for name, data in employees.items():
            masked_msisdn = mask_msisdn(data["msisdn"])
            pref = data.get("pref", "auto")
            employee_list.append(f"{name} — {masked_msisdn} — pref: {pref}")
        
        response = "Employees:\n" + "\n".join(employee_list)
        whatsapp_send_text(from_msisdn, response)
        return

    # L. Followup command
    if re.match(r'^followup\s+(\w+)$', text, re.IGNORECASE):
        match = re.match(r'^followup\s+(\w+)$', text, re.IGNORECASE)
        name = match.group(1).capitalize()
        employees = load_employees()
        if name in employees:
            whatsapp_send_text(employees[name]["msisdn"], f"Salam {name}, apne kaam ka short update bhej dein. Shukriya.")
            schedule_followup(name, employees[name]["msisdn"])
            whatsapp_send_text(from_msisdn, f"{name} ko follow-up ping bhej diya hai.")
        else:
            whatsapp_send_text(from_msisdn, f"'{name}' map nahi. Use: map {name} 923XXXXXXXXX")
        return


def handle_employee_message(text, from_msisdn, sender_name):
    cancel_followup(sender_name)
    
    if text.lower().startswith("done"):
        # Handle done command
        parts = re.match(r"done\s+(.*?)(?:\s+\|\s+notes:\s*(.*?))?(?:\s+\|\s+time:\s*(\d+))?", text.lower())
        if parts:
            title = parts.group(1).strip() if parts.group(1) else "Untitled Task"
            notes = parts.group(2).strip() if parts.group(2) else "No notes provided."
            minutes = int(parts.group(3)) if parts.group(3) else 0
            mark_done_in_tasks(sender_name, title, notes, minutes)
            write_report(sender_name, "EMPLOYEE -> UPDATE (DONE)", text)
            whatsapp_send_text(from_msisdn, PHRASES["done_ack"])
            whatsapp_send_text(BOSS_WA_ID, f"Update from {sender_name} (Done):\nTitle: {title}\nNotes: {notes}\nTime: {minutes} min\nOriginal message: {text}")
        else:
            whatsapp_send_text(from_msisdn, "Done command ka format sahi nahi hai. Example: Done Task Title | notes: abc | time: 30")
    elif text.lower().startswith("delay"):
        # Handle delay command
        parts = re.match(r"delay\s+(.*?)(?:\s+\|\s+reason:\s*(.*?))?", text.lower())
        if parts:
            title = parts.group(1).strip() if parts.group(1) else "Untitled Task"
            reason = parts.group(2).strip() if parts.group(2) else "No reason provided."
            write_report(sender_name, "EMPLOYEE -> UPDATE (DELAY)", text)
            whatsapp_send_text(from_msisdn, PHRASES["delay_ack"])
            whatsapp_send_text(BOSS_WA_ID, f"Update from {sender_name} (Delay):\nTask: {title}\nReason: {reason}\nOriginal message: {text}")
        else:
            whatsapp_send_text(from_msisdn, "Delay command ka format sahi nahi hai. Example: Delay Task Title | reason: abc")
    else:
        # General update
        write_report(sender_name, "EMPLOYEE -> UPDATE", text)
        whatsapp_send_text(from_msisdn, PHRASES["emp_ack"])
        whatsapp_send_text(BOSS_WA_ID, f"Update from {sender_name}:\n{text}")

def handle_media(media_type, media_id, from_msisdn, sender_name, mime_type=None, filename=None):
    global LAST_MEDIA
    date_str = datetime.now().strftime("%Y-%m-%d")
    ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    media_dir = STORAGE_PATHS["media"] / sender_name / date_str
    
    if media_type == "image":
        ext = ".jpg"
        ack_msg = "Image receive ho gai."
        file_path = wa_download_media(media_id, media_dir / f"image_{ts_str}{ext}")
        if file_path:
            analysis = analyze_image_with_ai(file_path)
            write_report(sender_name, "IMAGE -> ANALYSIS", analysis)
            whatsapp_send_text(BOSS_WA_ID, f"Image receive hui {sender_name} se. Analysis:\n{analysis}")
            LAST_MEDIA = {"type": "image", "id": media_id, "filename": file_path.name, "sender": sender_name}
        else:
            ack_msg = "Image download nahi ho saki. Temporary issue."
            append_jsonl(STORAGE_PATHS["events"], {"error": "MEDIA_ERR", "details": "Image download failed"})
    elif media_type == "document":
        ext = Path(filename).suffix if filename else ".bin"
        ack_msg = "Document receive ho gaya."
        file_path = wa_download_media(media_id, media_dir / f"doc_{ts_str}{ext}")
        if file_path:
            if file_path.suffix.lower() == ".pdf":
                analysis = analyze_pdf_with_ai(file_path)
                write_report(sender_name, f"PDF -> ANALYSIS: {filename}", analysis)
                whatsapp_send_text(BOSS_WA_ID, f"PDF receive hui {sender_name} se. Analysis:\n{filename}")
                LAST_MEDIA = {"type": "document", "id": media_id, "filename": file_path.name, "sender": sender_name}
            else:
                write_report(sender_name, f"DOCUMENT RECEIVED: {filename}", "")
                whatsapp_send_text(BOSS_WA_ID, f"Document receive hua {sender_name} se: {filename}")
                LAST_MEDIA = {"type": "document", "id": media_id, "filename": file_path.name, "sender": sender_name}
        else:
            ack_msg = "Document download nahi ho saka. Temporary issue."
            append_jsonl(STORAGE_PATHS["events"], {"error": "MEDIA_ERR", "details": "Document download failed"})
    elif media_type == "audio":
        ext = ".ogg" # WhatsApp voice notes are typically ogg
        ack_msg = "Voice note receive ho gaya."
        file_path = wa_download_media(media_id, media_dir / f"audio_{ts_str}{ext}")
        if file_path:
            # Save this as the last voice note for this employee
            save_last_voice(sender_name, file_path)
            
            # Check if this is from an employee (not boss)
            if BOSS_WA_ID and from_msisdn != BOSS_WA_ID:
                # Forward voice to boss
                result = whatsapp_send_audio(BOSS_WA_ID, file_path, mark_as_voice=True)
                if result["ok"]:
                    # Ask boss about transcription
                    whatsapp_send_text(BOSS_WA_ID, f"{sender_name} ki voice aayi. Kya transcript chahiye? Reply: `transcribe {sender_name} yes` ya `transcribe {sender_name} no`.")
                else:
                    whatsapp_send_text(BOSS_WA_ID, f"{sender_name} ki voice forward nahi ho saki.")
            
            # Always transcribe and save for the employee
            transcript = transcribe_audio(file_path)
            write_report(sender_name, "VOICE -> TRANSCRIPT", transcript)
            LAST_MEDIA = {"type": "audio", "id": media_id, "filename": file_path.name, "sender": sender_name}
        else:
            ack_msg = "Voice note download nahi ho saka. Temporary issue."
            append_jsonl(STORAGE_PATHS["events"], {"error": "MEDIA_ERR", "details": "Audio download failed"})

    whatsapp_send_text(from_msisdn, ack_msg)

# --- HTTP Server ---
class WebhookHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        parsed_path = urlparse(self.path)
        query = parse_qs(parsed_path.query)
        
        if parsed_path.path == "/webhook":
            if ('hub.mode' in query and 'hub.verify_token' in query and
                    query['hub.mode'][0] == 'subscribe' and
                    query['hub.verify_token'][0] == VERIFY_TOKEN):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(query['hub.challenge'][0].encode())
            else:
                self.send_response(403)
                self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path == "/webhook":
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data)
            
            append_jsonl(STORAGE_PATHS["events"], {"direction": "in", "payload": data})

            if 'entry' in data and data['entry']:
                for entry in data['entry']:
                    for change in entry.get('changes', []):
                        if 'messages' in change.get('value', {}):
                            for message in change['value']['messages']:
                                self.process_message(message)
            
            self.send_response(200)
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def process_message(self, message):
        from_msisdn = message.get('from')
        msg_type = message.get('type')
        msg_id = message.get('id')

        # Debug logging
        print(f"Message from {from_msisdn}, type: {msg_type}")

        # Check for duplicate messages
        if msg_id and is_message_seen(msg_id):
            print("Duplicate message detected, skipping")
            return
        
        # Mark message as seen
        if msg_id:
            save_seen_message_id(msg_id)

        employees = load_employees()
        sender_name = None
        sender_info = None
        for name, info in employees.items():
            if info["msisdn"] == from_msisdn:
                sender_name = name
                sender_info = info
                break
        is_boss = (from_msisdn == BOSS_WA_ID)

        if not is_boss and sender_name:
            # Always notify boss with mapped name and number
            whatsapp_send_text(BOSS_WA_ID, f"Message received from {sender_name} ({from_msisdn})")
            # Confirm to employee
            whatsapp_send_text(from_msisdn, f"Assalam o Alaikum {sender_name}, aapka message receive ho gaya hai. Har step par guidance milegi.")
            # Proceed with employee message handling
            if msg_type == 'text':
                text = message['text']['body']
                handle_employee_message(text, from_msisdn, sender_name)
            elif msg_type in ['image', 'document', 'audio', 'voice']:
                if msg_type == 'voice':
                    msg_type = 'audio'
                medi_id = message[msg_type]['id']
                mime_type = message[msg_type].get('mime_type')
                filename = message[msg_type].get('filename')
                handle_media(msg_type, medi_id, from_msisdn, sender_name, mime_type, filename)
            return

        if not is_boss and not sender_name:
            # Unknown sender, ask for clarification
            whatsapp_send_text(BOSS_WA_ID, f"Unknown sender {from_msisdn}. Please map this number to a name for best experience.")
            whatsapp_send_text(from_msisdn, "Aapka number system me map nahi hai. Meharbani se apna naam confirm karein.")
            return

        if is_boss:
            if msg_type == 'text':
                text = message['text']['body']
                handle_boss_command(text, from_msisdn)
                voice_arm_state = get_voice_arm_state()
                if voice_arm_state.get("armed"):
                    set_voice_arm_state(False)
            elif msg_type in ['image', 'document', 'audio', 'voice']:
                if msg_type == 'voice':
                    msg_type = 'audio'
                medi_id = message[msg_type]['id']
                mime_type = message[msg_type].get('mime_type')
                filename = message[msg_type].get('filename')
                handle_media(msg_type, medi_id, from_msisdn, "Boss", mime_type, filename)
        elif msg_type in ['image', 'document', 'audio', 'voice']:
            # Normalize voice/audio types
            if msg_type == 'voice':
                msg_type = 'audio'  # Treat voice as audio for processing
            
            medi_id = message[msg_type]['id']
            mime_type = message[msg_type].get('mime_type')
            filename = message[msg_type].get('filename')
            handle_media(msg_type, medi_id, from_msisdn, sender_name, mime_type, filename)
            
            # Check if boss sent audio and voice arm is active
            if is_boss and msg_type == 'audio':
                voice_arm_state = get_voice_arm_state()
                if voice_arm_state.get("armed") and voice_arm_state.get("targets"):
                    # Download the audio first
                    date_str = datetime.now().strftime("%Y-%m-%d")
                    ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
                    media_dir = STORAGE_PATHS["media"] / "boss" / date_str
                    file_path = wa_download_media(medi_id, media_dir / f"boss_audio_{ts_str}.ogg")
                    
                    if file_path:
                        targets = voice_arm_state["targets"]
                        sent_names = []
                        skip_names = []
                        
                        for target_name in targets:
                            if target_name in employees:
                                result = whatsapp_send_audio(employees[target_name]["msisdn"], file_path, mark_as_voice=True)
                                if result["ok"]:
                                    sent_names.append(target_name)
                                else:
                                    skip_names.append(f"{target_name} (send fail)")
                            else:
                                skip_names.append(f"{target_name} (map nahi mila)")
                        
                        # Send confirmation and disarm
                        if sent_names:
                            whatsapp_send_text(from_msisdn, f"Voice routing OFF. Bhej diya: {', '.join(sent_names)}.")
                        
                        if skip_names:
                            whatsapp_send_text(from_msisdn, f"Skip: {', '.join(skip_names)}.")
                        
                        set_voice_arm_state(False)
                    else:
                        whatsapp_send_text(from_msisdn, "Voice routing fail. Audio download nahi hua.")
                        set_voice_arm_state(False)

def main():
    global BOSS_WA_ID
    
    if not all([WA_TOKEN, WA_PHONE_ID, BOSS_WA_ID]):
        warnings.warn("Warning: One or more required environment variables (WA_TOKEN, WA_PHONE_ID, BOSS_WA_ID) are missing.")
    
    setup_storage()
    
    print(f"Boss WhatsApp ID: {BOSS_WA_ID}")
    print("New commands: setboss, map, pref, forward voice, report <Name> voice")
    print("Multi-recipient: assign Hira,Ali | message, ask Hira,Ali question, status Hira,Ali")
    print("Voice routing: @voice Hira,Ali (then send audio), transcribe <Name> yes/no")
    print("Docs: docs, employees")
    print("NOTE: Dev mode me sirf test numbers ko messages jaate hain. WhatsApp App → Phone numbers → Add tester.")
    
    with socketserver.TCPServer((HOST, PORT), WebhookHandler) as httpd:
        print(f"Listening on http://{HOST}:{PORT} (POST/GET /webhook)")
        httpd.serve_forever()

if __name__ == "__main__":
    main()
