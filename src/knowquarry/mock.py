"""Standalone offline worker. Deliberately extractive and incomplete."""

import json
import sys

if __name__ == "__main__":
    request = json.load(sys.stdin)
    rows = request["segments"]
    items = []
    for i in sorted({0, len(rows) // 2, len(rows) - 1}):
        row = rows[i]
        items.append(
            {
                "section": "Walkthrough",
                "kind": "source_claim",
                "text": row["text"],
                "refs": [row["id"]],
                "span": [row["id"], row["id"]],
            }
        )
    print(
        json.dumps(
            {"schema_version": 1, "source_id": request["source_id"], "items": items}
        )
    )
