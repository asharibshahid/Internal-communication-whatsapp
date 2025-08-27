import os
from dotenv import load_dotenv

load_dotenv(override=True)

WA_TOKEN = os.getenv("WA_TOKEN")
WA_PHONE_ID = os.getenv("WA_PHONE_ID")
VERIFY_TOKEN = os.getenv("VERIFY_TOKEN")
BOSS_WA_ID = os.getenv("BOSS_WA_ID")
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY")
ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID")
HOST = "0.0.0.0"
PORT = 8000

PHRASES = {
    # Employee
    "emp_ack": "Update receive ho gaya, shukriya! Agar aur koi help chahiye ho to zaroor batayein.",
    "done_ack": "Kaam note kar liya, bohat shukriya. Aap ki mehnat ki qadr hai!",
    "delay_ack": "Delay note kar liya hai. Koi masla ho to bata dein, hum mil kar solve karenge.",
    "voice_received": "{name} ki voice aayi hai. Forward karoon ya sirf transcript bhej doon?",
    "action_confirm": "Action complete ho gaya. Shukriya. Agar aur koi instruction ho to bata dein.",
    "error_temp": "Temporary analysis issue hai. Baad me try karein. Agar urgent ho to mujhe dobara ping karein.",
    # Boss
    "boss_assign": "Got it boss, assigning this task to {name} right away.",
    "boss_report": "Report ready hai boss. Format bata dein: text, pdf, ya voice?",
    "boss_forward": "Forwarding as requested, boss. Koi aur instruction ho to bata dein.",
    "boss_summary": "Sara has replied, would you like me to summarize or forward her exact words?",
    # Docs/help
    "docs": (
        "\n==============================\n"
        "WhatsApp AI Agent – Quick Start Guide\n"
        "==============================\n"
        "\n"
        "Boss Commands:\n"
        "• assign <Name(s)> | task details\n"
        "    Example: assign Ali, Sara | Prepare monthly report\n"
        "• ask <Name(s)> question\n"
        "    Example: ask Bilal Kaam hua?\n"
        "• status <Name(s)>\n"
        "    Example: status Ali, Sara\n"
        "• report <Name> text|pdf|voice\n"
        "    Example: report Ali pdf\n"
        "• forward last message <Name>\n"
        "    Example: forward last message Asharib\n"
        "• forward last voice <Name>\n"
        "    Example: forward last voice Sara\n"
        "• map <Name> | <WhatsApp number>\n"
        "    Example: map Asharib | 923212558027\n"
        "• pref <Name> voice|text\n"
        "    Example: pref Sara voice\n"
        "• transcribe <Name> yes/no\n"
        "    Example: transcribe Ali yes\n"
        "• @voice <Name(s)> (then send audio)\n"
        "    Example: @voice Ali, Sara\n"
        "• employees (list all mapped employees)\n"
        "• docs (show this guide)\n"
        "\n"
        "Employee Actions:\n"
        "• Send text update: auto report generated (summary, action items, risks)\n"
        "• Send voice note: auto-transcribed, boss asked for forwarding/transcript\n"
        "• Ask for help: docs command\n"
        "\n"
        "Voice Handling:\n"
        "• Employee sends voice → Agent transcribes + asks Boss: 'Do you want me to forward the voice or just the transcript?'\n"
        "• Boss says: forward last voice Ali → Agent forwards actual audio file.\n"
        "• Boss says: report Sara voice → Agent generates ElevenLabs TTS report.\n"
        "\n"
        "Behavior & Examples:\n"
        "• Boss: concise, authoritative, professional.\n"
        "    Example: 'Got it Boss, assigning this task right away.'\n"
        "    Example: 'Report generated and sent to you.'\n"
        "• Employee: warm, guiding, hospitable.\n"
        "    Example: 'Sure, I’ll note this down for you.'\n"
        "    Example: 'Would you like me to send a voice summary too?'\n"
        "\n"
        "Tips:\n"
        "- Boss can control employees, assign tasks, request reports, forward messages.\n"
        "- Employees mostly report, ask for help, or send updates.\n"
        "- If you send an invalid command, this guide will be sent automatically.\n"
        "- Every report includes Executive Summary, Action Items, Risks.\n"
        "- For any confusion, just ask 'docs'!\n"
    )
}

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
GEMINI_TEXT_MODEL = os.getenv("GEMINI_TEXT_MODEL", "gemini-1.5-pro")
GEMINI_VISION_MODEL = os.getenv("GEMINI_VISION_MODEL", "gemini-1.5-pro")
DELIVERY_DEFAULT = os.getenv("DELIVERY_DEFAULT", "auto")
try:
    FOLLOWUP_MINUTES = int(os.getenv("FOLLOWUP_MINUTES", 30))
except ValueError:
    FOLLOWUP_MINUTES = 30
