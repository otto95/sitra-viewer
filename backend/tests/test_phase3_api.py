import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from neo4j import GraphDatabase

from app.graph_schema import apply_schema, infer_record_links, related_link_id
from app.main import app, get_driver


@pytest.mark.parametrize("params", [
    {"offset": -1}, {"limit": 0}, {"limit": 201}, {"q": "x" * 257},
    {"from": "680103"}, {"to": "1968-02-30"}, {"from": "1968-01-10", "to": "1968-01-03"},
])
def test_search_rejects_invalid_parameters(params):
    with TestClient(app) as client:
        assert client.get("/api/records", params=params).status_code == 422


def test_health_and_required_record_id():
    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        for route in ("detail", "related"):
            assert client.get(f"/api/records/{route}").status_code == 422


@pytest.fixture(scope="module")
def graph():
    database = os.getenv("NEO4J_DATABASE", "neo4j")
    uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    tag = uuid4().hex
    first, other, undated = (f"{tag[:7]}/+#  ", f"{tag[:7]}other", f"{tag[:7]}nodte")
    fixed, periodic, decoded = (prefix + tag for prefix in ("fixed", "periodic", "decoded"))
    with GraphDatabase.driver(uri) as driver:
        apply_schema(driver, database)
        driver.execute_query("CALL db.awaitIndexes(60)", database_=database)
        try:
            driver.execute_query("""
                CREATE (a:DataRecord:LargeScaleOperation {dataRecordId: $first, apiTestRun: $tag,
                    reportDate: date('1968-01-03'), DATE: '68003J', sourceFiles: ['test.txt'],
                    OPNAM: $fixed + ' ', searchText: $tag + ' ' + $fixed + ' ' + $periodic + ' ' + $decoded})
                CREATE (b:DataRecord {dataRecordId: $other, apiTestRun: $tag,
                    reportDate: date('1968-01-10'), searchText: $tag})
                CREATE (:DataRecord {dataRecordId: $undated, apiTestRun: $tag, DATE: 'invalid', searchText: $tag})
                CREATE (a)-[:REPORTS]->(:Event:Operation {eventId: $tag, apiTestRun: $tag})
                CREATE (a)-[:REPORTS_GEOGRAPHY {sourceField: 'PRVC1'}]->
                    (:Location:Province {locationKey: $tag, apiTestRun: $tag})
                CREATE (a)-[:REFERENCES_UNIT {sourceRow: 2}]->
                    (unit:Unit {unitKey: $tag, apiTestRun: $tag, resolved: true})
                CREATE (b)-[:REFERENCES_UNIT]->(unit)
                CREATE (a)-[:HAS_PERIODIC_SET]->(firstLoss:PeriodicSet {periodicSetId: $tag + ':a-loss',
                    apiTestRun: $tag, setNumber: 4, TSLIN: '001', sourceFile: 'test.txt', sourceRow: 2,
                    NODES: '00002', LSCAT: '0', LSCATLabel: $decoded, LUNIT: $periodic + ' '})
                CREATE (b)-[:HAS_PERIODIC_SET]->(otherLoss:PeriodicSet {periodicSetId: $tag + ':b-loss',
                    apiTestRun: $tag, setNumber: 4, sourceFile: 'test.txt', sourceRow: 4})
                CREATE (material:Material:Weapon {materialKey: $tag + ':weapon', apiTestRun: $tag,
                    kind: 'Weapon', name: 'Small arms'})
                CREATE (firstLoss)-[:ABOUT]->(material), (otherLoss)-[:ABOUT]->(material)
                CREATE (a)-[:HAS_PERIODIC_SET]->(secondLoss:PeriodicSet {periodicSetId: $tag + ':a-loss-2',
                    apiTestRun: $tag, setNumber: 4, TSLIN: '001', sourceFile: 'test.txt', sourceRow: 3})
                CREATE (secondLoss)-[:ABOUT]->(:Material:Ammunition {materialKey: $tag + ':ammo',
                    apiTestRun: $tag, kind: 'Ammunition', name: 'Rounds'})
                CREATE (a)-[:HAS_PERIODIC_SET]->(provision:PeriodicSet {periodicSetId: $tag + ':a-loss-3',
                    apiTestRun: $tag, setNumber: 4, sourceFile: 'test.txt', sourceRow: 5})
                CREATE (provision)-[:ABOUT]->(:Material:Provision {materialKey: $tag + ':provision',
                    apiTestRun: $tag, kind: 'Provision', name: 'Supplies'})
                WITH a
                UNWIND [1, 2, 3] AS row
                CREATE (a)-[:HAS_PERIODIC_SET]->(point:PeriodicSet {periodicSetId: $tag + ':point:' + toString(row),
                    apiTestRun: $tag, setNumber: 2, sourceRow: row, sourceFile: 'test.txt',
                    coordinateStatus: CASE row WHEN 3 THEN 'ambiguous' ELSE 'verified' END,
                    UTM: 'YD123456'})
                FOREACH (_ IN CASE WHEN row < 3 THEN [1] ELSE [] END |
                    SET point.latitude = 16.6, point.longitude = 107.0 + row / 1000.0,
                        point.mgrsGzd = '48Q', point.sourceMgrs = '48QYD123456')
                """, database_=database, tag=tag, first=first, other=other, undated=undated,
                fixed=fixed, periodic=periodic, decoded=decoded)
            assert infer_record_links(driver, first, database) == 1
            app.dependency_overrides[get_driver] = lambda: driver
            with TestClient(app) as client:
                yield client, first, other, undated, tag, (fixed, periodic, decoded)
        finally:
            app.dependency_overrides.pop(get_driver, None)
            driver.execute_query("MATCH (n {apiTestRun: $tag}) DETACH DELETE n", database_=database, tag=tag)


def test_search_date_filter_pagination_and_map_points(graph):
    client, first, other, undated, tag, terms = graph
    params = {"q": tag, "from": "1968-01-03", "to": "1968-01-10", "limit": 1}
    page = client.get("/api/records", params=params)
    assert page.status_code == 200
    body = page.json()
    assert body["total"] == 2 and body["limit"] == 1 and body["offset"] == 0
    # Relevance can favor the shorter document; each result must appear exactly once.
    second = client.get("/api/records", params=params | {"offset": 1}).json()
    results = {item["record"]["dataRecordId"]: item for p in (body, second) for item in p["items"]}
    assert set(results) == {first, other}
    assert results[first]["record"]["reportDate"] == "1968-01-03"
    points = results[first]["mapPoints"]
    assert [point["pointId"] for point in points] == [f"{tag}:point:1", f"{tag}:point:2"]
    assert points[0]["sourceUtm"] == "YD123456" and points[0]["sourceMgrs"] == "48QYD123456"
    assert points[1]["longitude"] == pytest.approx(107.002)
    assert results[other]["mapPoints"] == []
    assert client.get("/api/records", params=params | {"offset": 2}).json() == {
        "items": [], "total": 2, "limit": 1, "offset": 2,
    }
    unfiltered = client.get("/api/records", params={"q": tag}).json()
    records = {item["record"]["dataRecordId"]: item["record"] for item in unfiltered["items"]}
    assert set(records) == {first, other, undated}
    assert records[undated]["DATE"] == "invalid" and "reportDate" not in records[undated]
    assert all(item["score"] > 0 for item in unfiltered["items"])
    for term in terms:
        match = client.get("/api/records", params={"q": f"({term.upper()})"}).json()
        assert [item["record"]["dataRecordId"] for item in match["items"]] == [first]
    browse = client.get("/api/records", params={"from": "1968-01-03", "to": "1968-01-03", "limit": 200})
    assert browse.status_code == 200 and all(item["score"] == 0 for item in browse.json()["items"])


def test_detail_preserves_exact_id_source_and_graph_entities(graph):
    client, first, other, _, tag, terms = graph
    result = client.get("/api/records/detail", params={"recordId": first})
    assert result.status_code == 200
    body = result.json()
    assert body["record"]["dataRecordId"] == first
    assert body["record"]["reportDate"] == "1968-01-03"
    assert body["record"]["DATE"] == "68003J"
    assert body["record"]["OPNAM"] == terms[0] + " "
    assert body["record"]["sourceFiles"] == ["test.txt"]
    ambiguous = body["periodicSets"][2]
    assert ambiguous["coordinateStatus"] == "ambiguous" and "latitude" not in ambiguous
    losses = body["periodicSets"][3:5]
    assert [row["TSLIN"] for row in losses] == ["001", "001"]
    assert {(row["sourceFile"], row["sourceRow"]) for row in losses} == {("test.txt", 2), ("test.txt", 3)}
    assert losses[0]["LSCATLabel"] == terms[2]
    assert "Weapon" in losses[0]["materials"][0]["labels"]
    assert len(body["mapPoints"]) == 2
    entities = {entity["relationship"]: entity for entity in body["entities"]}
    assert entities["REPORTS"]["properties"]["eventId"] == tag
    assert entities["REPORTS_GEOGRAPHY"]["evidence"] == {"sourceField": "PRVC1"}
    assert entities["REFERENCES_UNIT"]["properties"]["resolved"] is True
    assert client.get(f"/api/records/{other}").json()["record"]["dataRecordId"] == other
    assert client.get("/api/records/detail", params={"recordId": first.strip()}).status_code == 404


def test_related_materials_and_promotion(graph):
    client, first, other, undated, tag, _ = graph
    query = {"recordId": first}
    link_id = related_link_id(first, other)
    result = client.get("/api/records/related", params=query)
    assert result.status_code == 200
    body = result.json()
    assert body["recordId"] == first
    assert {item["kind"]: item["otherRecordIds"] for item in body["materials"]} == {
        "Weapon": [other], "Ammunition": [], "Provision": [],
    }
    before, = body["items"]
    assert before["linkId"] == link_id and before["record"]["dataRecordId"] == other
    assert before["daysApart"] == 7 and before["evidence"] == [f"shared_unit:{tag}"]
    assert before["status"] == "possible" and before["origin"] == "metadata_inferred"
    assert client.get(f"/api/records/{other}/related").json()["items"][0]["record"]["dataRecordId"] == first
    assert client.get(f"/api/records/{undated}/related").json() == {
        "recordId": undated, "items": [], "materials": [],
    }
    assert client.get("/api/records/related", params={"recordId": "missing"}).status_code == 404
    url = f"/api/links/{link_id}/promote"
    assert client.post(url).json() == {"linkId": link_id, "status": "definite"}
    assert client.post(url).status_code == 409
    assert client.post("/api/links/missing/promote").status_code == 409
    promoted, = client.get("/api/records/related", params=query).json()["items"]
    assert "T" in promoted.pop("confirmedAt")
    assert promoted == before | {"status": "definite", "confirmedBy": "user_action"}
