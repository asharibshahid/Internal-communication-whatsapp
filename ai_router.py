
import base64
import google.generativeai as genai
from openai import OpenAI
from .config import OPENAI_API_KEY, GOOGLE_API_KEY, GEMINI_TEXT_MODEL, GEMINI_VISION_MODEL

client = OpenAI(api_key=OPENAI_API_KEY)


class ModelRouter:

    import base64
    import google.generativeai as genai
    from openai import OpenAI
    from .config import OPENAI_API_KEY, GOOGLE_API_KEY, GEMINI_TEXT_MODEL, GEMINI_VISION_MODEL

    client = OpenAI(api_key=OPENAI_API_KEY)

    class ModelRouter:
        def __init__(self, openai_client):
            self.client = openai_client
            self.google_key = GOOGLE_API_KEY or ""
            self.gemini_text = GEMINI_TEXT_MODEL
            self.gemini_vision = GEMINI_VISION_MODEL
            if self.google_key:
                genai.configure(api_key=self.google_key)

        def _gemini_text(self, prompt: str) -> str:
            try:
                m = genai.GenerativeModel(self.gemini_text)
                r = m.generate_content(prompt)
                return (getattr(r, "text", "") or "").strip()
            except Exception:
                return None

        def _gemini_vision(self, prompt: str, image_bytes: bytes, mime="image/jpeg") -> str:
            try:
                m = genai.GenerativeModel(self.gemini_vision)
                r = m.generate_content([prompt, {"mime_type": mime, "data": image_bytes}])
                return (getattr(r, "text", "") or "").strip()
            except Exception:
                return None

        def _gpt_text(self, sys: str, user: str, model="gpt-4o") -> str:
            try:
                r = self.client.chat.completions.create(
                    model=model,
                    messages=[{"role":"system","content":sys},{"role":"user","content":user}],
                    max_tokens=800,
                )
                return r.choices[0].message.content.strip()
            except Exception:
                return None

        def _gpt_vision(self, sys: str, image_bytes: bytes) -> str:
            try:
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
            except Exception:
                return None

        def summarize_text(self, sys_style: str, user_prompt: str) -> str:
            result = self._gemini_text(f"{sys_style}\n\n{user_prompt}")
            if result:
                return result
            result = self._gpt_text(sys_style, user_prompt, model="gpt-4o")
            if result:
                return result
            return "Temporary analysis issue."

        def summarize_pdf_text(self, sys_style: str, pdf_text: str) -> str:
            chunk = pdf_text[:12000]
            result = self._gemini_text(f"{sys_style}\n\n{chunk}")
            if result:
                return result
            result = self._gpt_text(sys_style, chunk, model="gpt-4o")
            if result:
                return result
            return "Temporary PDF analysis issue."

        def analyze_image(self, sys_style: str, image_bytes: bytes) -> str:
            result = self._gemini_vision(sys_style, image_bytes)
            if result:
                return result
            result = self._gpt_vision(sys_style, image_bytes)
            if result:
                return result
            return "Temporary image analysis issue."

    ROUTER = ModelRouter(client)
