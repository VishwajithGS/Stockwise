"""Example CSV files for each import. The headers are names the column matcher
recognises exactly, and the examples fit together: the products name the template
suppliers, and the sales use the template SKUs. Importing the three templates in
order works (a test checks it)."""

import csv
import io

from app.data.onboarding.fields import Kind

TEMPLATES: dict[str, tuple[list[str], list[list[str]]]] = {
    "suppliers": (
        ["name", "avg_lead_time_days", "lead_time_std_days", "contact_name", "email", "phone"],
        [
            ["Sharma Traders", "5", "1", "Ravi Sharma", "orders@sharma.example", "+91 98765 43210"],
            ["Green Valley Foods", "3", "", "Anita Rao", "sales@greenvalley.example", ""],
        ],
    ),
    "products": (
        ["sku", "name", "unit_price", "current_stock", "unit_cost", "category", "supplier"],
        [
            ["RICE-5KG", "Basmati rice 5 kg", "650", "40", "520", "Groceries", "Sharma Traders"],
            ["DAL-1KG", "Toor dal 1 kg", "160", "75", "128", "Groceries", "Sharma Traders"],
            ["TEA-500G", "Assam tea 500 g", "₹1,250.00", "12", "", "Beverages", "Green Valley Foods"],
        ],
    ),
    "sales": (
        ["date", "sku", "quantity", "unit_price", "invoice_no", "product_name"],
        [
            ["2025-04-01", "RICE-5KG", "2", "650", "B-1001", "Basmati rice 5 kg"],
            ["2025-04-01", "DAL-1KG", "1", "160", "B-1001", "Toor dal 1 kg"],
            ["2025-04-02", "TEA-500G", "1", "1250", "B-1002", "Assam tea 500 g"],
            ["2025-04-03 18:45", "RICE-5KG", "1", "640", "B-1003", "Basmati rice 5 kg"],
        ],
    ),
    "sales_wide": (
        ["sku", "product_name", "unit_price", "2025-04-01", "2025-04-02", "2025-04-03"],
        [
            ["RICE-5KG", "Basmati rice 5 kg", "650", "2", "", "1"],
            ["DAL-1KG", "Toor dal 1 kg", "160", "1", "0", "3"],
        ],
    ),
}

DESCRIPTIONS = {
    "suppliers": "Suppliers: one row per supplier.",
    "products": "Products: one row per product, with the stock you have now.",
    "sales": "Sales history: one row per sale line (long format).",
    "sales_wide": "Sales history, wide format: one row per product, one column per date, quantities in the cells.",
}


def kind_of(template: str) -> Kind:
    return Kind.SALES if template.startswith("sales") else Kind(template)


def render(template: str) -> str:
    headers, rows = TEMPLATES[template]
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(headers)
    writer.writerows(rows)
    return buf.getvalue()
