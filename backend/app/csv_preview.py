"""Validate an invoice CSV in memory and report where each rejected row starts."""
import csv
import io
import re
from collections import Counter
from datetime import date

from pydantic import BaseModel, Field, ValidationError, field_validator
from pydantic_core import PydanticCustomError

from .models import invoice_identity
from .schemas import InvoiceCreate


MAX_FILE_BYTES = 1024 * 1024
MAX_ROWS = 5_000
REQUIRED_COLUMNS = tuple(InvoiceCreate.model_fields)

# Let invoice validation report long fields on their own row, up to the upload limit.
if csv.field_size_limit() < MAX_FILE_BYTES:
    csv.field_size_limit(MAX_FILE_BYTES)


class CsvFormatError(ValueError):
    """The file cannot be interpreted as a batch of invoice records."""


class RowIssue(BaseModel):
    field: str | None
    code: str
    message: str


class RejectedInvoice(BaseModel):
    row: int
    invoice_number: str | None
    reason: str
    issues: list[RowIssue]


class ValidCsvInvoice(InvoiceCreate):
    """Convert CSV text before applying the shared invoice validation rules."""

    row: int = Field(exclude=True)

    @field_validator("amount_minor", mode="before")
    @classmethod
    def parse_minor_units(cls, value: str) -> int:
        value = value.strip()
        if not re.fullmatch(r"[+-]?[0-9]+", value):
            raise PydanticCustomError("invalid_integer", "Enter a whole number of minor currency units.")
        try:
            return int(value)
        except ValueError:
            raise PydanticCustomError("invalid_integer", "The amount contains too many digits.") from None

    @field_validator("due_date", mode="before")
    @classmethod
    def parse_due_date(cls, value: str) -> date:
        value = value.strip()
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            try:
                return date.fromisoformat(value)
            except ValueError:
                pass
        raise PydanticCustomError("invalid_date", "Enter a valid calendar date in YYYY-MM-DD format.")


class CsvPreview(BaseModel):
    filename: str
    total_invoices: int
    valid_count: int
    rejected_count: int
    valid_invoices: list[ValidCsvInvoice]
    rejected_invoices: list[RejectedInvoice]


def _records(text: str):
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    while True:
        start_line = reader.line_num + 1
        try:
            cells = next(reader, None)
        except csv.Error as exc:
            raise CsvFormatError(f"Invalid CSV starting at line {start_line}: {exc}.") from exc
        if cells is None:
            return
        if cells:  # A truly blank line has no cells. A row of empty fields has cells.
            yield start_line, cells


def _validate_header(header: list[str]) -> None:
    counts = Counter(header)
    missing = [name for name in REQUIRED_COLUMNS if name not in counts]
    duplicates = [name for name, count in counts.items() if count > 1]
    unexpected = [name for name in counts if name not in REQUIRED_COLUMNS]
    problems = []
    if missing:
        problems.append(f"Missing columns: {', '.join(missing)}.")
    if duplicates:
        examples = ", ".join(repr(name[:80]) for name in duplicates[:5])
        problems.append(f"Duplicate columns: {examples}.")
    if unexpected:
        # Limit how much of an unrecognized header is reflected in the response.
        examples = ", ".join(repr(name[:80]) for name in unexpected[:5])
        problems.append(f"Unexpected columns: {examples}.")
    if problems:
        raise CsvFormatError(" ".join(problems))


def preview_invoices_csv(filename: str, content: bytes) -> CsvPreview:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CsvFormatError("Save the CSV using UTF-8 encoding.") from exc
    if "\x00" in text:
        raise CsvFormatError("CSV contains a null byte. Save the CSV as UTF-8 text.")

    records = _records(text)
    header_record = next(records, None)
    if header_record is None:
        raise CsvFormatError(f"The CSV needs a header with these columns: {', '.join(REQUIRED_COLUMNS)}.")
    _, header = header_record
    _validate_header(header)
    invoice_number_index = header.index("invoice_number")
    first_seen: dict[tuple[str, str], int] = {}
    valid: list[ValidCsvInvoice] = []
    rejected: list[RejectedInvoice] = []

    for count, (row, cells) in enumerate(records, start=1):
        if count > MAX_ROWS:
            raise CsvFormatError(f"Split the CSV into files of at most {MAX_ROWS:,} invoice rows.")

        if len(cells) != len(header):
            message = f"Expected {len(header)} columns but found {len(cells)}."
            issues = [RowIssue(field=None, code="column_count", message=message)]
        else:
            try:
                invoice = ValidCsvInvoice(row=row, **dict(zip(header, cells, strict=True)))
            except ValidationError as exc:
                issues = [
                    RowIssue(field=error["loc"][0], code=error["type"], message=error["msg"])
                    for error in exc.errors(include_url=False, include_input=False)
                ]
            else:
                key = invoice_identity(invoice.vendor_name, invoice.invoice_number)
                if key not in first_seen:
                    first_seen[key] = row
                    valid.append(invoice)
                    continue
                message = f"Duplicate invoice for this vendor. The first accepted entry is on line {first_seen[key]}."
                issues = [RowIssue(field="invoice_number", code="duplicate_in_file", message=message)]

        number = cells[invoice_number_index].strip() if invoice_number_index < len(cells) else ""
        messages = (f"{issue.field}: {issue.message}" if issue.field else issue.message for issue in issues)
        rejected.append(RejectedInvoice(
            row=row,
            invoice_number=number or None,
            reason=" ".join(message.rstrip(".") + "." for message in messages),
            issues=issues,
        ))

    return CsvPreview(
        filename=filename,
        total_invoices=len(valid) + len(rejected),
        valid_count=len(valid),
        rejected_count=len(rejected),
        valid_invoices=valid,
        rejected_invoices=rejected,
    )
