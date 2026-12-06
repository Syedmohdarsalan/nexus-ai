"""Deterministic synthetic invoices and review decisions for the demo store."""
from datetime import date, datetime, time, timedelta, timezone
from random import Random
from uuid import NAMESPACE_URL, uuid5

from .models import Invoice, invoice_identity

DEMO_COUNT = 12_000
REGIONS = ("Aster", "Briar", "Cairn", "Dover", "Elm", "Fern", "Grove", "Hazel", "Indigo", "Juniper",
           "Kestrel", "Laurel", "Marsh", "Nettle", "Orchid", "Pine", "Quartz", "Reed", "Sorrel", "Tamarind")
SECTORS = ("Freight", "Precision Parts", "Data Systems", "Packaging", "Scientific Supply", "Printing",
           "Industrial Tools", "Engineering", "Textiles", "Energy Services", "Office Supply", "Foods")


def _invoice(invoice_id, number, vendor, currency, amount, due):
    vendor_key, invoice_key = invoice_identity(vendor, number)
    return Invoice(id=invoice_id, invoice_number=number, vendor_name=vendor,
                   vendor_key=vendor_key, invoice_key=invoice_key, amount_minor=amount,
                   currency=currency, due_date=due, status="pending_review")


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
        yield _invoice(invoice_id, number, vendor, currency, amount, date(2026, 12, day))

    rng = Random(18471)
    vendors = [f"{region} {sector}" for region in REGIONS for sector in SECTORS]
    for invoice_id in range(len(rows) + 1, DEMO_COUNT + 1):
        vendor_index = (invoice_id * 37) % len(vendors)
        currency = ("USD", "INR", "EUR")[vendor_index % 3]
        scale = 60 if currency == "INR" else 1
        typical = scale * (31_000 + (vendor_index * 1423) % 182_000)
        amount = typical * rng.randint(75, 125) // 100
        if invoice_id % 47 == 0:
            amount += 50_000_000 if currency == "INR" else 1_000_000
        elif invoice_id % 17 == 0:
            amount *= 5
        due = date(2027, 1, 1) + timedelta(days=(invoice_id - 16) // 25 + rng.randrange(30))
        yield _invoice(invoice_id, f"NX-{invoice_id:06}", vendors[vendor_index], currency, amount, due)


EXAMPLES = {
    10: [("escalated", "Mira Shah", "Requested the freight order and delivery receipts to explain the increase.", "2026-11-27T09:35:00Z")],
    12: [("cleared", "Alex Morgan", "Matched the project fee to the signed statement of work and three completed milestones.", "2026-11-27T11:20:00Z")],
    13: [("escalated", "Mira Shah", "Asked procurement to reconcile the equipment order with the invoice.", "2026-11-26T10:15:00Z"),
         ("open", "Alex Morgan", "Procurement supplied the purchase order. Reopened for a line-by-line check.", "2026-11-27T14:05:00Z")],
}


def review_events(invoice):
    """Build event metadata oldest first. Every event takes the stored invoice assessment."""
    history = EXAMPLES.get(invoice.id, [])
    if invoice.id > 15:
        reviewed_on = datetime.combine(invoice.due_date - timedelta(days=8), time(10, 30), tzinfo=timezone.utc)
        first = reviewed_on.isoformat()
        if invoice.id % 19 == 0:
            history = [("escalated", "Procurement desk", "Requested the delivery record for reconciliation.", first),
                       ("open", "Review desk", "Delivery record received for a second check.",
                        (reviewed_on + timedelta(days=1)).isoformat())]
        elif invoice.id % 7 == 0:
            history = [("cleared", "Review desk", "Matched the purchase order and delivery receipt.", first)]
        elif invoice.id % 11 == 0:
            history = [("escalated", "Procurement desk", "Requested the supporting order for verification.", first)]
    return [
        {"version": index, "state": state, "reviewer": reviewer, "note": note, "created_at": stamp,
         "request_id": str(uuid5(NAMESPACE_URL, f"nexus-demo/{invoice.id}/{index}"))}
        for index, (state, reviewer, note, stamp) in enumerate(history, 1)
    ]
