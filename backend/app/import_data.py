import argparse
import json
import os
from collections import defaultdict
from itertools import batched
from pathlib import Path

from neo4j import Driver, GraphDatabase

from app.graph_schema import apply_schema, related_link_id, MERGE_INFERRED_LINKS
from app.sitra_source import RECORD_WIDTH, build_record

BATCH_SIZE = 250

LOAD = """
UNWIND $records AS row
MERGE (record:DataRecord {dataRecordId: row.id})
ON CREATE SET record += row.props, record.sourceFixed = row.rawFixed
SET record:$(row.label)
SET record.searchText = CASE WHEN row.file IN coalesce(record.indexedFiles, []) THEN record.searchText
                            ELSE coalesce(record.searchText + '\\n', '') + row.search END,
    record.indexedFiles = CASE WHEN row.file IN coalesce(record.indexedFiles, []) THEN record.indexedFiles
                              ELSE coalesce(record.indexedFiles, []) + row.file END,
    record.sourceFiles = CASE WHEN row.file IN record.sourceFiles THEN record.sourceFiles
                             ELSE record.sourceFiles + row.file END,
    record.sourceOccurrences = reduce(items = coalesce(record.sourceOccurrences, []), ref IN row.refs |
                                      CASE WHEN ref IN items THEN items ELSE items + ref END),
    record.fixedConflicts = reduce(items = coalesce(record.fixedConflicts, []), conflict IN row.conflicts +
        CASE WHEN record.sourceFixed = row.rawFixed THEN [] ELSE [row.fixedObservation] END |
        CASE WHEN conflict IN items THEN items ELSE items + conflict END)
FOREACH (_ IN CASE WHEN row.event IS NULL THEN [] ELSE [1] END |
    MERGE (event:Event {eventId: row.id})
    ON CREATE SET event += row.eventProps
    SET event:$(row.event)
    MERGE (record)-[:REPORTS]->(event))
FOREACH (geo IN row.geography |
    MERGE (place:Location {locationKey: geo.key})
    SET place:$(geo.kind)
    SET place += {code: geo.code, name: geo.name, specific: geo.kind = 'Province'}
    MERGE (record)-[:REPORTS_GEOGRAPHY {sourceField: geo.field, rank: geo.rank}]->(place)
    FOREACH (_ IN CASE WHEN geo.kind = 'Province' THEN [1] ELSE [] END |
        MERGE (country:Location:Country {locationKey: 'CNTRY:VS'})
        SET country += {code: 'VS', name: 'South Vietnam', specific: false}
        MERGE (place)-[:IN_COUNTRY]->(country)))
FOREACH (point IN row.points |
    MERGE (place:Location:ObjectiveGrid {locationKey: point.key})
    SET place += {sourceMgrs: point.code, specific: true}
    MERGE (record)-[:REPORTS_GEOGRAPHY {sourceField: 'UTM'}]->(place))
WITH row, record
CALL (row, record) {
    UNWIND row.occurrences AS item
    MERGE (set:PeriodicSet {periodicSetId: item.id})
    SET set += item.props
    MERGE (record)-[:HAS_PERIODIC_SET]->(set)
    FOREACH (_ IN CASE WHEN item.material IS NULL THEN [] ELSE [1] END |
        MERGE (material:Material {materialKey: item.material.materialKey})
        SET material:$(item.material.kind)
        SET material += item.material
        MERGE (set)-[:ABOUT]->(material))
    WITH item, record, set
    OPTIONAL MATCH (record)-[:REPORTS]->(event:Event)
    FOREACH (_ IN CASE WHEN event IS NOT NULL AND item.props.setNumber = 1 AND event:Operation
                      THEN [1] ELSE [] END | MERGE (event)-[:HAS_SUPPORT_OBSERVATION]->(set))
    FOREACH (_ IN CASE WHEN event IS NOT NULL AND item.props.setNumber = 4 THEN [1] ELSE [] END |
        MERGE (event)-[:HAS_MATERIAL_OBSERVATION]->(set))
    FOREACH (_ IN CASE WHEN event IS NOT NULL AND item.props.setNumber = 2 THEN [1] ELSE [] END |
        MERGE (event)-[:DESCRIBED_BY]->(set)
        FOREACH (_ IN CASE WHEN trim(item.props.UTM) = '' THEN [] ELSE [1] END |
            MERGE (place:Location:ObjectiveGrid {locationKey: coalesce('MGRS:' + item.props.sourceMgrs, item.id)})
            SET place.specific = item.props.coordinateStatus = 'verified'
            MERGE (event)-[:HAS_OBJECTIVE_LOCATION {periodicSetId: item.id}]->(place)))
    FOREACH (unit IN coalesce(item.units, []) |
        MERGE (member:Unit {unitKey: unit.key})
        SET member += {designation: unit.name, service: unit.service, resolved: unit.resolved, kind: unit.kind}
        FOREACH (kind IN CASE WHEN unit.kind IS NULL THEN [] ELSE [unit.kind] END | SET member:$(kind))
        MERGE (set)-[:REFERENCES_UNIT {sourceField: unit.field}]->(member)
        MERGE (record)-[:REFERENCES_UNIT]->(member)
        FOREACH (_ IN CASE WHEN event IS NOT NULL AND unit = last(item.units) THEN [1] ELSE [] END |
            MERGE (member)-[participation:PARTICIPATED_IN {periodicSetId: item.id}]->(event)
            SET participation.MVRSP = item.props.MVRSP, participation.RESAC = item.props.RESAC))
    FOREACH (i IN CASE WHEN size(item.units) > 1 THEN range(1, size(item.units) - 1) ELSE [] END |
        FOREACH (child IN [item.units[i]] |
            FOREACH (parent IN [item.units[i-1]] |
                FOREACH (_ IN CASE WHEN [parent.field, child.field] IN
                    [['DVDES', 'BRDES'], ['BRDES', 'BNID'], ['BNID', 'COMPY']] THEN [1] ELSE [] END |
                    MERGE (lower:Unit {unitKey: child.key})
                    MERGE (upper:Unit {unitKey: parent.key})
                    MERGE (lower)-[hierarchy:REPORTED_UNDER {periodicSetId: item.id}]->(upper)
                    SET hierarchy.reportDate = record.reportDate))))
}
"""

# Date buckets bound the adjacency expansion: each entity's neighbors are visited once
# per bucket, not once per record. The unique pair key and MERGE deduplicate evidence.
INFERENCE = """
MATCH (first:DataRecord)
WHERE first.reportDate = $day
CALL (first) {
    MATCH (first)-[:REFERENCES_UNIT]->(entity:Unit {resolved: true})
    RETURN entity, 'shared_unit:' + entity.unitKey AS evidence
    UNION
    MATCH (first)-[:REPORTS_GEOGRAPHY]->(entity:Location {specific: true})
    WHERE NOT entity:Country
    RETURN DISTINCT entity, 'shared_place:' + entity.locationKey AS evidence
}
WITH entity, evidence, collect(first) AS firstRecords
MATCH (entity)<-[:REFERENCES_UNIT|REPORTS_GEOGRAPHY]-(second:DataRecord)
WHERE second.reportDate >= $day AND second.reportDate <= $day + duration({days: 7})
WITH DISTINCT evidence, firstRecords, second
UNWIND firstRecords AS first
WITH first, second, evidence WHERE first <> second
  AND (second.reportDate > $day OR first.dataRecordId < second.dataRecordId)
RETURN first.dataRecordId AS firstId, second.dataRecordId AS secondId,
       collect(DISTINCT evidence) AS evidence,
       duration.inDays($day, second.reportDate).days AS daysApart
"""


def read_groups(source: Path, counts: dict) -> dict:
    groups = defaultdict(list)
    with source.open('rb') as stream:
        for line_number, line in enumerate(stream, 1):
            counts['physicalRows'] += 1
            row = line.removesuffix(b'\n').removesuffix(b'\r')
            if len(row) != RECORD_WIDTH or not row[:12].strip():
                counts['skippedRows'] += 1
                continue
            groups[row[:12].decode('latin-1')].append((line_number, row))
    return groups


def prepare_record(key: str, rows: list, source: Path) -> dict:
    record = build_record(key, rows, source)
    record['file'] = source.name
    record['refs'] = [json.dumps([source.name, number], ensure_ascii=False) for number, _ in rows]
    record['rawFixed'] = rows[0][1][:78].decode('latin-1')
    record['fixedObservation'] = json.dumps(dict(sourceFile=source.name, sourceRow=rows[0][0],
                                                raw=record['rawFixed']), ensure_ascii=False)
    record['conflicts'] = [json.dumps(dict(sourceFile=source.name, **item), ensure_ascii=False)
                           for item in record['conflicts']]
    record['points'] = [dict(key=f'MGRS:{code}', code=code) for code in record.pop('verifiedGrids')]
    props = record['props']
    record['eventProps'] = {name: props[name] for name in ('initiationDate', 'terminationDate', 'opcodLabel')
                            if name in props} if record['event'] == 'Operation' else {}
    if record['event'] == 'Operation' and props['OPNAM'].strip():
        record['eventProps']['name'] = props['OPNAM'].strip()
    return record


def infer_possible_links(driver: Driver, database: str) -> int:
    with driver.session(database=database) as read, driver.session(database=database) as write:
        days = read.run('MATCH (r:DataRecord) WHERE r.reportDate IS NOT NULL '
                        'RETURN DISTINCT r.reportDate AS day ORDER BY day').value()
        total = 0
        for day in days:
            for batch in batched(read.run(INFERENCE, day=day), 1000):
                links = []
                for row in batch:
                    first, second = sorted((row['firstId'], row['secondId']))
                    links.append(dict(first=first, second=second, linkId=related_link_id(first, second),
                                      evidence=sorted(row['evidence']), daysApart=row['daysApart']))
                write.run(MERGE_INFERRED_LINKS, links=links).consume()
                total += len(links)
        return total


def load_sources(driver: Driver, sources: list[Path], database: str = 'neo4j', *, infer: bool = True) -> dict:
    apply_schema(driver, database)
    counts = dict(physicalRows=0, skippedRows=0, records=0, periodicOccurrences=0)
    seen = set()
    with driver.session(database=database) as session:
        for source in sources:
            groups = read_groups(source, counts)
            seen.update(groups)
            for batch in batched(groups.items(), BATCH_SIZE):
                rows = [prepare_record(key, occurrences, source) for key, occurrences in batch]
                session.run(LOAD, records=rows).consume()
                counts['periodicOccurrences'] += sum(len(row['occurrences']) for row in rows)
    counts['records'] = len(seen)
    if infer:
        counts['inferredLinks'] = infer_possible_links(driver, database)
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description='Import the translated 298-byte SITRA files into Neo4j.')
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument('--source', type=Path, action='append', help='Local translated file; repeat for each file')
    command.add_argument('--infer-only', action='store_true', help='Materialize links for previously imported records')
    parser.add_argument('--defer-links', action='store_true', help='Load source records without materializing inferred links')
    args = parser.parse_args()
    if args.infer_only and args.defer_links:
        parser.error('--infer-only cannot be used with --defer-links')
    sources = args.source or []
    for source in sources:
        if not source.is_file():
            parser.error(f'source file not found: {source}')
    if len({source.name for source in sources}) != len(sources):
        parser.error('source file names must be unique')
    uri = os.getenv('NEO4J_URI', 'bolt://localhost:7687')
    database = os.getenv('NEO4J_DATABASE', 'neo4j')
    with GraphDatabase.driver(uri) as driver:
        driver.verify_connectivity()
        result = (dict(inferredLinks=infer_possible_links(driver, database)) if args.infer_only else
                  load_sources(driver, sources, database, infer=not args.defer_links))
        print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
