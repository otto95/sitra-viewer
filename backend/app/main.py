import os
import re
from datetime import date
from functools import lru_cache
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query
from neo4j import Driver, GraphDatabase, ManagedTransaction
from neo4j.time import Date, DateTime

from app.graph_schema import promote_possible_link, record_material_network

app = FastAPI(title="SITRA Viewer API", version="0.2.0")

MAP_POINTS = """COLLECT {
    MATCH (record)-[:HAS_PERIODIC_SET]->(point:PeriodicSet {setNumber: 2, coordinateStatus: 'verified'})
    WHERE point.latitude IS NOT NULL AND point.longitude IS NOT NULL
    RETURN point {pointId: point.periodicSetId, sourceUtm: point.UTM,
                  .mgrsGzd, .sourceMgrs, .latitude, .longitude} AS mapPoint
    ORDER BY point.sourceRow, point.periodicSetId
} AS mapPoints"""

RECORD_DETAIL = """
MATCH (record:DataRecord {dataRecordId: $record_id})
RETURN properties(record) AS record,
       COLLECT {
           MATCH (record)-[:HAS_PERIODIC_SET]->(occurrence:PeriodicSet)
           RETURN occurrence {.*, materials: COLLECT {
               MATCH (occurrence)-[:ABOUT]->(material:Material)
               RETURN material {.*, labels: labels(material)} AS item ORDER BY material.materialKey
           }} AS periodicSet
           ORDER BY occurrence.setNumber, occurrence.sourceFile, occurrence.sourceRow, occurrence.periodicSetId
       } AS periodicSets,
       COLLECT {
           MATCH (record)-[edge:REPORTS|REFERENCES_UNIT|REPORTS_GEOGRAPHY]->(entity)
           RETURN {relationship: type(edge), evidence: properties(edge),
                   labels: labels(entity), properties: properties(entity)} AS item
           ORDER BY type(edge), coalesce(entity.eventId, entity.unitKey, entity.locationKey),
                    edge.sourceFile, edge.sourceRow, edge.periodicSetId, edge.sourceField, edge.rank
       } AS entities,
""" + MAP_POINTS

RELATED_RECORDS = """
MATCH (record:DataRecord {dataRecordId: $record_id})
RETURN COLLECT {
    MATCH (record)-[link:RELATED_TO]-(other:DataRecord)
    RETURN link {.*, record: properties(other)} AS item
    ORDER BY other.reportDate, other.dataRecordId, link.linkId
} AS items
"""


@lru_cache
def get_driver() -> Driver:
    return GraphDatabase.driver(os.getenv("NEO4J_URI", "bolt://localhost:7687"))


def _database() -> str:
    return os.getenv("NEO4J_DATABASE", "neo4j")


def _serialize(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _serialize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    if isinstance(value, (Date, DateTime)):
        return value.iso_format()
    return value


@app.get("/api/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}


def _parse_date(value: str | None) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="date bounds must be valid calendar dates") from exc


def _search_page(
    tx: ManagedTransaction, prefix: str, parameters: dict[str, Any]
) -> tuple[int, list[dict[str, Any]]]:
    total = tx.run(prefix + " RETURN count(record) AS total", parameters).single(strict=True)["total"]
    items = tx.run(prefix + """
        WITH record, score
        ORDER BY score DESC, record.reportDate, record.dataRecordId
        SKIP $offset LIMIT $limit
        RETURN properties(record) AS record, score, """ + MAP_POINTS + """
        ORDER BY score DESC, record.reportDate, record.dataRecordId
        """, parameters).data()
    for item in items:
        item["record"].pop("searchText", None)
    return total, items


DateBound = Annotated[str | None, Query(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
RecordId = Annotated[str, Query(alias="recordId")]
GraphDriver = Annotated[Driver, Depends(get_driver)]


@app.get("/api/records", tags=["records"])
def get_records(
    driver: GraphDriver,
    q: Annotated[str | None, Query(max_length=256)] = None,
    from_date: Annotated[DateBound, Query(alias="from")] = None,
    to_date: Annotated[DateBound, Query(alias="to")] = None,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    lower, upper = _parse_date(from_date), _parse_date(to_date)
    if lower is not None and upper is not None and lower > upper:
        raise HTTPException(status_code=422, detail="from must be on or before to")

    parameters: dict[str, Any] = {"offset": offset, "limit": limit}
    text = " ".join((q or "").lower().split())
    if text:
        # Full-text queries use Lucene syntax even when supplied as a Cypher parameter.
        parameters["query"] = re.sub(r'([+\-!(){}\[\]^"~*?:\\/&|])', r"\\\1", text)
        prefix = """CALL db.index.fulltext.queryNodes('data_record_search', $query) YIELD node, score
                    WITH node AS record, score"""
    else:
        prefix = "MATCH (record:DataRecord) WITH record, 0.0 AS score"
    conditions = []
    if lower is not None:
        conditions.append("record.reportDate >= $from_date")
        parameters["from_date"] = lower
    if upper is not None:
        conditions.append("record.reportDate <= $to_date")
        parameters["to_date"] = upper
    if conditions:
        prefix += " WHERE " + " AND ".join(conditions)

    with driver.session(database=_database()) as session:
        total, items = session.execute_read(_search_page, prefix, parameters)
    return {"items": _serialize(items), "total": total, "offset": offset, "limit": limit}


@app.get("/api/records/detail", tags=["records"])
def get_record_by_query(record_id: RecordId, driver: GraphDriver) -> dict[str, Any]:
    return get_record(record_id, driver)


@app.get("/api/records/related", tags=["records"])
def get_related_records_by_query(record_id: RecordId, driver: GraphDriver) -> dict[str, Any]:
    return get_related_records(record_id, driver)


@app.get("/api/records/{record_id}", tags=["records"])
def get_record(record_id: str, driver: GraphDriver) -> dict[str, Any]:
    with driver.session(database=_database()) as session:
        result = session.run(RECORD_DETAIL, record_id=record_id).single()
    if result is None:
        raise HTTPException(status_code=404, detail="record not found")
    return _serialize(dict(result))


@app.get("/api/records/{record_id}/related", tags=["records"])
def get_related_records(record_id: str, driver: GraphDriver) -> dict[str, Any]:
    with driver.session(database=_database()) as session:
        result = session.run(RELATED_RECORDS, record_id=record_id).single()
    if result is None:
        raise HTTPException(status_code=404, detail="record not found")
    items = result["items"]
    for item in items:
        item["record"].pop("searchText", None)
    materials = record_material_network(driver, record_id, _database())
    for material in materials:
        material["otherRecordIds"].sort()
    return {"recordId": record_id, "items": _serialize(items), "materials": materials}


@app.post("/api/links/{link_id}/promote", tags=["links"])
def promote_link(link_id: str, driver: GraphDriver) -> dict[str, str]:
    if not promote_possible_link(driver, link_id, _database()):
        raise HTTPException(status_code=409, detail="possible link not found or already definite")
    return {"linkId": link_id, "status": "definite"}
