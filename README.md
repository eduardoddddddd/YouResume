# YouResume

Aplicacion web para procesar videos o canales de YouTube, limpiar subtitulos con OpenRouter, guardar resultados en SQLite y archivarlos en Joplin.

## Desarrollo local en Windows

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
Copy-Item .env.example .env
python -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8095
```

## Despliegue objetivo en Linux

- Codigo en `/opt/youresume`
- Backend FastAPI en `127.0.0.1:8095`
- Frontend estatico bajo `/youresume/`
- Servicio `systemd`
- Reverse proxy por `nginx`

## Notas operativas

- El notebook raiz de Joplin debe existir antes del primer procesado.
- La integracion con AstroBot queda preparada en `backend/telegram_handler.py`, pero no se activa hasta validar la app principal.
