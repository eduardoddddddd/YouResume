import logging
import re
import shutil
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
                "publicado": metadata.get("publicado"),
                "thumbnail": metadata.get("thumbnail"),
                "text_preview": metadata.get("text_preview"),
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
        with YoutubeDL(self._ydl_base_opts(skip_download=True)) as ydl:
            info = ydl.extract_info(url, download=False)

        return {
            "youtube_url": info.get("webpage_url") or url,
            "youtube_id": info["id"],
            "titulo": info.get("title"),
            "canal": info.get("channel") or info.get("uploader"),
            "duracion_segundos": info.get("duration"),
            "idioma_original": self._pick_language(info),
            "publicado": info.get("upload_date"),
            "thumbnail": info.get("thumbnail"),
            "text_preview": None,
        }

    def process_url(self, url: str) -> dict:
        metadata = self.fetch_metadata(url)
        record = get_video(self.settings.db_path, metadata["youtube_id"]) or {}
        log.info("Procesando %s (%s)", metadata.get("titulo") or metadata["youtube_id"], metadata["youtube_id"])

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
                "source": record.get("source", "youresume"),
            },
        )

        try:
            log.info("Fase subtitulos: %s", metadata["youtube_id"])
            transcript_raw = self.download_transcript(metadata["youtube_url"], metadata["youtube_id"])
            log.info("Subtitulos extraidos: %s caracteres para %s", len(transcript_raw), metadata["youtube_id"])
            llm_client = OpenRouterClient(
                api_key=self.settings.openrouter_api_key,
                model=self.settings.openrouter_model,
            )
            log.info("Fase analisis LLM unico: %s", metadata["youtube_id"])
            analysis = llm_client.analyze_video(
                title=metadata.get("titulo") or metadata["youtube_id"],
                channel=metadata.get("canal") or "",
                language=metadata.get("idioma_original") or "",
                transcript=transcript_raw,
                youtube_id=metadata["youtube_id"],
            )
            clean_transcript = analysis["clean_transcript"]
            summary = analysis["summary"]
            translated = analysis["translation_es"]

            joplin_client = JoplinClient(
                base_url=self.settings.joplin_api_url,
                token=self.settings.joplin_api_token,
                root_notebook=self.settings.joplin_notebook_name,
            )
            folder_title = self._safe_folder_title(metadata.get("titulo") or metadata["youtube_id"])
            folder_id = joplin_client.ensure_video_folder(folder_title)
            log.info("Fase Joplin: %s", metadata["youtube_id"])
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
                "text_preview": clean_transcript[:280] + ("..." if len(clean_transcript) > 280 else ""),
                "source": "youresume",
            }
            upsert_video(self.settings.db_path, final_record)
            log.info("Procesado completado: %s", metadata["youtube_id"])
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
                    "source": record.get("source", "youresume"),
                },
            )
            raise

    def download_transcript(self, url: str, youtube_id: str) -> str:
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            output_template = str(tmp_path / "%(id)s.%(ext)s")
            with YoutubeDL(self._ydl_base_opts(skip_download=True)) as ydl:
                info = ydl.extract_info(url, download=False)
            subtitles = info.get("subtitles") or {}
            automatic_captions = info.get("automatic_captions") or {}
            attempts = []
            for lang, use_auto in self._build_download_candidates(
                subtitles, automatic_captions, info.get("language")
            ):
                for existing in tmp_path.glob(f"{youtube_id}*.vtt"):
                    existing.unlink(missing_ok=True)

                ydl_opts = {
                    **self._ydl_base_opts(skip_download=True),
                    "subtitlesformat": "vtt",
                    "subtitleslangs": [lang],
                    "outtmpl": output_template,
                    "writesubtitles": not use_auto,
                    "writeautomaticsub": use_auto,
                }
                try:
                    with YoutubeDL(ydl_opts) as ydl:
                        ydl.download([url])
                    vtt_files = sorted(tmp_path.glob(f"{youtube_id}*.vtt"))
                    if not vtt_files:
                        attempts.append(f"{lang}:{'auto' if use_auto else 'manual'} -> sin fichero")
                        continue
                    raw_vtt = vtt_files[0].read_text(encoding="utf-8", errors="ignore")
                    parsed = self._parse_vtt(raw_vtt)
                    if parsed.strip():
                        return parsed
                    attempts.append(f"{lang}:{'auto' if use_auto else 'manual'} -> sin texto")
                except Exception as exc:
                    attempts.append(f"{lang}:{'auto' if use_auto else 'manual'} -> {exc}")

            raise RuntimeError(
                "No se han podido extraer subtitulos utilizables. Intentos: "
                + " | ".join(attempts[:8])
            )

    def _pick_language(self, info: dict[str, Any]) -> str | None:
        subtitle_sources = info.get("subtitles") or {}
        automatic_captions = info.get("automatic_captions") or {}
        candidates = list(subtitle_sources.keys()) + list(automatic_captions.keys())
        for preferred in ("es", "es-ES", "es-419", "en", "en-US", "en-GB"):
            if preferred in candidates:
                return preferred
        if candidates:
            return candidates[0]
        return info.get("language")

    def _build_download_candidates(
        self,
        subtitles: dict[str, Any],
        automatic_captions: dict[str, Any],
        original_language: str | None,
    ) -> list[tuple[str, bool]]:
        candidates: list[tuple[str, bool]] = []
        preferred = []
        if original_language:
            preferred.append(original_language)
            if "-" in original_language:
                preferred.append(original_language.split("-", 1)[0])
        preferred.extend(["es", "en"])

        seen: set[tuple[str, bool]] = set()
        for lang in preferred:
            if lang in subtitles and (lang, False) not in seen:
                seen.add((lang, False))
                candidates.append((lang, False))
            if lang in automatic_captions and (lang, True) not in seen:
                seen.add((lang, True))
                candidates.append((lang, True))

        for lang in subtitles:
            if (lang, False) not in seen:
                seen.add((lang, False))
                candidates.append((lang, False))
        for lang in automatic_captions:
            if (lang, True) not in seen:
                seen.add((lang, True))
                candidates.append((lang, True))

        if not candidates:
            raise RuntimeError("No hay subtitulos disponibles para este video")
        return candidates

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

    def _ydl_base_opts(self, skip_download: bool) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "quiet": True,
            "skip_download": skip_download,
            "noprogress": True,
            "remote_components": ["ejs:github"],
        }
        node_path = shutil.which("node")
        if node_path:
            opts["js_runtimes"] = {"node": {"path": node_path}}
        return opts
