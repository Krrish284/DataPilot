"""Start DataPilot:  python run.py   then open http://127.0.0.1:8000"""
import os

import uvicorn

if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    if host in ("127.0.0.1", "localhost"):
        # Running for yourself: allow local models such as Ollama and LM Studio.
        os.environ.setdefault("ALLOW_LOCAL_PROVIDERS", "1")
    uvicorn.run("app.main:app", host=host, port=int(os.getenv("PORT", "8000")))
