import json
import time
from pathlib import Path
from datetime import datetime, timezone


import utils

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

SEEN_MESSAGE_IDS = set()


def setup_storage():
    for path in STORAGE_PATHS.values():
        if hasattr(path, 'suffix') and path.suffix:
            if not path.parent.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                if path.suffix == ".json":
                    path.write_text("{}", encoding="utf-8")
                else:
                    path.touch()
        else:
            path.mkdir(parents=True, exist_ok=True)

def load_seen_ids():
    try:
        with open(STORAGE_PATHS["seen_ids"], "r", encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()
