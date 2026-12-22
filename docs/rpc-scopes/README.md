# RPC scope notes

One JSON file for each restored feature, for example `shops.json`: `{"/api.Shop/List": "what works and what is missing"}`.
[`tools/rpc_coverage.py`](../../tools/rpc_coverage.py) copies the notes into the [coverage table](../rpc-coverage-6.1.1.csv).
A route has its note in one file only. Older notes are still in the table itself.
