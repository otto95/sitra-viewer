import os
import re
from datetime import date
from functools import lru_cache
from typing import Annotated, Any, Literal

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
    tx: ManagedTransaction, prefix: str, parameters: dict[str, Any], distinct: bool = False
) -> tuple[int, list[dict[str, Any]]]:
    count_expr = "count(DISTINCT record)" if distinct else "count(record)"
    total = tx.run(prefix + f" RETURN {count_expr} AS total", parameters).single(strict=True)["total"]
    with_clause = "WITH DISTINCT record, score" if distinct else "WITH record, score"
    items = tx.run(prefix + f"""
        {with_clause}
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
NodeType = Literal["DataRecord", "Event", "Unit", "Location", "Material"]

OPTION_DEFS: dict[tuple[str, str], dict[str, str]] = {
    ("DataRecord", "dataType"): {"label": "Data type (DATAT)", "kind": "record"},
    ("DataRecord", "sourceFile"): {"label": "Source file", "kind": "record"},
    ("DataRecord", "reportTypeLabel"): {"label": "Report type", "kind": "record"},
    ("DataRecord", "force"): {"label": "Force (FNATL)", "kind": "record"},
    ("Event", "name"): {"label": "Name", "kind": "entity"},
    ("Event", "eventType"): {"label": "Event type", "kind": "label"},
    ("Event", "opcodLabel"): {"label": "Operation code label", "kind": "record"},
    ("Unit", "designation"): {"label": "Designation", "kind": "entity"},
    ("Unit", "service"): {"label": "Service/nationality", "kind": "record"},
    ("Unit", "kind"): {"label": "Echelon", "kind": "record"},
    ("Location", "name"): {"label": "Name", "kind": "entity"},
    ("Location", "kind"): {"label": "Location kind", "kind": "label"},
    ("Material", "name"): {"label": "Name", "kind": "entity"},
    ("Material", "kind"): {"label": "Material kind", "kind": "label"},
}

OPTION_QUERIES: dict[tuple[str, str], str] = {
    ("DataRecord", "dataType"): """
        MATCH (n:DataRecord) WHERE n.DATAT IS NOT NULL
        WITH coalesce(n.dataTypeLabel, n.DATAT) AS label, n.DATAT AS value
        WHERE $q = '' OR toLower(label) CONTAINS $q OR toLower(value) CONTAINS $q
        RETURN DISTINCT label, value ORDER BY label LIMIT $limit""",
    ("DataRecord", "sourceFile"): """
        MATCH (n:DataRecord) UNWIND coalesce(n.sourceFiles, []) AS value
        WITH value WHERE $q = '' OR toLower(value) CONTAINS $q
        RETURN DISTINCT value AS label, value AS value ORDER BY label LIMIT $limit""",
    ("DataRecord", "reportTypeLabel"): """
        MATCH (n:DataRecord) WHERE n.reportTypeLabel IS NOT NULL
        WITH n.reportTypeLabel AS value
        WHERE $q = '' OR toLower(value) CONTAINS $q
        RETURN DISTINCT value AS label, value AS value ORDER BY label LIMIT $limit""",
    ("DataRecord", "force"): """
        MATCH (n:DataRecord) WHERE n.FNATL IS NOT NULL
        WITH coalesce(n.fnatlLabel, n.FNATL) AS label, n.FNATL AS value
        WHERE $q = '' OR toLower(label) CONTAINS $q OR toLower(value) CONTAINS $q
        RETURN DISTINCT label, value ORDER BY label LIMIT $limit""",
    ("Event", "name"): """
        MATCH (n:Event) WHERE n.name IS NOT NULL
        WITH n.name AS label, n.eventId AS value
        WHERE $q = '' OR toLower(label) CONTAINS $q OR toLower(value) CONTAINS $q
        RETURN DISTINCT label, value ORDER BY label LIMIT $limit""",
    ("Event", "eventType"): """
        MATCH (n:Event)
        UNWIND [l IN labels(n) WHERE l <> 'Event'] AS value
        WITH value WHERE $q = '' OR toLower(value) CONTAINS $q
        RETURN DISTINCT value AS label, value AS value ORDER BY label LIMIT $limit""",
    ("Event", "opcodLabel"): """
        MATCH (n:Event) WHERE n.opcodLabel IS NOT NULL
        WITH n.opcodLabel AS value
        WHERE $q = '' OR toLower(value) CONTAINS $q
        RETURN DISTINCT value AS label, value AS value ORDER BY label LIMIT $limit""",
    ("Unit", "designation"): """
        MATCH (n:Unit) WHERE n.designation IS NOT NULL
        WITH n.designation AS label, n.unitKey AS value, n.kind AS kind, n.service AS service
        WHERE $q = '' OR toLower(label) CONTAINS $q OR toLower(coalesce(kind,'')) CONTAINS $q
        RETURN DISTINCT label, value, kind, service ORDER BY label LIMIT $limit""",
    ("Unit", "service"): """
        MATCH (n:Unit) WHERE n.service IS NOT NULL
        WITH n.service AS value
        WHERE $q = '' OR toLower(value) CONTAINS $q
        RETURN DISTINCT value AS label, value AS value ORDER BY label LIMIT $limit""",
    ("Unit", "kind"): """
        MATCH (n:Unit) WHERE n.kind IS NOT NULL
        WITH n.kind AS value
        WHERE $q = '' OR toLower(value) CONTAINS $q
        RETURN DISTINCT value AS label, value AS value ORDER BY label LIMIT $limit""",
    ("Location", "name"): """
        MATCH (n:Location) WHERE n.name IS NOT NULL
        WITH n.name AS label, n.locationKey AS value,
             [l IN labels(n) WHERE l <> 'Location'][0] AS kind
        WHERE $q = '' OR toLower(label) CONTAINS $q
        RETURN DISTINCT label, value, kind ORDER BY label LIMIT $limit""",
    ("Location", "kind"): """
        MATCH (n:Location)
        UNWIND [l IN labels(n) WHERE l <> 'Location'] AS value
        WITH value WHERE $q = '' OR toLower(value) CONTAINS $q
        RETURN DISTINCT value AS label, value AS value ORDER BY label LIMIT $limit""",
    ("Material", "name"): """
        MATCH (n:Material) WHERE n.name IS NOT NULL
        WITH n.name AS label, n.materialKey AS value, n.kind AS kind
        WHERE $q = '' OR toLower(label) CONTAINS $q OR toLower(coalesce(kind,'')) CONTAINS $q
        RETURN DISTINCT label, value, kind ORDER BY label LIMIT $limit""",
    ("Material", "kind"): """
        MATCH (n:Material) WHERE n.kind IS NOT NULL
        WITH n.kind AS value
        WHERE $q = '' OR toLower(value) CONTAINS $q
        RETURN DISTINCT value AS label, value AS value ORDER BY label LIMIT $limit""",
}


@app.get("/api/search/options", tags=["records"])
def get_search_options(
    driver: GraphDriver,
    nodeType: NodeType = Query(...),
    field: str = Query(..., min_length=1),
    q: str = Query("", max_length=128),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    key = (nodeType, field)
    query = OPTION_QUERIES.get(key)
    if query is None:
        raise HTTPException(status_code=422, detail="unsupported nodeType/field combination")
    with driver.session(database=_database()) as session:
        rows = session.run(query, q=q.strip().lower(), limit=limit).data()
    return {"nodeType": nodeType, "field": field, "items": _serialize(rows)}

@app.get("/api/records", tags=["records"])
def get_records(
    driver: GraphDriver,
    q: Annotated[str | None, Query(max_length=256)] = None,
    from_date: Annotated[DateBound, Query(alias="from")] = None,
    to_date: Annotated[DateBound, Query(alias="to")] = None,
    nodeType: NodeType | None = None,
    field: str | None = None,
    value: str | None = None,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    lower, upper = _parse_date(from_date), _parse_date(to_date)
    if lower is not None and upper is not None and lower > upper:
        raise HTTPException(status_code=422, detail="from must be on or before to")

    parameters: dict[str, Any] = {"offset": offset, "limit": limit}
    text = " ".join((q or "").lower().split())
    if text:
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

    structured = _structured_filter(nodeType, field, value)
    distinct = False
    if structured:
        prefix += structured["match"]
        conditions.extend(structured["conditions"])
        parameters.update(structured["parameters"])
        distinct = bool(structured["match"])

    if conditions:
        prefix += " WHERE " + " AND ".join(conditions)

    with driver.session(database=_database()) as session:
        total, items = session.execute_read(_search_page, prefix, parameters, distinct)
    return {"items": _serialize(items), "total": total, "offset": offset, "limit": limit}


def _structured_filter(nodeType: str | None, field: str | None, value: str | None) -> dict[str, Any] | None:
    if not nodeType and not field and not value:
        return None
    if not nodeType or not field or value is None or value == "":
        raise HTTPException(status_code=422, detail="nodeType, field, and value are required together")
    key = (nodeType, field)
    if key not in OPTION_DEFS:
        raise HTTPException(status_code=422, detail="unsupported nodeType/field combination")

    match = ""
    conditions: list[str] = []
    params: dict[str, Any] = {"filterValue": value}

    if key == ("DataRecord", "dataType"):
        conditions.append("record.DATAT = $filterValue")
    elif key == ("DataRecord", "sourceFile"):
        conditions.append("$filterValue IN coalesce(record.sourceFiles, [])")
    elif key == ("DataRecord", "reportTypeLabel"):
        conditions.append("record.reportTypeLabel = $filterValue")
    elif key == ("DataRecord", "force"):
        conditions.append("record.FNATL = $filterValue")
    elif key == ("Event", "name"):
        match = " MATCH (record)-[:REPORTS]->(event:Event {eventId: $filterValue})"
    elif key == ("Event", "eventType"):
        match = " MATCH (record)-[:REPORTS]->(event:Event)"
        conditions.append("$filterValue IN labels(event)")
    elif key == ("Event", "opcodLabel"):
        match = " MATCH (record)-[:REPORTS]->(event:Event {opcodLabel: $filterValue})"
    elif key == ("Unit", "designation"):
        match = " MATCH (record)-[:REFERENCES_UNIT]->(unit:Unit {unitKey: $filterValue})"
    elif key == ("Unit", "service"):
        match = " MATCH (record)-[:REFERENCES_UNIT]->(unit:Unit {service: $filterValue})"
    elif key == ("Unit", "kind"):
        match = " MATCH (record)-[:REFERENCES_UNIT]->(unit:Unit {kind: $filterValue})"
    elif key == ("Location", "name"):
        match = " MATCH (record)-[:REPORTS_GEOGRAPHY]->(location:Location {locationKey: $filterValue})"
    elif key == ("Location", "kind"):
        match = " MATCH (record)-[:REPORTS_GEOGRAPHY]->(location:Location)"
        conditions.append("$filterValue IN labels(location)")
    elif key == ("Material", "name"):
        match = " MATCH (record)-[:HAS_PERIODIC_SET]->(:PeriodicSet)-[:ABOUT]->(material:Material {materialKey: $filterValue})"
    elif key == ("Material", "kind"):
        match = " MATCH (record)-[:HAS_PERIODIC_SET]->(:PeriodicSet)-[:ABOUT]->(material:Material {kind: $filterValue})"
    else:
        raise HTTPException(status_code=422, detail="unsupported nodeType/field combination")
    return {"match": match, "conditions": conditions, "parameters": params}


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
