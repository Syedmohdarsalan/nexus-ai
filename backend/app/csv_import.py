"""Save validated CSV rows in one database transaction."""
from pydantic import BaseModel
from sqlalchemy import select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .csv_preview import CsvPreview, RejectedInvoice
from .models import Invoice, invoice_identity


# Eight bound values per invoice keep each statement under SQLite's legacy 999 limit.
BATCH_SIZE = 100


class ImportedInvoiceRef(BaseModel):
    row: int
    id: int
    invoice_number: str
    vendor_name: str


class CsvImportResult(BaseModel):
    filename: str
    total_invoices: int
    imported_count: int
    skipped_count: int
    rejected_count: int
    imported_invoices: list[ImportedInvoiceRef]
    skipped_invoices: list[ImportedInvoiceRef]
    rejected_invoices: list[RejectedInvoice]


def import_previewed_invoices(preview: CsvPreview, db: Session) -> CsvImportResult:
    imported: list[ImportedInvoiceRef] = []
    skipped: list[ImportedInvoiceRef] = []
    identity_columns = (Invoice.vendor_key, Invoice.invoice_key)
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    try:
        for start in range(0, len(preview.valid_invoices), BATCH_SIZE):
            batch = preview.valid_invoices[start:start + BATCH_SIZE]
            keys = [invoice_identity(item.vendor_name, item.invoice_number) for item in batch]
            values = [
                {
                    **item.model_dump(exclude={"row"}),
                    "vendor_key": vendor_key,
                    "invoice_key": invoice_key,
                }
                for item, (vendor_key, invoice_key) in zip(batch, keys, strict=True)
            ]
            # Let the unique constraint arbitrate concurrent imports before reading IDs.
            statement = insert(Invoice).values(values).on_conflict_do_nothing()
            new_ids = {
                (vendor_key, invoice_key): invoice_id
                for vendor_key, invoice_key, invoice_id in db.execute(
                    statement.returning(*identity_columns, Invoice.id)
                )
            }
            existing_keys = [key for key in keys if key not in new_ids]
            existing_ids = {}
            if existing_keys:
                lookup = select(*identity_columns, Invoice.id).where(
                    tuple_(*identity_columns).in_(existing_keys)
                )
                existing_ids = {
                    (vendor_key, invoice_key): invoice_id
                    for vendor_key, invoice_key, invoice_id in db.execute(lookup)
                }

            for item, key in zip(batch, keys, strict=True):
                if key in new_ids:
                    target, invoice_id = imported, new_ids[key]
                else:
                    target, invoice_id = skipped, existing_ids[key]
                target.append(ImportedInvoiceRef(
                    row=item.row,
                    id=invoice_id,
                    invoice_number=item.invoice_number,
                    vendor_name=item.vendor_name,
                ))

        result = CsvImportResult(
            filename=preview.filename,
            total_invoices=preview.total_invoices,
            imported_count=len(imported),
            skipped_count=len(skipped),
            rejected_count=preview.rejected_count,
            imported_invoices=imported,
            skipped_invoices=skipped,
            rejected_invoices=preview.rejected_invoices,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return result
