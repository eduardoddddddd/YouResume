import json
import logging
import os
import time

import requests

log = logging.getLogger(__name__)

SUMMARY_PROMPT = """Recibes la transcripcion automatica de un video de YouTube.
Genera un resumen estructurado con:
- Idea principal del video (1-2 frases)
- Puntos clave numerados (maximo 10)
- Conclusion o takeaway final

Se conciso pero completo. Devuelve solo el resumen, sin explicaciones."""

CHUNK_CLEAN_PROMPT = """Recibes un fragmento de transcripcion automatica de YouTube.
Transformalo en texto continuo y fluido, como prosa de divulgacion.
Reglas:
- Conserva TODA la informacion y el orden
- Elimina muletillas, artefactos de subtitulo y timestamps
- Corrige puntuacion y agrupa ideas en parrafos
- No resumas ni omitas nada
Devuelve solo el texto limpio, sin comentarios."""

CHUNK_TRANSLATE_PROMPT = """Traduce el siguiente fragmento de texto al castellano.
La traduccion debe ser fluida y natural, no literal.
Adapta expresiones idiomaticas al castellano cuando sea necesario.
Devuelve solo el texto traducido, sin explicaciones ni comentarios."""

CHUNK_SIZE = 8000


class OpenRouterClient:
    def __init__(self, api_key: str, model: str, app_name: str = "YouResume"):
        self.api_key = api_key
        self.model = model
        self.app_name = app_name

    def analyze_video(self, *, title: str, channel: str, language: str,
                      transcript: str, youtube_id: str) -> dict:
        log.info("LLM paso 1: resumen para %s", youtube_id)
        summary = self._chat(SUMMARY_PROMPT, transcript, max_tokens=2000)

        log.info("LLM paso 2: limpieza transcript (%d chars) para %s",
                 len(transcript), youtube_id)
        clean_transcript = self._process_chunked(transcript, CHUNK_CLEAN_PROMPT, "limpieza", youtube_id)

        translation_es = None
        if language and not language.startswith("es"):
            log.info("LLM paso 3: traduccion transcript para %s", youtube_id)
            translation_es = self._process_chunked(clean_transcript, CHUNK_TRANSLATE_PROMPT, "traduccion", youtube_id)

        return {
            "clean_transcript": clean_transcript,
            "summary": summary,
            "translation_es": translation_es,
        }

    def _process_chunked(self, text: str, prompt: str, label: str, youtube_id: str) -> str:
        if len(text) <= CHUNK_SIZE:
            return self._chat(prompt, text, max_tokens=4000)
        chunks = []
        start = 0
        total = (len(text) // CHUNK_SIZE) + 1
        while start < len(text):
            end = start + CHUNK_SIZE
            if end < len(text):
                cut = text.rfind(" ", start, end)
                if cut > start:
                    end = cut
            chunk = text[start:end].strip()
            if chunk:
                cleaned = self._chat(prompt, chunk, max_tokens=4000)
                chunks.append(cleaned)
                log.info("%s chunk %d/%d OK (%d chars)", label, len(chunks), total, len(chunk))
            start = end
            if start < len(text):
                time.sleep(1)
        return "\n\n".join(chunks)

    def _chat(self, system_prompt: str, user_prompt: str, max_tokens: int) -> str:
        last_error = None
        for attempt in range(3):
            try:
                response = requests.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                        "HTTP-Referer": os.getenv("APP_PUBLIC_URL",
                            "https://astromalikjoplin.duckdns.org/youresume/"),
                        "X-Title": self.app_name,
                    },
                    json={
                        "model": self.model,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "temperature": 0.2,
                        "max_tokens": max_tokens,
                    },
                    timeout=(30, 300),
                )
                data = response.json()
                if not response.ok:
                    msg = data.get("error", {}).get("message", "error")
                    last_error = RuntimeError(f"OpenRouter {response.status_code}: {msg}")
                    if response.status_code in {429, 500, 502, 503}:
                        time.sleep(3 * (attempt + 1))
                        continue
                    raise last_error
                choices = data.get("choices")
                if not choices:
                    last_error = RuntimeError("OpenRouter: sin choices")
                    time.sleep(2)
                    continue
                content = choices[0].get("message", {}).get("content", "")
                if isinstance(content, list):
                    content = "\n".join(
                        i.get("text", "") for i in content
                        if isinstance(i, dict) and i.get("type") == "text")
                content = str(content).strip()
                if content:
                    return content
                last_error = RuntimeError("OpenRouter: respuesta vacia")
                time.sleep(2)
            except requests.Timeout:
                last_error = RuntimeError(f"Timeout OpenRouter intento {attempt+1}")
                log.warning(str(last_error))
                time.sleep(3)
            except Exception as exc:
                last_error = exc
                time.sleep(2)
        raise last_error or RuntimeError("Fallo desconocido en OpenRouter")
