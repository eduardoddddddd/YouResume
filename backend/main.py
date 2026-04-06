import logging
import os
from dataclasses import dataclass
from typing import Annotated

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, HttpUrl

try:
    from .database import get_video, init_db, list_videos
    from .processor import YouResumeProcessor
except ImportError:
    from database import get_video, init_db, list_videos
    from processor import YouResumeProcessor


load_dotenv(os.getenv("YOURESUME_ENV_FILE", ".env"))
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


@dataclass
class Settings:
    openrouter_api_key: str
    openrouter_model: str
    joplin_api_url: str
    joplin_api_token: str
    joplin_notebook_name: str
    db_path: str
    backend_host: str
    backend_port: int
    max_channel_videos: int


def load_settings() -> Settings:
    return Settings(
        openrouter_api_key=os.getenv("OPENROUTER_API_KEY", ""),
        openrouter_model=os.getenv("OPENROUTER_MODEL", "nvidia/nemotron-3-super-120b-a12b:free"),
        joplin_api_url=os.getenv("JOPLIN_API_URL", "http://127.0.0.1:41184"),
        joplin_api_token=os.getenv("JOPLIN_API_TOKEN", ""),
        joplin_notebook_name=os.getenv("JOPLIN_NOTEBOOK_NAME", "youtube"),
        db_path=os.getenv("DB_PATH", "./data/youresume.db"),
        backend_host=os.getenv("BACKEND_HOST", "127.0.0.1"),
        backend_port=int(os.getenv("BACKEND_PORT", "8095")),
        max_channel_videos=int(os.getenv("MAX_CHANNEL_VIDEOS", "20")),
    )


settings = load_settings()
init_db(settings.db_path)
processor = YouResumeProcessor(settings)

app = FastAPI(title="YouResume API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ProcessRequest(BaseModel):
    url: HttpUrl


class ProcessResponse(BaseModel):
    job_id: str
    message: str
    queued_urls: list[str]


def validate_settings() -> None:
    missing = []
    if not settings.openrouter_api_key:
        missing.append("OPENROUTER_API_KEY")
    if not settings.joplin_api_token:
        missing.append("JOPLIN_API_TOKEN")
    if missing:
        raise HTTPException(status_code=500, detail=f"Configuracion incompleta: {', '.join(missing)}")


def process_in_background(urls: list[str]) -> None:
    for url in urls:
        metadata = processor.fetch_metadata(url)
        processor.enqueue_seed_record(metadata)
        processor.process_url(url)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/process", response_model=ProcessResponse, status_code=202)
def process_video(request: ProcessRequest, background_tasks: BackgroundTasks):
    validate_settings()
    urls = processor.resolve_urls(str(request.url))
    if not urls:
        raise HTTPException(status_code=400, detail="No se han encontrado videos procesables")
    first_metadata = processor.fetch_metadata(urls[0])
    background_tasks.add_task(process_in_background, urls)
    return {"job_id": first_metadata["youtube_id"], "message": "Procesando...", "queued_urls": urls}


@app.get("/api/status/{job_id}")
def get_status(job_id: str):
    video = get_video(settings.db_path, job_id)
    if not video:
        raise HTTPException(status_code=404, detail="Video no encontrado")
    return {"estado": video["estado"], "titulo": video["titulo"], "error": video["error_msg"]}


@app.get("/api/videos")
def get_videos(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    canal: str | None = None,
    desde: str | None = None,
):
    return {"items": list_videos(settings.db_path, limit=limit, offset=offset, channel=canal, processed_after=desde)}


@app.get("/api/videos/{youtube_id}")
def get_video_detail(youtube_id: str):
    video = get_video(settings.db_path, youtube_id)
    if not video:
        raise HTTPException(status_code=404, detail="Video no encontrado")
    return video
