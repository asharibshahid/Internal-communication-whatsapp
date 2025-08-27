import json
from .config import PHRASES, FOLLOWUP_MINUTES, BOSS_WA_ID
from .storage import STORAGE_PATHS, append_jsonl, now_iso
from .employees import load_employees, get_employee_by_name
from .whatsapp_api import whatsapp_send_text, whatsapp_send_audio
from .reports import write_report, read_report, write_pdf_report
from .ai_router import ROUTER
from .media_handler import handle_media
from .elevenlabs_api import elevenlabs_stt, elevenlabs_tts
from pathlib import Path


def send_docs(to_msisdn):
    whatsapp_send_text(to_msisdn, PHRASES["docs"])

def confirm_action(to_msisdn, msg=None):
    whatsapp_send_text(to_msisdn, msg or PHRASES["action_confirm"])

def handle_employee_voice(name, audio_path, boss_msisdn):
    transcript = elevenlabs_stt(audio_path)
    append_jsonl(STORAGE_PATHS["events"], {
        "kind": "voice_transcribed",
        "name": name,
        "transcript": transcript,
        "audio_path": str(audio_path),
        "timestamp": now_iso()
    })
    whatsapp_send_text(boss_msisdn, PHRASES["voice_received"].format(name=name))
    return transcript

def handle_employee_text(name, text, boss_msisdn):
    summary, actions, risks = ROUTER.analyze_employee_text(text)
    report = {
        "employee": name,
        "summary": summary,
        "actions": actions,
        "risks": risks,
        "timestamp": now_iso()
    }
    write_report(name, report)
    whatsapp_send_text(boss_msisdn, f"Message received from {name}: {summary}\nAction Items: {actions}\nRisks: {risks}")
    return report

def handle_boss_command(text, from_msisdn):
    employees = load_employees()
    tokens = text.strip().split()
    cmd = tokens[0].lower() if tokens else ""
    args = tokens[1:] if len(tokens) > 1 else []
    # Command: assign <Name(s)> | task details
    if cmd == "assign" and "|" in text:
        names, task = text[6:].split("|", 1)
        for name in names.split(","):
            name = name.strip()
            emp_name, emp_data = get_employee_by_name(name, employees)
            if emp_name:
                whatsapp_send_text(emp_data["msisdn"], f"Boss ne task assign kiya hai: {task.strip()}")
                append_jsonl(STORAGE_PATHS["tasks"], {
                    "assigned_to": emp_name,
                    "task": task.strip(),
                    "assigned_by": from_msisdn,
                    "timestamp": now_iso()
                })
        confirm_action(from_msisdn, "Got it Boss, assigning this task right away.")
        return
    # Command: ask <Name(s)> question
    if cmd == "ask" and "|" not in text:
        if len(args) < 2:
            send_docs(from_msisdn)
            return
        name = args[0]
        question = " ".join(args[1:])
        emp_name, emp_data = get_employee_by_name(name, employees)
        if emp_name:
            whatsapp_send_text(emp_data["msisdn"], f"Boss ka sawal: {question}")
            confirm_action(from_msisdn, f"Question sent to {emp_name}.")
        else:
            whatsapp_send_text(from_msisdn, f"Boss, employee '{name}' nahi mila. Pehle map karein.")
        return
    # Command: status <Name(s)>
    if cmd == "status":
        name = args[0] if args else ""
        emp_name, emp_data = get_employee_by_name(name, employees)
        if emp_name:
            whatsapp_send_text(emp_data["msisdn"], "Boss status pooch rahe hain. Update bhejein.")
            confirm_action(from_msisdn, f"Status request sent to {emp_name}.")
        else:
            whatsapp_send_text(from_msisdn, f"Boss, employee '{name}' nahi mila. Pehle map karein.")
        return
    # Command: report <Name> text|pdf|voice
    if cmd == "report" and len(args) >= 2:
        name = args[0]
        fmt = args[1].lower()
        report = read_report(name)
        if not report:
            whatsapp_send_text(from_msisdn, f"Boss, {name} ka report nahi mila.")
            return
        if fmt == "text":
            whatsapp_send_text(from_msisdn, f"Report for {name}:\nSummary: {report['summary']}\nActions: {report['actions']}\nRisks: {report['risks']}")
            confirm_action(from_msisdn, "Report generated and sent to you.")
        elif fmt == "pdf":
            pdf_path = write_pdf_report(name, report)
            from .whatsapp_api import send_meta_document
            send_meta_document(from_msisdn, pdf_path, f"{name} ka PDF report")
            confirm_action(from_msisdn, "PDF report generated and sent to you.")
        elif fmt == "voice":
            voice_path = elevenlabs_tts(f"{name} ka report:\nSummary: {report['summary']}\nActions: {report['actions']}\nRisks: {report['risks']}", f"reports/{name}_report.mp3")
            from .whatsapp_api import send_meta_voice
            send_meta_voice(from_msisdn, voice_path)
            confirm_action(from_msisdn, "Voice report generated and sent to you.")
        else:
            send_docs(from_msisdn)
        return
    # Command: forward last message <Name> OR forward last voice <Name>
    if cmd == "forward" and len(args) >= 3:
        typ = args[1]
        name = args[2]
        emp_name, emp_data = get_employee_by_name(name, employees)
        if not emp_name:
            whatsapp_send_text(from_msisdn, f"Boss, employee '{name}' nahi mila. Pehle map karein.")
            return
        # Retrieve last message/voice from logs
        last_event = None
        events = append_jsonl(STORAGE_PATHS["events"], {})
        if typ == "message":
            for event in reversed(events):
                if event.get("kind") == "WA_SEND" and event.get("to") == from_msisdn:
                    last_event = event
                    break
            if last_event:
                whatsapp_send_text(emp_data["msisdn"], last_event["payload"]["text"]["body"])
                confirm_action(from_msisdn, f"Done Boss ✅ — message forwarded to {emp_name}.")
            else:
                whatsapp_send_text(from_msisdn, "Sorry Boss, I don’t have a message to forward.")
        elif typ == "voice":
            for event in reversed(events):
                if event.get("kind") == "WA_SEND_AUDIO" and event.get("to") == from_msisdn:
                    last_event = event
                    break
            if last_event:
                from .whatsapp_api import send_meta_voice
                send_meta_voice(emp_data["msisdn"], Path(last_event["file"]))
                confirm_action(from_msisdn, f"Forwarded ✅ — {emp_name} will receive the voice shortly.")
            else:
                whatsapp_send_text(from_msisdn, "Sorry Boss, I don’t have a voice to forward.")
        else:
            send_docs(from_msisdn)
        return
    # Command: map <Name> | <WhatsApp number>
    if cmd == "map" and "|" in text:
        try:
            name, msisdn = text[3:].split("|", 1)
            name = name.strip()
            msisdn = msisdn.strip()
            employees[name] = {"msisdn": msisdn, "pref": "auto"}
            with open(STORAGE_PATHS["employees"], "w", encoding="utf-8") as f:
                json.dump(employees, f, ensure_ascii=False, indent=2)
            confirm_action(from_msisdn, f"Mapped {name} to {msisdn}.")
        except Exception:
            send_docs(from_msisdn)
        return
    # Command: pref <Name> voice|text
    if cmd == "pref" and len(args) == 2:
        name, pref = args
        emp_name, emp_data = get_employee_by_name(name, employees)
        if emp_name:
            emp_data["pref"] = pref
            employees[emp_name] = emp_data
            with open(STORAGE_PATHS["employees"], "w", encoding="utf-8") as f:
                json.dump(employees, f, ensure_ascii=False, indent=2)
            confirm_action(from_msisdn, f"Preference updated for {emp_name}.")
        else:
            whatsapp_send_text(from_msisdn, f"Boss, employee '{name}' nahi mila. Pehle map karein.")
        return
    # Command: employees
    if cmd == "employees":
        emp_list = "\n".join([f"{name}: {data['msisdn']} ({data.get('pref','auto')})" for name, data in employees.items()])
        whatsapp_send_text(from_msisdn, f"Mapped Employees:\n{emp_list}")
        return
    # Command: docs
    if cmd == "docs":
        send_docs(from_msisdn)
        return
    # Unknown/invalid command
    send_docs(from_msisdn)

def handle_employee_message(text, from_msisdn, sender_name):
    # Auto-analyze and report employee message
    summary, actions, risks = ROUTER.analyze_employee_text(text)
    report = {
        "employee": sender_name,
        "summary": summary,
        "actions": actions,
        "risks": risks,
        "timestamp": now_iso()
    }
    write_report(sender_name, report)
    whatsapp_send_text(from_msisdn, f"Shukriya, update receive ho gaya.\nSummary: {summary}\nActions: {actions}\nRisks: {risks}")
    # Notify boss
    whatsapp_send_text(BOSS_WA_ID, f"Message received from {sender_name} ({from_msisdn})\nSummary: {summary}\nActions: {actions}\nRisks: {risks}")
