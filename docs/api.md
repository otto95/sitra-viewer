# SITRA API

The FastAPI service reads the local canonical Neo4j graph. Run schema setup and import separately; app startup does not ingest data. `GET /api/health` returns `{"status":"ok"}` without contacting Neo4j. HTTP responses are JSON.

## Search and browse

`GET /api/records`

| Parameter | Default | Description |
| --- | --- | --- |
| `q` | omitted | Up to 256 characters of case-insensitive, tokenized free text. Searches the imported raw fields and decoded labels, including periodic fields. Lucene operators are not supported. Blank input browses all records. |
| `from` | omitted | Inclusive lower bound on `reportDate`, in `YYYY-MM-DD` form. |
| `to` | omitted | Inclusive upper bound on `reportDate`, in `YYYY-MM-DD` form. |
| `offset` | `0` | Number of matching records to skip; non-negative. |
| `limit` | `50` | Page size, 1–200. |

Results are sorted by descending score, then ascending `reportDate` (undated last), then by `dataRecordId`. Browse scores are `0`. `total` counts all matches before pagination, including when the requested page is empty. Undated records remain searchable and browsable, but are excluded when either date bound is set. Invalid parameters, including reversed date bounds, return HTTP 422.

```json
{
  "items": [
    {
      "record": {
        "dataRecordId": "680103L/01  ",
        "DATE": "680103",
        "DATAT": "L",
        "reportDate": "1968-01-03",
        "sourceFiles": ["SITRA.txt"]
      },
      "score": 0.89,
      "mapPoints": [
        {
          "pointId": "SITRA.txt:17:2",
          "sourceUtm": "YD123456",
          "mgrsGzd": "48Q",
          "sourceMgrs": "48QYD123456",
          "latitude": 16.6,
          "longitude": 107.0
        }
      ]
    }
  ],
  "total": 1,
  "offset": 0,
  "limit": 50
}
```

`mapPoints` contains every verified set 2 point for the enclosing record, ordered by source row then point ID. It is `[]` for a record with no verified points. A marker opens its enclosing record using `record.dataRecordId`. The list, map and timeline can use the same page; the timeline uses `record.reportDate` where present.

## Exact record IDs

Use `GET /api/records/detail?recordId=…` and `GET /api/records/related?recordId=…`. A `dataRecordId` is an opaque, exact 12-character control key. Do not trim or normalize it. Percent-encode the value using a query builder (for example, `new URLSearchParams({ recordId })`); `680103L/01  ` can be sent as `recordId=680103L%2F01%20%20`. This works even when path handling decodes a slash before matching a route. For IDs that are safe in a single path segment, `GET /api/records/{record_id}` and `GET /api/records/{record_id}/related` are also available. Unknown records return HTTP 404.

## Record details

Response: `{ "record": {}, "periodicSets": [], "entities": [], "mapPoints": [] }`.

- `record` contains raw control and fixed fields, normalized `reportDate` (ISO calendar date), `searchText`, `sourceFiles`, and available decoded code labels. Fixed fields are stored directly here; there is no separate `fixedSets` array. List and related responses use the same record properties except for `searchText`.
- `periodicSets` has one entry per occurrence with `periodicSetId`, `setNumber`, `sourceFile`, `sourceRow`, raw fields including the source line field, decoded labels when available, and a `materials` array of typed material properties and graph `labels`. Repeated source line values do not collapse separate occurrences. Unresolved references remain here with their raw `UTM` and available status but produce no map marker.
- `entities` contains source-backed `REPORTS`, `REFERENCES_UNIT`, and `REPORTS_GEOGRAPHY` edges. Each item has `relationship` (edge type), `evidence` (edge properties, possibly empty), `labels` (entity node labels), and `properties` (entity node properties).
- `mapPoints` has the same shape as in search. Optional raw, decoded, or normalized node properties are omitted when not stored; a missing or unparseable date has no `reportDate`.

## Related records and materials

Response: `{ "recordId": "…", "items": [], "materials": [] }`.

- Each `items` entry contains the other `record`, `linkId`, `status` (`possible` or `definite`), `origin` (`metadata_inferred`), `evidence` (e.g. `shared_unit:<unitKey>` or `shared_place:<locationKey>`), and `daysApart`. Promoted links also include `confirmedAt` (ISO timestamp) and `confirmedBy` (`user_action`). Treat them as **user-confirmed**, not source-stated. Both ends of the link can navigate to the other.
- Each `materials` entry contains `materialKey`, `kind` (`Weapon`, `Ammunition`, or `Provision`), `name`, and sorted, distinct `otherRecordIds`, which can be opened using the detail or related endpoint. This traversal represents shared catalog material referenced in set 4, not an inferred record link; quantities remain on the original occurrences.

`POST /api/links/{link_id}/promote` needs no request body. It changes a possible metadata-inferred link to definite and returns `{"linkId":"…","status":"definite"}`. An unknown or already definite link returns HTTP 409. Promotion preserves the link's inferred origin, evidence, and date distance.

## Integration tests

From `backend/`, run `uv run pytest --no-cov tests/test_phase3_api.py` against a running local Neo4j test database. Set `NEO4J_URI` and `NEO4J_DATABASE` if the database is not at `bolt://localhost:7687` / `neo4j`. The fixture applies the schema, seeds uniquely tagged synthetic records, and removes those records at teardown.
