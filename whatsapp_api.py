import os
import requests
from pathlib import Path
from mimetypes import guess_type
from dotenv import load_dotenv

load_dotenv(override=True)

WA_TOKEN = os.getenv("WA_TOKEN")
WA_PHONE_ID = os.getenv("WA_PHONE_ID")
BOSS_WA_ID = os.getenv("BOSS_WA_ID")

import storage
import utils

API_BASE = "https://graph.facebook.com/v19.0"


def whatsapp_send_text(to_msisdn: str, text: str):
    url = f"{API_BASE}/{WA_PHONE_ID}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to_msisdn,
        "type": "text",
        "text": {"body": text}
    }
    headers = {"Authorization": f"Bearer {WA_TOKEN}"}
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=30)
        try:
            resp_data = resp.json()
        except Exception:
            resp_data = {"text": resp.text}
        utils.append_jsonl(storage.STORAGE_PATHS["events"], {
            "at": utils.now_iso(), "kind": "WA_SEND", "to": to_msisdn,
            "payload": payload, "resp": resp_data
        })
        return resp_data
    except Exception as e:
        utils.append_jsonl(storage.STORAGE_PATHS["events"], {
            "at": utils.now_iso(), "kind": "WA_SEND_ERR", "to": to_msisdn, "err": str(e)
        })
        return {"error": str(e)}


def upload_media(file_path: Path, mime: str | None = None) -> str | None:
    url = f"{API_BASE}/{WA_PHONE_ID}/media"
    headers = {"Authorization": f"Bearer {WA_TOKEN}"}
    if mime is None:
        mime = guess_type(str(file_path))[0] or "application/octet-stream"
    with open(file_path, 'rb') as f:
        files = {
            'file': (file_path.name, f, mime),
            'messaging_product': (None, 'whatsapp')
        }
        response = requests.post(url, headers=headers, files=files, timeout=60)
    if response.ok:
        try:
            return response.json().get("id")
        except Exception:
            return None
    return None


def send_audio_id(to_msisdn: str, media_id: str, mark_as_voice: bool = False):
    url_msg = f"{API_BASE}/{WA_PHONE_ID}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to_msisdn,
        "type": "audio",
        "audio": {"id": media_id}
    }
    if mark_as_voice:
        payload["audio"]["voice"] = True
    headers = {
        "Authorization": f"Bearer {WA_TOKEN}",
        "Content-Type": "application/json"
    }
    try:
        resp = requests.post(url_msg, headers=headers, json=payload, timeout=30)
        utils.append_jsonl(storage.STORAGE_PATHS["events"], {
            "kind": "WA_SEND_AUDIO", "to": to_msisdn, "media_id": media_id, "timestamp": utils.now_iso()
        })
        return {"ok": resp.ok}
    except Exception as e:
        utils.append_jsonl(storage.STORAGE_PATHS["events"], {
            "kind": "WA_SEND_AUDIO_ERR", "to": to_msisdn, "media_id": media_id, "error": str(e), "timestamp": utils.now_iso()
        })
        return {"ok": False, "error": str(e)}


def whatsapp_send_audio(to_msisdn: str, file_path: Path, mark_as_voice: bool = False):
    media_id = upload_media(Path(file_path))
    if not media_id:
        return {"ok": False, "stage": "upload"}
    return send_audio_id(to_msisdn, media_id, mark_as_voice=mark_as_voice)


def send_meta_voice(to_msisdn: str, file_path: Path):
    return whatsapp_send_audio(to_msisdn, Path(file_path), mark_as_voice=True)


def send_meta_document(to_msisdn: str, file_path: Path, caption: str = ""):
    file_path = Path(file_path)
    mime = guess_type(str(file_path))[0] or "application/octet-stream"
    media_id = upload_media(file_path, mime=mime)
    if not media_id:
        return {"ok": False, "stage": "upload"}
    url = f"{API_BASE}/{WA_PHONE_ID}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to_msisdn,
        "type": "document",
        "document": {"id": media_id, "caption": caption, "filename": file_path.name}
    }
    headers = {"Authorization": f"Bearer {WA_TOKEN}", "Content-Type": "application/json"}
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=30)
        utils.append_jsonl(storage.STORAGE_PATHS["events"], {
            "at": utils.now_iso(), "kind": "WA_SEND_DOC", "to": to_msisdn, "file": str(file_path)
        })
        return {"ok": resp.ok}
    except Exception as e:
        utils.append_jsonl(storage.STORAGE_PATHS["events"], {
            "at": utils.now_iso(), "kind": "WA_SEND_DOC_ERR", "to": to_msisdn, "file": str(file_path), "error": str(e)
        })
        return {"ok": False, "error": str(e)}


def download_media(media_id: str, out_path: Path) -> Path | None:
    # Step 1: get media URL
    info_url = f"{API_BASE}/{media_id}"
    headers = {"Authorization": f"Bearer {WA_TOKEN}"}
    r = requests.get(info_url, headers=headers, timeout=30)
    if not r.ok:
        return None
    media_url = r.json().get("url")
    if not media_url:
        return None
    # Step 2: download binary
    rb = requests.get(media_url, headers=headers, timeout=60)
    if not rb.ok:
        return None
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(rb.content)
    return out_path


def handle_whatsapp_error(error_info, to_msisdn: str):
    err = error_info.get("error", {}) or {}
    code = err.get("code")
    sub = err.get("error_subcode")
    msg = err.get("message") or "Unknown error"
    utils.append_jsonl(storage.STORAGE_PATHS["events"], {
        "at": utils.now_iso(), "kind": "WA_ERR", "code": code, "subcode": sub, "message": msg
    })
    if code == 190:
        whatsapp_send_text(BOSS_WA_ID, "WhatsApp token expired. Kindly refresh.")
    elif code == 131047:
        whatsapp_send_text(BOSS_WA_ID, "24h session khatam. Template chahiye.")
    else:
        whatsapp_send_text(BOSS_WA_ID, f"WhatsApp error: {msg}")


# Backwards-compatible aliases expected in other modules
send_text = whatsapp_send_text
send_audio = lambda to_msisdn, media_id: send_audio_id(to_msisdn, media_id)
