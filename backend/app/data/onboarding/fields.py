"""The fields each onboarding import understands.

A field is REQUIRED (the import can't run without a column for it), RECOMMENDED
(the import runs, with a warning saying what is lost without it) or OPTIONAL.
`names` are the column headers the field is recognised by, compared after
lower-casing and dropping everything but letters and digits ("Item Code",
"item_code" and "ITEMCODE" are all "itemcode").
"""

from dataclasses import dataclass
from enum import Enum


class Kind(str, Enum):
    SUPPLIERS = "suppliers"
    PRODUCTS = "products"
    SALES = "sales"


class Need(str, Enum):
    REQUIRED = "required"
    RECOMMENDED = "recommended"
    OPTIONAL = "optional"


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    need: Need
    description: str
    names: tuple[str, ...]
    example: str = ""


def header_key(name: object) -> str:
    """Normalised header: lower case, letters and digits only."""
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


SKU_NAMES = ("sku", "itemcode", "productcode", "stockcode", "code", "itemno", "itemnumber", "productid",
             "itemid", "articleno", "articlecode", "partno", "partnumber", "barcode", "skucode")
PRICE_NAMES = ("unitprice", "price", "rate", "sellingprice", "saleprice", "salesprice", "retailprice", "mrp",
               "sp", "listprice", "priceperunit")

SUPPLIER_FIELDS = (
    Field("name", "Supplier name", Need.REQUIRED, "The supplier's name. Products refer to suppliers by this name.",
          ("name", "suppliername", "supplier", "vendor", "vendorname", "company", "companyname"), "Sharma Traders"),
    Field("avg_lead_time_days", "Average lead time (days)", Need.REQUIRED,
          "Days from placing an order to receiving it, on average.",
          ("avgleadtimedays", "avgleadtime", "averageleadtime", "averageleadtimedays", "leadtime", "leadtimedays",
           "leaddays", "deliverydays", "deliverytime", "deliverytimedays"), "5"),
    Field("lead_time_std_days", "Lead time variation (days)", Need.OPTIONAL,
          "How much the lead time varies (standard deviation). Default: 20% of the average.",
          ("leadtimestddays", "leadtimestd", "leadtimesd", "leadtimevariation", "leadtimevariability",
           "leadtimedeviation", "stddev", "std"), "1"),
    Field("contact_name", "Contact name", Need.OPTIONAL, "Who to talk to.",
          ("contactname", "contact", "contactperson", "person"), "Ravi Sharma"),
    Field("email", "Email", Need.OPTIONAL, "", ("email", "emailid", "emailaddress", "mail"), "orders@sharma.example"),
    Field("phone", "Phone", Need.OPTIONAL, "",
          ("phone", "phoneno", "phonenumber", "mobile", "mobileno", "mobilenumber", "telephone", "contactno",
           "contactnumber"), "+91 98765 43210"),
)

PRODUCT_FIELDS = (
    Field("sku", "SKU / item code", Need.REQUIRED, "Your unique code for the product. Sales refer to products by it.",
          SKU_NAMES, "RICE-5KG"),
    Field("name", "Product name", Need.REQUIRED, "", ("name", "productname", "itemname", "description",
                                                        "itemdescription", "product", "item", "title"),
          "Basmati rice 5 kg"),
    Field("unit_price", "Selling price", Need.REQUIRED, "Price per unit, in the business currency.", PRICE_NAMES, "650"),
    Field("current_stock", "Current stock", Need.REQUIRED, "Units in stock now. Recorded as opening stock.",
          ("currentstock", "stock", "stockonhand", "onhand", "qtyonhand", "quantityonhand", "closingstock",
           "inventory", "available", "availableqty", "balance", "balanceqty", "qty", "quantity"), "40"),
    Field("unit_cost", "Purchase cost", Need.RECOMMENDED,
          "What one unit costs you. Without it, profit, the what-if simulator and stock value use an estimate "
          "(60% of the price), labelled synthetic.",
          ("unitcost", "cost", "costprice", "purchaseprice", "purchasecost", "buyingprice", "cp", "landedcost"), "520"),
    Field("category", "Category", Need.RECOMMENDED, "Used to group analytics. Missing categories are created.",
          ("category", "categoryname", "productcategory", "group", "itemgroup", "department", "type"), "Groceries"),
    Field("supplier", "Supplier", Need.RECOMMENDED,
          "The supplier's name, as in the suppliers import. Without it, reorder suggestions use a 7-day lead time "
          "and can't be grouped into purchase orders.",
          ("supplier", "suppliername", "vendor", "vendorname"), "Sharma Traders"),
)

SALES_FIELDS = (
    Field("date", "Date", Need.REQUIRED, "The sale date (a time is optional).",
          ("date", "saledate", "salesdate", "billdate", "invoicedate", "orderdate", "transactiondate", "txndate",
           "datetime", "day", "soldat", "soldon"), "2025-04-03"),
    Field("sku", "SKU / item code", Need.REQUIRED, "Must match a product's SKU (or be created, if you choose).",
          SKU_NAMES, "RICE-5KG"),
    Field("quantity", "Quantity", Need.REQUIRED, "Units sold (whole numbers; returns are skipped).",
          ("quantity", "qty", "units", "unitssold", "qtysold", "quantitysold", "pcs", "nos", "count"), "2"),
    Field("unit_price", "Price per unit", Need.REQUIRED, "Selling price per unit on that sale.", PRICE_NAMES, "650"),
    Field("invoice_no", "Invoice / bill number", Need.RECOMMENDED,
          "Groups lines bought together. Without it, market basket analysis ignores these sales.",
          ("invoiceno", "invoice", "invoicenumber", "invoiceid", "billno", "billnumber", "bill", "receiptno",
           "receiptnumber", "orderno", "ordernumber", "orderid", "voucherno", "transactionid", "txnid"), "B-1001"),
    Field("product_name", "Product name", Need.OPTIONAL, "Used as the name when an unknown SKU is created.",
          ("productname", "itemname", "name", "description", "itemdescription", "product", "item"),
          "Basmati rice 5 kg"),
)

FIELDS: dict[Kind, tuple[Field, ...]] = {
    Kind.SUPPLIERS: SUPPLIER_FIELDS,
    Kind.PRODUCTS: PRODUCT_FIELDS,
    Kind.SALES: SALES_FIELDS,
}

# Wide sales files: one row per product, one column per date. Only these fields are
# mapped; every column whose header reads as a date holds quantities.
WIDE_SALES_KEYS = ("sku", "unit_price", "product_name")


def fields_for(kind: Kind, wide: bool = False) -> tuple[Field, ...]:
    fields = FIELDS[kind]
    if kind is Kind.SALES and wide:
        return tuple(
            Field(f.key, f.label, Need.OPTIONAL if f.key == "unit_price" else f.need,
                  "Price per unit. Default: the product's selling price." if f.key == "unit_price" else f.description,
                  f.names, f.example)
            for f in fields if f.key in WIDE_SALES_KEYS
        )
    return fields


def required_keys(kind: Kind, wide: bool = False) -> list[str]:
    return [f.key for f in fields_for(kind, wide) if f.need is Need.REQUIRED]
