import logging
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from yt_dlp import YoutubeDL

try:
    from .database import get_video, upsert_video
    from .joplin_client import JoplinClient
    from .openrouter_client import OpenRouterClient
except ImportError:
    from database import get_video, upsert_video
    from joplin_client import JoplinClient
    from openrouter_client import OpenRouterClient


log = logging.getLogger(__name__)


class YouResumeProcessor:
    def __init__(self, settings):
        self.settings = settings

    def enqueue_seed_record(self, metadata: dict) -> None:
        upsert_video(
            self.settings.db_path,
            {
                "youtube_url": metadata["youtube_url"],
                "youtube_id": metadata["youtube_id"],
                "titulo": metadata.get("titulo"),
                "canal": metadata.get("canal"),
                "duracion_segundos": metadata.get("duracion_segundos"),
                "idioma_original": metadata.get("idioma_original"),
                "estado": "pending",
            },
        )

    def resolve_urls(self, url: str) -> list[str]:
        ydl_opts = {
            "quiet": True,
            "skip_download": True,
            "extract_flat": "in_playlist",
            "playlistend": self.settings.max_channel_videos,
        }
        with YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        if info.get("_type") in {"playlist", "multi_video"}:
            urls = []
            for entry in info.get("entries", []):
                webpage_url = entry.get("webpage_url")
                if webpage_url:
                    urls.append(webpage_url)
                elif entry.get("id"):
                    urls.append(f"https://www.youtube.com/watch?v={entry['id']}")
            return urls
        return [url]

    def fetch_metadata(self, url: str) -> dict:
        with YoutubeDL({"quiet": True, "skip_download": True}) as ydl:
            info = ydl.extract_info(url, download=False)

        return {
            "youtube_url": info.get("webpage_url") or url,
            "youtube_id": info["id"],
            "titulo": info.get("title"),
            "canal": info.get("channel") or info.get("uploader"),
            "duracion_segundos": info.get("duration"),
            "idioma_original": self._pick_language(info),
        }

    def process_url(self, url: str) -> dict:
        metadata = self.fetch_metadata(url)
        record = get_video(self.settings.db_path, metadata["youtube_id"]) or {}

        upsert_video(
            self.settings.db_path,
            {
                **metadata,
                "estado": "processing",
                "error_msg": None,
                "joplin_folder_id": record.get("joplin_folder_id"),
                "transcripcion_limpia": record.get("transcripcion_limpia"),
                "resumen": record.get("resumen"),
                "traduccion_es": record.get("traduccion_es"),
                "tiene_traduccion": record.get("tiene_traduccion"),
            },
        )

        try:
            transcript_raw = self.download_transcript(metadata["youtube_url"], metadata["youtube_id"])
            llm_client = OpenRouterClient(
                api_key=self.settings.openrouter_api_key,
                model=self.settings.openrouter_model,
            )
            clean_transcript = llm_client.clean_transcript(transcript_raw)
            summary = llm_client.summarize(clean_transcript)
            translated = None
            language = metadata.get("idioma_original") or ""
            if language and not language.startswith("es"):
                translated = llm_client.translate_to_spanish(clean_transcript)

            joplin_client = JoplinClient(
                base_url=self.settings.joplin_api_url,
                token=self.settings.joplin_api_token,
                root_notebook=self.settings.joplin_notebook_name,
            )
            folder_title = self._safe_folder_title(metadata.get("titulo") or metadata["youtube_id"])
            folder_id = joplin_client.ensure_video_folder(folder_title)
            joplin_client.upsert_note(folder_id, "Transcripcion", clean_transcript)
            joplin_client.upsert_note(folder_id, "Resumen", summary)
            if translated:
                joplin_client.upsert_note(folder_id, "Traduccion ES", translated)

            final_record = {
                **metadata,
                "estado": "done",
                "error_msg": None,
                "joplin_folder_id": folder_id,
                "transcripcion_limpia": clean_transcript,
                "resumen": summary,
                "traduccion_es": translated,
                "tiene_traduccion": bool(translated),
            }
            upsert_video(self.settings.db_path, final_record)
            return final_record
        except Exception as exc:
            log.exception("Error procesando YouResume")
            upsert_video(
                self.settings.db_path,
                {
                    **metadata,
                    "estado": "error",
                    "error_msg": str(exc),
                    "tiene_traduccion": False,
                },
            )
            raise

    def download_transcript(self, url: str, youtube_id: str) -> str:
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            output_template = str(tmp_path / "%(id)s.%(ext)s")
            with YoutubeDL({"quiet": True, "skip_download": True}) as ydl:
                info = ydl.extract_info(url, download=False)
            subtitles = info.get("subtitles") or {}
            automatic_captions = info.get("automatic_captions") or {}
            preferred_lang = self._pick_download_language(subtitles, automatic_captions)
            ydl_opts = {
                "quiet": True,
                "skip_download": True,
                "subtitlesformat": "vtt",
                "subtitleslangs": [preferred_lang],
                "outtmpl": output_template,
            }
            if preferred_lang in subtitles:
                ydl_opts["writesubtitles"] = True
                ydl_opts["writeautomaticsub"] = False
            else:
                ydl_opts["writesubtitles"] = False
                ydl_opts["writeautomaticsub"] = True
            with YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])

            vtt_files = sorted(tmp_path.glob(f"{youtube_id}*.vtt"))
            if not vtt_files:
                raise RuntimeError("No se han podido extraer subtitulos VTT")
            raw_vtt = vtt_files[0].read_text(encoding="utf-8", errors="ignore")
            return self._parse_vtt(raw_vtt)

    def _pick_language(self, info: dict[str, Any]) -> str | None:
        subtitle_sources = info.get("subtitles") or info.get("automatic_captions") or {}
        if subtitle_sources:
            return next(iter(subtitle_sources.keys()))
        return info.get("language")

    def _pick_download_language(self, subtitles: dict[str, Any], automatic_captions: dict[str, Any]) -> str:
        for candidate in ("es", "en"):
            if candidate in subtitles:
                return candidate
        if subtitles:
            return next(iter(subtitles.keys()))
        for candidate in ("es", "en"):
            if candidate in automatic_captions:
                return candidate
        if automatic_captions:
            return next(iter(automatic_captions.keys()))
        raise RuntimeError("No hay subtitulos disponibles para este video")

    def _parse_vtt(self, raw_text: str) -> str:
        lines = []
        seen = set()
        for line in raw_text.splitlines():
            stripped = line.strip()
            if not stripped or stripped == "WEBVTT" or "-->" in stripped or stripped.isdigit() or stripped.startswith("NOTE"):
                continue
            stripped = re.sub(r"<[^>]+>", "", stripped)
            stripped = re.sub(r"\[[^\]]+\]", "", stripped).strip()
            if not stripped or stripped in seen:
                continue
            seen.add(stripped)
            lines.append(stripped)
        return "\n".join(lines)

    def _safe_folder_title(self, title: str) -> str:
        title = re.sub(r"[\\/:*?\"<>|]+", " ", title).strip()
        return title[:120] or "Video sin titulo"
