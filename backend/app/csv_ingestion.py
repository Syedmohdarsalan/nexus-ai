"""Upload endpoints for previewing and saving a batch of invoices."""
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from .auth import require_reviewer
from .csv_import import CsvImportResult, import_previewed_invoices
from .csv_preview import MAX_FILE_BYTES, CsvFormatError, CsvPreview, preview_invoices_csv
from .database import get_db

router = APIRouter(prefix="/api/v1/invoices", tags=["CSV Ingestion"], dependencies=[Depends(require_reviewer)])

InvoiceFile = Annotated[UploadFile, File(description="UTF-8 CSV, up to 1 MiB and 5,000 invoices.")]
FILE_ERRORS = {
    400: {"description": "Invalid file type, encoding, CSV structure, headers, or row limit."},
    413: {"description": "The CSV exceeds 1 MiB."},
}


def read_invoice_upload(file: InvoiceFile) -> CsvPreview:
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(400, detail="Choose a file with a .csv extension.")

    content = file.file.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(413, detail="The CSV exceeds the 1 MiB file limit.")

    try:
        return preview_invoices_csv(file.filename, content)
    except CsvFormatError as error:
        raise HTTPException(400, detail=str(error)) from error


@router.post("/import/preview", response_model=CsvPreview, summary="Preview an invoice CSV", responses=FILE_ERRORS)
def preview_invoice_upload(file: InvoiceFile) -> CsvPreview:
    """List valid invoices and rejected lines. The preview only examines the uploaded file."""
    return read_invoice_upload(file)


@router.post("/import", response_model=CsvImportResult, summary="Import invoices from a CSV", responses=FILE_ERRORS)
def import_invoice_upload(file: InvoiceFile, db: Session = Depends(get_db)) -> CsvImportResult:
    """Save new valid invoices together as pending review. Return existing IDs for saved matches
    and line-level reasons for invalid rows. Repeating the upload preserves the original invoices.
    """
    return import_previewed_invoices(read_invoice_upload(file), db)
