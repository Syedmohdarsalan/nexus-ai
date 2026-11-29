"""FastAPI entry point. Run migrations before starting the server."""
from fastapi import FastAPI
from .csv_ingestion import router as csv_router
from .invoices import router
from .risk_api import router as risk_router

app = FastAPI(
    title="NEXUS AI",
    description="Local development API for simulated financial operations. No real funds.",
    version="0.2.3",
)
app.include_router(router)
app.include_router(csv_router)
app.include_router(risk_router)

@app.get("/", tags=["System"])
def home():
    return {"project": "NEXUS AI", "status": "running", "phase": "2.3"}

@app.get("/health", tags=["System"])
def health():
    return {"status": "ok"}
