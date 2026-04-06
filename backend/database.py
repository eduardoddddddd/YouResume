import sqlite3
from contextlib import contextmanager
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    youtube_url TEXT NOT NULL,
    youtube_id TEXT NOT NULL UNIQUE,
    titulo TEXT,
    canal TEXT,
    duracion_segundos INTEGER,
    idioma_original TEXT,
    publicado TEXT,
    thumbnail TEXT,
    text_preview TEXT,
    source TEXT DEFAULT 'youresume',
    fecha_procesado DATETIME DEFAULT CURRENT_TIMESTAMP,
    estado TEXT DEFAULT 'pending',
    error_msg TEXT,
    joplin_folder_id TEXT,
    tiene_traduccion INTEGER DEFAULT 0,
    transcripcion_limpia TEXT,
    resumen TEXT,
    traduccion_es TEXT
);
"""

MIGRATIONS = {
    "publicado": "ALTER TABLE videos ADD COLUMN publicado TEXT",
    "thumbnail": "ALTER TABLE videos ADD COLUMN thumbnail TEXT",
    "text_preview": "ALTER TABLE videos ADD COLUMN text_preview TEXT",
    "source": "ALTER TABLE videos ADD COLUMN source TEXT DEFAULT 'youresume'",
}


def init_db(db_path: str) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as connection:
        connection.execute(SCHEMA)
        existing_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(videos)").fetchall()
        }
        for column, ddl in MIGRATIONS.items():
            if column not in existing_columns:
                connection.execute(ddl)
        connection.commit()


@contextmanager
def get_connection(db_path: str):
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def upsert_video(db_path: str, payload: dict) -> None:
    with get_connection(db_path) as connection:
        connection.execute(
            """
            INSERT INTO videos (
                youtube_url, youtube_id, titulo, canal, duracion_segundos,
                idioma_original, publicado, thumbnail, text_preview, source,
                estado, error_msg, joplin_folder_id,
                tiene_traduccion, transcripcion_limpia, resumen, traduccion_es
            ) VALUES (
                :youtube_url, :youtube_id, :titulo, :canal, :duracion_segundos,
                :idioma_original, :publicado, :thumbnail, :text_preview, :source,
                :estado, :error_msg, :joplin_folder_id,
                :tiene_traduccion, :transcripcion_limpia, :resumen, :traduccion_es
            )
            ON CONFLICT(youtube_id) DO UPDATE SET
                youtube_url=excluded.youtube_url,
                titulo=excluded.titulo,
                canal=excluded.canal,
                duracion_segundos=excluded.duracion_segundos,
                idioma_original=excluded.idioma_original,
                publicado=excluded.publicado,
                thumbnail=excluded.thumbnail,
                text_preview=excluded.text_preview,
                source=excluded.source,
                estado=excluded.estado,
                error_msg=excluded.error_msg,
                joplin_folder_id=excluded.joplin_folder_id,
                tiene_traduccion=excluded.tiene_traduccion,
                transcripcion_limpia=excluded.transcripcion_limpia,
                resumen=excluded.resumen,
                traduccion_es=excluded.traduccion_es,
                fecha_procesado=CURRENT_TIMESTAMP
            """,
            {
                "youtube_url": payload["youtube_url"],
                "youtube_id": payload["youtube_id"],
                "titulo": payload.get("titulo"),
                "canal": payload.get("canal"),
                "duracion_segundos": payload.get("duracion_segundos"),
                "idioma_original": payload.get("idioma_original"),
                "publicado": payload.get("publicado"),
                "thumbnail": payload.get("thumbnail"),
                "text_preview": payload.get("text_preview"),
                "source": payload.get("source", "youresume"),
                "estado": payload.get("estado", "pending"),
                "error_msg": payload.get("error_msg"),
                "joplin_folder_id": payload.get("joplin_folder_id"),
                "tiene_traduccion": 1 if payload.get("tiene_traduccion") else 0,
                "transcripcion_limpia": payload.get("transcripcion_limpia"),
                "resumen": payload.get("resumen"),
                "traduccion_es": payload.get("traduccion_es"),
            },
        )
        connection.commit()


def get_video(db_path: str, youtube_id: str):
    with get_connection(db_path) as connection:
        row = connection.execute(
            "SELECT * FROM videos WHERE youtube_id = ?",
            (youtube_id,),
        ).fetchone()
        return dict(row) if row else None


def list_videos(db_path: str, limit: int = 50, offset: int = 0, channel: str | None = None, processed_after: str | None = None):
    clauses = []
    params: list[object] = []
    if channel:
        clauses.append("canal = ?")
        params.append(channel)
    if processed_after:
        clauses.append("fecha_procesado >= ?")
        params.append(processed_after)

    where_clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"""
        SELECT *
        FROM videos
        {where_clause}
        ORDER BY fecha_procesado DESC
        LIMIT ?
        OFFSET ?
    """
    params.extend([limit, offset])

    with get_connection(db_path) as connection:
        rows = connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]


def count_videos(db_path: str) -> int:
    with get_connection(db_path) as connection:
        row = connection.execute("SELECT COUNT(*) FROM videos").fetchone()
        return int(row[0]) if row else 0


def mark_incomplete_videos_as_interrupted(db_path: str) -> int:
    with get_connection(db_path) as connection:
        cursor = connection.execute(
            """
            UPDATE videos
            SET estado = 'error',
                error_msg = 'Proceso interrumpido por reinicio o parada del servicio',
                fecha_procesado = CURRENT_TIMESTAMP
            WHERE estado IN ('pending', 'processing')
            """
        )
        connection.commit()
        return int(cursor.rowcount or 0)
