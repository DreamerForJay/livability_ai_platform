"""Open-data pipeline for Taichung district indicators (F-01).

Step 1 ``python -m src.data_pipeline.fetch`` downloads each source, keeps only Taichung rows
and writes them to ``data/raw/`` together with ``data/raw/sources.json``.
Step 2 ``python -m src.data_pipeline.build`` reads ``data/raw/`` only (no network) and writes
``data/processed/regions.csv`` plus ``regions_metrics.csv`` and ``regions_meta.json``.
"""
