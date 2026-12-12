from fastapi import FastAPI

from api import __version__

app = FastAPI(title="SentinelFusion API", version=__version__)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "version": __version__}
