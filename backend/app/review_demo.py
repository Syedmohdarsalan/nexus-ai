"""Fixed synthetic invoices for exploring the review queue without writing to SQLite."""
from datetime import date

from .models import Invoice, invoice_identity


def demo_invoices():
    # Intake order determines which invoices were available for a vendor's baseline.
    rows = [
        ("NOR-2301", "Northline Freight", "USD", 195_000, 2),
        ("KAV-701", "Kaveri Components", "INR", 7_500_000, 3),
        ("ARC-091", "Arcwell Studio", "EUR", 88_000, 5),
        ("NOR-2302", "Northline Freight", "USD", 210_000, 6),
        ("KAV-702", "Kaveri Components", "INR", 8_200_000, 8),
        ("ARC-092", "Arcwell Studio", "EUR", 96_000, 9),
        ("NOR-2303", "Northline Freight", "USD", 205_000, 10),
        ("KAV-703", "Kaveri Components", "INR", 8_000_000, 11),
        ("ARC-093", "Arcwell Studio", "EUR", 90_000, 12),
        ("NOR-2304", "Northline Freight", "USD", 1_845_000, 14),
        ("KAV-704", "Kaveri Components", "INR", 65_000_000, 17),
        ("ARC-094", "Arcwell Studio", "EUR", 292_500, 13),
        ("VEL-420", "Vela Scientific", "EUR", 1_225_000, 16),
        ("MDN-318", "Madan Supply Co.", "INR", 51_000_000, 18),
        ("NOR-2305", "Northline Freight", "USD", 202_000, 20),
    ]
    for invoice_id, (number, vendor, currency, amount, day) in enumerate(rows, 1):
        vendor_key, invoice_key = invoice_identity(vendor, number)
        yield Invoice(id=invoice_id, invoice_number=number, vendor_name=vendor,
                      vendor_key=vendor_key, invoice_key=invoice_key, amount_minor=amount,
                      currency=currency, due_date=date(2026, 12, day), status="pending_review")
