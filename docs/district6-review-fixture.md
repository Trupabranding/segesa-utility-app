# District 6 Insular reading-cycle review fixture

Generate the standalone synthetic review data in a local checkout:

```sh
python scripts/build_district6_fixture.py > /tmp/segesa-district6-review.json
python -m pytest -q tests/test_district6_fixture.py
```

The fixture represents one monthly cycle in District 6, Insular Region (RI): 15 zones, 756 metering points, and an explicit fixed route order within each zone. Previous readings are synthetic; current readings, dates, incident codes and notes start empty. Every customer, site, meter and account is labelled DEMO. There are no real names, phone numbers, coordinates or credentials. The generator does not connect to a database or create records.

For review, use a zone to walk through route display, compare a sample reading with the staged previous reading, and discuss the steps needed to prepare the district workbook. Do not load the fixture into a live service or use issued account data to replace the synthetic entries in Git.

This JSON is **not** the v2.1 workbook, an importer, pilot acceptance evidence, or an offline-sync implementation. When SEGESA provides the sanctioned anonymised workbook and official catalogue, check the import/export against that workbook's real sheet names, route rows, headers, formulas, hidden columns, logo/protection and new-account rows. The pilot round trip must pass the existing placer without changing its configuration; the mock fixture is not a substitute for that test.
