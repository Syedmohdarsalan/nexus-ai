"""Upload endpoint for previewing a batch of invoices."""
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile

from .csv_preview import MAX_FILE_BYTES, CsvFormatError, CsvPreview, preview_invoices_csv

router = APIRouter(prefix="/api/v1/invoices", tags=["CSV Ingestion"])


@router.post(
    "/import/preview",
    response_model=CsvPreview,
    summary="Preview an invoice CSV",
    responses={
        400: {"description": "Invalid file type, encoding, CSV structure, headers, or row limit."},
        413: {"description": "The CSV exceeds 1 MiB."},
    },
)
def preview_invoice_upload(
    file: Annotated[UploadFile, File(description="UTF-8 CSV, up to 1 MiB and 5,000 invoices.")],
) -> CsvPreview:
    """Validate invoice rows and identify repeated vendor and invoice numbers in the file.

    Returns the accepted invoices and the source lines and reasons for rejected rows.
    The preview runs entirely on the uploaded data and leaves stored invoices untouched.
    """
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(400, detail="Choose a file with a .csv extension.")

    content = file.file.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(413, detail="The CSV exceeds the 1 MiB file limit.")

    try:
        return preview_invoices_csv(file.filename, content)
    except CsvFormatError as error:
        raise HTTPException(400, detail=str(error)) from error
