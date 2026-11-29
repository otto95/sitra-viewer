import os
from datetime import date

import pytest
from neo4j import GraphDatabase

from app.coordinates import ConvertedCoordinate, convert_to_latlong
from app.import_data import load_sources, prepare_record, read_groups
from app.sitra_source import LAYOUT, parse_date, split_row


def source_row(**fields):
    return ''.join(fields.get(name, '').ljust(width) for group in LAYOUT
                   for name, width in group).encode('ascii')


@pytest.mark.parametrize(('raw', 'expected'), [
    ('65001', '1965-01-01'), ('69365J', '1969-12-31'), ('68366', '1968-12-31'),
    ('73001J', '1973-01-01'), ('730312', '1973-03-12'), ('1966-02-28', '1966-02-28'),
    ('69366', None), ('64001', None), ('74001J', None), ('68000', None),
    ('690229', None), ('1968-02-30', None), ('', None), (None, None), ('?A?^00', None),
])
def test_source_dates(raw, expected):
    parsed = parse_date(raw)
    assert (parsed.isoformat() if parsed else None) == expected


@pytest.mark.parametrize(('raw', 'gzd', 'lat', 'lon'), [
    ('XD064798', '48Q', 17, 106), ('BU870806', '49Q', 17, 109),
    ('XU088267', '48P', 12, 106), ('BP822273', '49P', 12, 109),
])
def test_known_grid_references(raw, gzd, lat, lon):
    point = convert_to_latlong(raw)
    assert (point.gzd, point.mgrs) == (gzd, gzd + raw)
    assert (point.latitude, point.longitude) == pytest.approx((lat, lon), abs=.002)


def test_missing_invalid_and_ambiguous_grids(monkeypatch, tmp_path):
    assert convert_to_latlong(None) is None
    assert convert_to_latlong('ZZ123456') is None
    monkeypatch.setattr('app.sitra_source.coordinate_candidates', lambda _raw: (
        ConvertedCoordinate('48Q', '48QXD064798', 17, 106),
        ConvertedCoordinate('49Q', '49QBU870806', 17, 109),
    ))
    row = source_row(DATE='680103', DATAT='L', SERAL='102', SSLIN='001', UTM='XD064798')
    point = prepare_record(row[:12].decode(), [(1, row)], tmp_path / 'test.dat')['occurrences'][0]['props']
    assert point['UTM'] == 'XD064798' and point['coordinateStatus'] == 'ambiguous'
    assert 'latitude' not in point


def test_all_populated_raw_fields_are_searchable(tmp_path):
    values = {name: str(i).rjust(width, '0')[-width:] for i, (name, width) in enumerate(
        (field for group in LAYOUT for field in group), 1)}
    raw = source_row(**values)
    imported = prepare_record(raw[:12].decode(), [(1, raw)], tmp_path / 'all-fields.dat')
    assert len(imported['occurrences']) == 7
    assert {value for group in split_row(raw) for value in group.values()} <= set(imported['search'].splitlines())


def test_import_canonical_records_and_links(tmp_path):
    uri = os.getenv('NEO4J_TEST_URI')
    if not uri:
        pytest.skip('set NEO4J_TEST_URI to a disposable Neo4j database')
    a = dict(DATE='680206', DATAT='L', SERAL='*41', CNTRY='VS', PRVC1='03', OPNAM='Phase3 fixture')
    b = dict(a, DATE='680213', SERAL='*42', DATAT='W')
    c = dict(a, DATE='680214', SERAL='*43')
    rows = [
        source_row(**a, SSLIN='001', UTM='XD064798', TSLIN='2B1', LSCAT='0', LSCLS='1'),
        source_row(**b, TSLIN='001', LSCAT='0', LSCLS='1'),
        source_row(**dict(a, UDATE='68041'), SSLIN='002', UTM='BU870806', TSLIN='2B1', LSCAT='A', LSCLS='C'),
        source_row(**c), b'short',
    ]
    source = tmp_path / 'phase3-import-fixture.dat'
    source.write_bytes(b'\r\n'.join(rows) + b'\r\n')
    ids = [row[:12].decode() for row in (rows[0], rows[1], rows[3])]
    counts = dict(physicalRows=0, skippedRows=0)
    assert [i for i, _ in read_groups(source, counts)[ids[0]]] == [1, 3]
    with GraphDatabase.driver(uri) as driver:
        load = load_sources(driver, [source])
        try:
            assert (load['physicalRows'], load['skippedRows'], load['records']) == (5, 1, 3)
            load_sources(driver, [source], infer=False)
            with driver.session() as session:
                result = session.run('''MATCH (r:DataRecord {dataRecordId: $id})
                    OPTIONAL MATCH (r)-[:HAS_PERIODIC_SET]->(p:PeriodicSet)
                    RETURN r.reportDate AS day, size(r.fixedConflicts) AS conflicts,
                           count(p) AS sets''', id=ids[0]).single(strict=True)
                assert result['day'].to_native() == date(1968, 2, 6)
                assert (result['conflicts'], result['sets']) == (1, 4)
                peers = session.run('''MATCH (:DataRecord {dataRecordId: $id})-[l:RELATED_TO]-(r:DataRecord)
                    WHERE r.dataRecordId IN $ids RETURN r.dataRecordId AS id, l.daysApart AS days''',
                    id=ids[0], ids=ids).data()
                assert peers == [{'id': ids[1], 'days': 7}]
        finally:
            with driver.session() as session:
                session.run('''MATCH (n) WHERE n.sourceFile = $file OR n.eventId IN $ids
                               DETACH DELETE n''', file=source.name, ids=ids).consume()
