import os

import requests


TRANSCRIPTION_PROMPT = """Recibiras la transcripcion automatica de un video de YouTube.
El texto estara fragmentado, con errores de puntuacion y saltos de linea del subtitulo.

Reglas:
- Conserva toda la informacion y el orden original
- No resumas ni omitas contenido
- Elimina muletillas y artefactos del subtitulo
- Corrige puntuacion y parrafos

Devuelve solo el texto limpio.
"""

SUMMARY_PROMPT = """A partir del siguiente texto, genera un resumen estructurado con:
- Idea principal
- Puntos clave numerados
- Conclusion final

Devuelve solo el resumen.
"""

TRANSLATION_PROMPT = """Traduce el siguiente texto al castellano de forma fluida.
Devuelve solo el texto traducido.
"""


class OpenRouterClient:
    def __init__(self, api_key: str, model: str, app_name: str = "YouResume"):
        self.api_key = api_key
        self.model = model
        self.app_name = app_name

    def _chat(self, system_prompt: str, user_prompt: str) -> str:
        response = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": os.getenv("APP_PUBLIC_URL", "https://astromalikjoplin.duckdns.org/youresume/"),
                "X-Title": self.app_name,
            },
            json={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.2,
            },
            timeout=180,
        )
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"].strip()

    def clean_transcript(self, transcript: str) -> str:
        return self._chat(TRANSCRIPTION_PROMPT, transcript)

    def summarize(self, transcript: str) -> str:
        return self._chat(SUMMARY_PROMPT, transcript)

    def translate_to_spanish(self, transcript: str) -> str:
        return self._chat(TRANSLATION_PROMPT, transcript)
