import hashlib
import re
from datetime import date, timedelta
from pathlib import Path

from app.code_values import code_label_fields, decode_code
from app.coordinates import coordinate_candidates

# Translated layout, PDF pp. 16–18. Widths are bytes, not decoded character offsets.
FIELDS = (
    'DATE:6 DATAT:1 SERAL:3 CORP:1 PART:1 FNATL:1 CNTRY:2 OPNAM:25 OPCOD:2 UDATE:5 '
    'PRVC1:2 PRVC2:2 PRVC3:2 OPDAY:4 CTDAY:1 DTEI:6 HOURT:4 DTET:6 HOURI:4',
    'FSLIN:3 CONAT:1 CONAM:15 NGFS:3 ARSVC:1 ARCFT:6',
    'SSLIN:3 UTM:8 TYPAT:2 OBJEC:2 OBJDS:2',
    'LINFS:3 SVNAT:1 NOOF:2 SMTH:1 COMPY:3 BNID:10 BRDES:10 DVDES:10 MVRSP:1 RESAC:1',
    'TSLIN:3 LNATL:1 LSCAT:1 LSCLS:1 LSDSC:15 NODES:5 NODAM:5 NOCAP:5 LUNIT:3',
    'SFLIN:3 INATL:1 ISIZE:1 IACTS:5 IWCTD:3 IWOCT:4 IATT:4 ITERR:4 ISABT:4 IPROP:4 IHARR:4 IAA:4 ICTZ:1',
    'LINSS:3 RTWER:4 RTPER:4 RVNRR:6 RVNRL:6 RVNPR:6',
    'SLINS:3 LNAT:1 LTYPE:1 LCTZ1:4 LCTZ2:4 LCTZ3:4 LCTZ4:4 LNATI:1',
)
LAYOUT = tuple(tuple((name, int(width)) for name, width in
                     (field.split(':') for field in group.split())) for group in FIELDS)
RECORD_WIDTH = sum(width for group in LAYOUT for _, width in group)
RECORD_KINDS = {'S': 'SmallScaleOperation', 'E': 'EnemyInitiated',
                'L': 'LargeScaleOperation', 'W': 'WeeklySummary'}
EVENT_KINDS = {'S': 'Action', 'E': 'EnemyIncident', 'L': 'Operation'}


def parse_date(value: str | None) -> date | None:
    raw = (value or '').strip().upper()
    try:
        if re.fullmatch(r'[0-9]{5}J?', raw):
            year, day = 1900 + int(raw[:2]), int(raw[2:5])
            result = date(year, 1, 1) + timedelta(days=day - 1)
            if result.year != year:
                return None
        elif re.fullmatch(r'[0-9]{6}', raw):
            result = date(1900 + int(raw[:2]), int(raw[2:4]), int(raw[4:6]))
        elif re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', raw):
            result = date.fromisoformat(raw)
        else:
            return None
    except ValueError:
        return None
    return result if 1965 <= result.year <= 1973 else None


def normalized(value: str) -> str:
    return ' '.join(value.split())


def split_row(row: bytes) -> list[dict[str, str]]:
    text = row.decode('latin-1')  # Reversible extended-ASCII byte mapping.
    offset = 0
    result = []
    for group in LAYOUT:
        fields = {}
        for name, width in group:
            fields[name] = text[offset:offset + width]
            offset += width
        result.append(fields)
    return result


def material(fields: dict[str, str], labels: dict[str, str]) -> dict | None:
    code = fields['LSCAT'] + fields['LSCLS']
    if code in {'MU', 'MV'}:
        return None  # The archive identifies duplicate MU and only suggests MV.
    name = labels.get('lossCodeLabel')
    if name is None:
        return None
    if code.isascii() and code.isdigit() and 1 <= int(code) <= 42:
        kind = 'Weapon'
    elif code[0] in 'ABMS':
        kind = 'Ammunition'
    elif code[0] == 'C' or code in {'G0', 'H0', 'K2', 'K6', 'K7'}:
        kind = 'Provision'
    else:
        return None
    return dict(materialKey=f'CATRS:{code}', kind=kind, name=name)


def geographic_fields(fields: dict[str, str]) -> list[dict]:
    country = fields['CNTRY']
    result = []
    if name := decode_code('CNTRY', country):
        result.append(dict(key=f'CNTRY:{country}', kind='Country', code=country,
                           name=name, field='CNTRY', rank=0))
    if country in {'', 'VS'}:
        for rank in range(1, 4):
            field = f'PRVC{rank}'
            code = fields[field]
            name = decode_code(field, code)
            if name and code not in {'00', '50'}:
                result.append(dict(key=f'PROVS:{code}', kind='Province', code=code,
                                   name=name, field=field, rank=rank))
    return result


def unit_fields(fields: dict[str, str], occurrence_id: str) -> list[dict]:
    service = fields['SVNAT'].upper()
    known_service = decode_code('SVNAT', service) is not None and service not in {'G', 'B', 'O', 'E'}
    result = []
    for field, kind in [('DVDES', 'Division'), ('BRDES', None), ('BNID', 'Battalion'), ('COMPY', 'Company')]:
        name = fields[field].upper()
        if not any(ch.isalnum() for ch in name) or name in {'UNK', 'UNKNOWN', '0', '00', '000'}:
            continue
        if field == 'BRDES':
            if re.search(r'\b(?:BDE|BRIGADE)\b', name):
                kind = 'Brigade'
            elif re.search(r'\b(?:REGT|REGIMENT)\b', name):
                kind = 'Regiment'
        # BNID includes battalion/regiment/type; company IDs need a battalion context.
        battalion = next((unit for unit in result if unit['kind'] == 'Battalion'), None)
        if field == 'BNID':
            raw = fields['_raw_BNID']
            identified = all(part.strip() for part in (raw[:3], raw[3:6], raw[6:]))
        else:
            identified = any(ch.isdigit() for ch in name) or field == 'COMPY'
        resolved = bool(known_service and kind and identified and (field != 'COMPY' or
                        (battalion and battalion['resolved'])))
        identity = '|'.join([service, kind or 'Unit', name] +
                            ([battalion['key']] if field == 'COMPY' and battalion else []))
        key = hashlib.sha256(identity.encode()).hexdigest() if resolved else f'{occurrence_id}:{field}'
        result.append(dict(key=key, kind=kind, name=name, service=service, field=field, resolved=resolved))
    return result


def build_record(key: str, rows: list[tuple[int, bytes]], source: Path) -> dict:
    source_file = source.name
    first_row = rows[0][0]
    fixed = split_row(rows[0][1])[0]
    data_type = fixed['DATAT']
    small_summary = data_type == 'S' and fixed['SERAL'].startswith('C')
    event = None if small_summary else EVENT_KINDS.get(data_type)
    label = RECORD_KINDS.get(data_type, 'Unclassified')
    norm_fixed = {name: normalized(value) for name, value in fixed.items()}
    labels = code_label_fields(norm_fixed, data_type)
    search = set(norm_fixed.values()) | set(labels.values())
    record = dict(fixed, **labels, recordType=label, isSummary=data_type == 'W' or small_summary,
                  sourceFile=source_file, sourceRow=first_row, sourceFiles=[source_file])
    for raw_name, property_name in [('DATE', 'reportDate'), ('UDATE', 'updateDate'),
                                    ('DTEI', 'initiationDate'), ('DTET', 'terminationDate')]:
        if parsed := parse_date(record[raw_name]):
            record[property_name] = parsed
            search.add(parsed.isoformat())

    occurrences, conflicts, verified_grids = [], [], {}
    for source_row, row in rows:
        row_fixed, *groups = split_row(row)
        if row_fixed != fixed:
            conflicts.append(dict(sourceRow=source_row, raw=row[:78].decode('latin-1')))
            search.update(normalized(value) for value in row_fixed.values())
        for set_number, fields in enumerate(groups, 1):
            if not any(value.strip() for value in fields.values()):
                continue
            vals = {name: normalized(value) for name, value in fields.items()}
            labels = code_label_fields(vals, data_type)
            props = dict(fields, **labels, setNumber=set_number, sourceFile=source_file, sourceRow=source_row)
            search.update(vals.values())
            search.update(labels.values())
            occurrence_id = f'{source_file}:{source_row}:{set_number}'
            occurrence = dict(id=occurrence_id, props=props)
            if set_number == 2:
                candidates = coordinate_candidates(vals['UTM'])
                if len(candidates) == 1:
                    point = candidates[0]
                    props.update(coordinateStatus='verified', mgrsGzd=point.gzd, sourceMgrs=point.mgrs,
                                 latitude=point.latitude, longitude=point.longitude)
                    verified_grids[point.mgrs] = vals['UTM']
                    search.update((point.gzd, point.mgrs))
                else:
                    props['coordinateStatus'] = 'missing' if not vals['UTM'] else (
                        'ambiguous' if candidates else 'invalid')
            elif set_number == 3:
                occurrence['units'] = unit_fields(vals | {'_raw_BNID': fields['BNID']}, occurrence_id)
            elif set_number == 4:
                occurrence['material'] = material(vals, labels)
                loss_code = vals['LSCAT'] + vals['LSCLS']
                if len(loss_code) == 2 and loss_code[0] in 'MS' and (
                    occurrence['material'] or loss_code in {'MU', 'MV'}
                ):
                    props['observationKind'] = 'roundsExpended'
                else:
                    props['observationKind'] = 'loss'
            occurrences.append(occurrence)
    return dict(id=key, props=record, label=label, event=event, occurrences=occurrences, conflicts=conflicts,
                geography=geographic_fields(norm_fixed), verifiedGrids=verified_grids,
                search='\n'.join(sorted(search - {''})))
