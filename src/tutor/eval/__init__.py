"""Reports from the pipeline's own records, with no model calls (docs/design/roadmap.md, roadmap 5).

- report.py: reads a workspace's logs and writes its private reports/report.md.
- regression.py: prints two generation runs of the same items side by side.

    python -m tutor.eval report [FOLDER ...]
    python -m tutor.eval compare BATCH_A BATCH_B
"""
