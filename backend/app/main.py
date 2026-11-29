"""FastAPI entry point. Run migrations before starting the server."""
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from .csv_ingestion import router as csv_router
from .invoices import router
from .risk_api import router as risk_router

app = FastAPI(
    title="NEXUS AI",
    description="Local development API for simulated financial operations. [Open the invoice review dashboard](/review).",
    version="0.2.4",
)
app.include_router(router)
app.include_router(csv_router)
app.include_router(risk_router)

review_ui = Path(__file__).resolve().parent / "review_ui"
app.mount("/review-assets", StaticFiles(directory=review_ui), name="review-assets")


@app.get("/review", response_class=FileResponse, include_in_schema=False)
def review_dashboard():
    return FileResponse(review_ui / "index.html")

@app.get("/", tags=["System"])
def home():
    return {"project": "NEXUS AI", "status": "running", "phase": "2.4"}

@app.get("/health", tags=["System"])
def health():
    return {"status": "ok"}
