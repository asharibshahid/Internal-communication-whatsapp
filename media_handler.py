from .storage import STORAGE_PATHS, append_jsonl, now_iso
from .reports import write_report
from .ai_router import ROUTER
from .whatsapp_api import whatsapp_send_text, whatsapp_send_audio
from .config import BOSS_WA_ID
from pathlib import Path
from datetime import datetime



from PIL import Image
from pdfminer.high_level import extract_text
from .ai_router import ROUTER
from .elevenlabs_api import elevenlabs_stt

def analyze_image_with_ai(image_path):
	with Image.open(image_path) as img:
		img = img.convert("RGB")
		if max(img.size) > 1280:
			img.thumbnail((1280, 1280))
		import io
		buf = io.BytesIO()
		img.save(buf, "JPEG", quality=92)
		img_bytes = buf.getvalue()
		raw = ROUTER.analyze_image("Roman Urdu (Karachi), short & professional.", img_bytes)
		lines = [ln.strip() for ln in raw.splitlines() if ln.strip()][:10]
		return "\n".join(lines) if lines else "No clear findings."

def analyze_pdf_with_ai(pdf_path):
	text = extract_text(pdf_path)[:12000]
	if not text.strip():
		return "PDF se text nahi mila."
	return ROUTER.summarize_pdf_text("Roman Urdu (Karachi), short & professional.", text)

def transcribe_audio(audio_path):
	return elevenlabs_stt(audio_path)
