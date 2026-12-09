"""FastAPI entry point. Run migrations before starting the server."""
from pathlib import Path
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from .auth import router as auth_router
from .assistant_api import router as assistant_router
from .support import router as support_router
from .csv_ingestion import router as csv_router
from .invoices import router
from .payment_scenarios import router as scenarios_router
from .review_decisions import router as decisions_router
from .risk_api import router as risk_router
from .http_privacy import WorkspaceHTTP
from .proxy_headers import TrustedProxy

app = FastAPI(
    title="NEXUS AI",
    description="[Sign in to the private team workspace](/account) or [explore the synthetic demo](/review?source=demo).",
    version="0.3.0", docs_url=None, redoc_url=None,
)
app.add_middleware(WorkspaceHTTP)
# Added last so it runs first: fixes scheme and client address before anything else.
app.add_middleware(TrustedProxy)
app.include_router(auth_router)
app.include_router(assistant_router)
app.include_router(support_router)
app.include_router(router)
app.include_router(csv_router)
app.include_router(risk_router)
app.include_router(decisions_router)
app.include_router(scenarios_router)

review_ui = Path(__file__).resolve().parent / "review_ui"
app.mount("/review-assets", StaticFiles(directory=review_ui), name="review-assets")
docs_ui = Path(__file__).resolve().parent / "api_docs"
app.mount("/docs-assets", StaticFiles(directory=docs_ui), name="docs-assets")


@app.exception_handler(RequestValidationError)
async def invalid_request(request, error):
    # Validation errors can contain passwords, financial rows and free-text review notes.
    details = [{"loc": item["loc"], "type": item["type"], "msg": item["msg"]} for item in error.errors()]
    return JSONResponse(status_code=422, content={"detail": details})


@app.get("/docs", response_class=FileResponse, include_in_schema=False)
def api_reference():
    return FileResponse(docs_ui / "index.html")


@app.get("/redoc", include_in_schema=False)
def reference_redirect():
    return RedirectResponse("/docs")


@app.get("/account", response_class=FileResponse, include_in_schema=False)
def account():
    return FileResponse(review_ui / "account.html")


@app.get("/review", response_class=FileResponse, include_in_schema=False)
def review_dashboard():
    return FileResponse(review_ui / "index.html")


@app.get("/assistant", response_class=FileResponse, include_in_schema=False)
def assistant():
    return FileResponse(review_ui / "assistant.html")


@app.get("/support", response_class=FileResponse, include_in_schema=False)
def support():
    return FileResponse(review_ui / "support.html")


@app.get("/risk-lab", response_class=FileResponse, include_in_schema=False)
def risk_lab():
    return FileResponse(review_ui / "risk-lab.html")


@app.get("/api/v1/evaluation", response_class=FileResponse, tags=["Evaluation"],
         summary="Read the aggregate synthetic holdout results")
def evaluation():
    return FileResponse(review_ui.parents[1] / "evaluation" / "results.json", media_type="application/json")


@app.get("/intake", response_class=FileResponse, include_in_schema=False)
def invoice_intake():
    return FileResponse(review_ui / "intake.html")


@app.get("/intake/sample.csv", response_class=FileResponse, include_in_schema=False)
def intake_sample():
    sample = Path(__file__).resolve().parents[2] / "data" / "fraud_test_invoices.csv"
    return FileResponse(sample, media_type="text/csv", filename=sample.name)


@app.get("/", tags=["System"])
def home(request: Request, response: Response):
    if "text/html" in request.headers.get("accept", ""):
        return RedirectResponse("/review", headers={"Vary": "Accept"})
    response.headers["Vary"] = "Accept"
    return {"project": "NEXUS AI", "status": "running", "phase": "3.0"}

@app.get("/health", tags=["System"])
def health():
    return {"status": "ok"}
