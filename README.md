# YouResume

**Biblioteca personal de conocimiento extraído de YouTube.**

Pega una URL de YouTube — vídeo individual o canal completo — y YouResume extrae los subtítulos, los procesa con un LLM para producir texto de calidad literaria, y archiva el resultado automáticamente en Joplin y en una base de datos SQLite.

Cada vídeo procesado genera hasta tres documentos:
- **Transcripción limpia** — el contenido íntegro del vídeo, reescrito como prosa fluida y bien estructurada, sin los artefactos del subtítulo automático
- **Resumen** — puntos clave, idea principal y conclusión
- **Traducción ES** — si el vídeo está en otro idioma, traducción completa al castellano

> Diseñado para uso personal. Sin autenticación. Sin telemetría. Sin dependencias de nube obligatorias.

---

## Cómo funciona

```
URL de YouTube
      ↓
yt-dlp extrae subtítulos (.vtt)
      ↓
LLM limpia, resume y traduce
      ↓
      ├── SQLite  (índice de vídeos procesados)
      └── Joplin  (notas estructuradas por vídeo)
```

Estructura en Joplin:

```
📂 youtube/
└── 📂 Me at the zoo/
    ├── 📄 Transcripcion
    ├── 📄 Resumen
    └── 📄 Traduccion ES
```

---

## Stack

| Capa | Tecnología |
|---|---|
| Backend | Python 3.10+ · FastAPI · uvicorn |
| Extracción | yt-dlp |
| LLM | OpenRouter API (modelo configurable) |
| Base de datos | SQLite |
| Notas | Joplin REST API |
| Frontend | HTML · Alpine.js |
| Despliegue | systemd · nginx |

---

## Requisitos previos

- Python 3.10 o superior
- Cuenta en [OpenRouter](https://openrouter.ai) con API key
- Joplin Desktop con Web Clipper activo y token de API
- nginx operativo (para despliegue en servidor)

---

## Instalación local (Windows / desarrollo)

```powershell
git clone https://github.com/eduardoddddddd/YouResume
cd YouResume

python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt

Copy-Item .env.example .env
# Editar .env con tus valores reales

python -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8095
```

Accede en: `http://127.0.0.1:8095/`

---

## Despliegue en servidor Linux

```bash
git clone https://github.com/eduardoddddddd/YouResume /opt/youresume
cd /opt/youresume

python3 -m venv venv
source venv/bin/activate
pip install -r backend/requirements.txt

cp .env.example .env
# Editar .env con valores reales del servidor

mkdir -p /opt/youresume/data

cp deploy/youresume.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable youresume
systemctl start youresume
```

Añadir al bloque `server` de nginx (ver `deploy/nginx.conf.example`):

```nginx
location /youresume/ {
    alias /opt/youresume/frontend/;
    try_files $uri $uri/ /youresume/index.html;
}

location /youresume/api/ {
    proxy_pass http://127.0.0.1:8095/api/;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
}
```

---

## Configuración (.env)

```env
# OpenRouter
OPENROUTER_API_KEY=sk-or-...
OPENROUTER_MODEL=qwen/qwen3-6b:free   # cualquier modelo de OpenRouter

# Joplin
JOPLIN_API_URL=http://127.0.0.1:41184
JOPLIN_API_TOKEN=...                   # Joplin → Herramientas → Web Clipper
JOPLIN_NOTEBOOK_NAME=youtube           # notebook raíz (debe existir previamente)

# Base de datos
DB_PATH=/opt/youresume/data/youresume.db

# Backend
BACKEND_HOST=127.0.0.1
BACKEND_PORT=8095

# Telegram (opcional)
TELEGRAM_NOTIFY_CHAT_ID=
```

**Nota sobre el modelo:** funciona con cualquier modelo de OpenRouter. El valor por defecto `qwen/qwen3-6b:free` es gratuito y tiene excelente rendimiento para texto largo. Cámbialo en `.env` sin tocar el código.

---

## API

```
POST /api/process          { "url": "https://youtube.com/watch?v=..." }
GET  /api/status/{job_id}  Estado del procesado
GET  /api/videos           Lista paginada de vídeos procesados
GET  /api/videos/{id}      Detalle de un vídeo
GET  /health               { "status": "ok" }
```

El procesado es asíncrono. La respuesta a `/api/process` es inmediata (202); el estado final se consulta con `/api/status/{job_id}`.

---

## Integración con Telegram

El módulo `backend/telegram_handler.py` está preparado para integrarse en un bot de Telegram existente. Añade el comando `/youtube [URL]` a tu bot y delega en este módulo. El bot responde inmediatamente y notifica cuando el procesado termina.

---

## Estructura del repositorio

```
youresume/
├── backend/
│   ├── main.py                # FastAPI app y rutas
│   ├── processor.py           # Lógica core: yt-dlp → LLM → Joplin → SQLite
│   ├── joplin_client.py       # Cliente Joplin REST API
│   ├── openrouter_client.py   # Cliente OpenRouter API
│   ├── database.py            # SQLite: esquema y operaciones
│   ├── telegram_handler.py    # Módulo Telegram (integración externa)
│   └── requirements.txt
├── frontend/
│   └── index.html             # UI Alpine.js
├── deploy/
│   ├── youresume.service      # Plantilla systemd
│   └── nginx.conf.example     # Fragmento nginx
├── .env.example
├── .gitignore
└── README.md
```

---

## Notas operativas

- El notebook raíz de Joplin (`JOPLIN_NOTEBOOK_NAME`) debe existir antes del primer uso — créalo manualmente en Joplin Desktop
- Para canales grandes, YouTube puede aplicar rate limiting (HTTP 429); el procesador prioriza subtítulos manuales para evitarlo
- `.env` y `youresume.db` nunca se versionan (incluidos en `.gitignore`)

---

## Licencia

MIT
