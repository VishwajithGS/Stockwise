"""Reading a business's own files for onboarding (live mode): pure functions, no database.

    fields.py     what each import kind needs (required / recommended / optional) and the
                  column names each field is recognised by
    files.py      reading .csv and .xlsx into text columns
    columns.py    suggesting a column for each field (exact names, then close matches)
    values.py     cleaning numbers ("₹1,200.50") and detecting date formats per column
    wide.py       reshaping wide sales files (one column per date) into one row per day
    templates.py  example CSV files for each kind

The service that checks rows against the database and writes them is
services/onboarding_service.py.
"""
