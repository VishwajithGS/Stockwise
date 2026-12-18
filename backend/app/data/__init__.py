"""Offline data pipeline: clean the Online Retail II dataset and seed the database.

Run from backend/:
    python -m app.data.prepare   # xlsx -> cleaned Parquet files + cleaning report
    python -m app.data.seed      # Parquet files -> PostgreSQL
"""
