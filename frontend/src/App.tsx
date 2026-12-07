import { useEffect, useState } from 'react'
import { CircleMarker, MapContainer, TileLayer, Tooltip, useMap } from 'react-leaflet'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import './App.css'

type RecordNode = Record<string, unknown> & {
  dataRecordId: string
  reportDate?: string
  reportTypeLabel?: string
  reportType?: string
  DATAT?: string
  dataTypeLabel?: string
  sourceFiles?: string[]
}

type MapPoint = {
  pointId: string
  sourceUtm?: string
  mgrsGzd?: string
  sourceMgrs?: string
  latitude: number
  longitude: number
}

type SearchItem = { record: RecordNode; score: number; mapPoints: MapPoint[] }
type SearchResponse = { items: SearchItem[]; total: number; offset: number; limit: number }
type PeriodicSet = Record<string, unknown> & { periodicSetId: string; setNumber: number; materials?: Array<Record<string, unknown>> }
type EntityEdge = { relationship: string; evidence: Record<string, unknown>; labels: string[]; properties: Record<string, unknown> }
type Detail = { record: RecordNode; periodicSets: PeriodicSet[]; entities: EntityEdge[]; mapPoints: MapPoint[] }
type RelatedItem = { record: RecordNode; linkId: string; status: 'possible' | 'definite'; origin: string; evidence: string[]; daysApart?: number; confirmedAt?: string; confirmedBy?: string }
type MaterialLink = { materialKey: string; kind: string; name?: string; otherRecordIds: string[] }
type RelatedResponse = { recordId: string; items: RelatedItem[]; materials: MaterialLink[] }
type OptionItem = { label: string; value: string; kind?: string; service?: string }

const PAGE_SIZE = 50

type NodeType = 'DataRecord' | 'Event' | 'Unit' | 'Location' | 'Material'
const NODE_TYPES: { value: NodeType; label: string }[] = [
  { value: 'DataRecord', label: 'Data Record' },
  { value: 'Event', label: 'Event / Operation' },
  { value: 'Unit', label: 'Unit' },
  { value: 'Location', label: 'Location' },
  { value: 'Material', label: 'Material' },
]

type FieldDef = { value: string; label: string; mode: 'text' | 'date' | 'select' | 'autocomplete' }
const FIELDS: Record<NodeType, FieldDef[]> = {
  DataRecord: [
    { value: 'anyText', label: 'Any indexed text', mode: 'text' },
    { value: 'reportDateFrom', label: 'Report date from', mode: 'date' },
    { value: 'reportDateTo', label: 'Report date to', mode: 'date' },
    { value: 'dataType', label: 'Data type (DATAT)', mode: 'select' },
    { value: 'reportTypeLabel', label: 'Report type', mode: 'autocomplete' },
    { value: 'force', label: 'Force (FNATL)', mode: 'autocomplete' },
    { value: 'sourceFile', label: 'Source file', mode: 'select' },
  ],
  Event: [
    { value: 'name', label: 'Operation / event name', mode: 'autocomplete' },
    { value: 'eventType', label: 'Event type', mode: 'select' },
    { value: 'opcodLabel', label: 'Operation code label', mode: 'autocomplete' },
  ],
  Unit: [
    { value: 'designation', label: 'Unit designation', mode: 'autocomplete' },
    { value: 'kind', label: 'Echelon', mode: 'select' },
    { value: 'service', label: 'Service / nationality', mode: 'select' },
  ],
  Location: [
    { value: 'name', label: 'Location name', mode: 'autocomplete' },
    { value: 'kind', label: 'Location kind', mode: 'select' },
  ],
  Material: [
    { value: 'name', label: 'Material name', mode: 'autocomplete' },
    { value: 'kind', label: 'Material kind', mode: 'select' },
  ],
}

type Filter = { id: string; nodeType: NodeType; field: string; fieldLabel: string; value: string; label: string }

function asText(value: unknown): string {
  if (value == null) return ''
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return String(value)
  return JSON.stringify(value)
}
function titleFor(record: RecordNode): string {
  return asText(record.reportTypeLabel || record.reportType || record.dataTypeLabel || record.DATAT || 'Situation report')
}
function dateLabel(value?: string): string {
  if (!value) return 'No report date'
  const d = new Date(`${value}T00:00:00Z`)
  if (Number.isNaN(d.getTime())) return value
  return new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeZone: 'UTC' }).format(d)
}
function shortId(id: string): string { return id.trim() || id }
function nodeLabel(node: RecordNode): string { return shortId(node.dataRecordId) }
function mapCenter(points: MapPoint[]): [number, number] {
  if (!points.length) return [16.5, 107.5]
  const lat = points.reduce((s, p) => s + p.latitude, 0) / points.length
  const lng = points.reduce((s, p) => s + p.longitude, 0) / points.length
  return [lat, lng]
}
function filterId() { return Math.random().toString(36).slice(2, 10) }

function FitBounds({ points }: { points: MapPoint[] }) {
  const map = useMap()
  useEffect(() => {
    if (!points.length) { map.setView([16.5, 107.5], 6); return }
    const bounds = L.latLngBounds(points.map((p) => [p.latitude, p.longitude] as [number, number]))
    map.fitBounds(bounds.pad(0.25), { maxZoom: 8, animate: false })
  }, [map, points])
  return null
}

function Timeline({ items, selectedId, onSelect }: { items: SearchItem[]; selectedId: string | null; onSelect: (id: string) => void }) {
  const dated = items.filter((i) => i.record.reportDate)
  if (!dated.length) return <div className="empty-inline">No dated records on this page.</div>
  const times = dated.map((i) => new Date(`${i.record.reportDate}T00:00:00Z`).getTime())
  const min = Math.min(...times)
  const max = Math.max(...times)
  const span = Math.max(max - min, 1)
  return (
    <div className="timeline">
      <div className="timeline-track" aria-label="Timeline of report dates">
        {dated.map((item) => {
          const t = new Date(`${item.record.reportDate}T00:00:00Z`).getTime()
          const left = ((t - min) / span) * 100
          const selected = item.record.dataRecordId === selectedId
          return (
            <button key={item.record.dataRecordId} className={`timeline-dot ${selected ? 'selected' : ''}`} style={{ left: `${left}%` }}
              title={`${dateLabel(item.record.reportDate)} — ${titleFor(item.record)}`}
              aria-label={`Open record ${item.record.dataRecordId} from ${dateLabel(item.record.reportDate)}`}
              aria-pressed={selected} onClick={() => onSelect(item.record.dataRecordId)} />
          )
        })}
      </div>
      <div className="timeline-labels">
        <span>{dateLabel(dated.find((i) => new Date(`${i.record.reportDate}T00:00:00Z`).getTime() === min)?.record.reportDate)}</span>
        <span>{dateLabel(dated.find((i) => new Date(`${i.record.reportDate}T00:00:00Z`).getTime() === max)?.record.reportDate)}</span>
      </div>
    </div>
  )
}
type GraphNode = { id: string; label: string; kind: 'current' | 'record' | 'material'; status?: 'possible' | 'definite'; meta?: string }
type GraphEdge = { from: string; to: string; label: string; status?: 'possible' | 'definite'; linkId?: string }

function NetworkGraph({
  current,
  related,
  materials,
  onOpenRecord,
  onPromote,
  promoting,
}: {
  current: RecordNode
  related: RelatedItem[]
  materials: MaterialLink[]
  onOpenRecord: (id: string) => void
  onPromote: (linkId: string) => void
  promoting: string | null
}) {
  const [selectedMaterial, setSelectedMaterial] = useState<string | null>(null)
  const nodes: GraphNode[] = [{ id: current.dataRecordId, label: nodeLabel(current), kind: 'current', meta: titleFor(current) }]
  const edges: GraphEdge[] = []
  const seen = new Set([current.dataRecordId])
  related.forEach((item) => {
    if (!seen.has(item.record.dataRecordId)) {
      seen.add(item.record.dataRecordId)
      nodes.push({ id: item.record.dataRecordId, label: nodeLabel(item.record), kind: 'record', status: item.status, meta: dateLabel(item.record.reportDate) })
    }
    edges.push({ from: current.dataRecordId, to: item.record.dataRecordId, label: item.status === 'definite' ? 'user-confirmed' : 'possible link', status: item.status, linkId: item.linkId })
  })
  materials.forEach((mat) => {
    const id = `material:${mat.materialKey}`
    if (!seen.has(id)) {
      seen.add(id)
      nodes.push({ id, label: mat.name || mat.materialKey, kind: 'material', meta: mat.kind })
    }
    edges.push({ from: current.dataRecordId, to: id, label: mat.kind })
  })

  const width = 760
  const height = 420
  const cx = width / 2
  const cy = height / 2
  const recordNodes = nodes.filter((n) => n.kind === 'record')
  const materialNodes = nodes.filter((n) => n.kind === 'material')
  const positions = new Map<string, { x: number; y: number }>()
  positions.set(current.dataRecordId, { x: cx, y: cy })
  recordNodes.forEach((n, i) => {
    const a = (Math.PI * 2 * i) / Math.max(recordNodes.length, 1) - Math.PI / 2
    const r = 145
    positions.set(n.id, { x: cx + Math.cos(a) * r, y: cy + Math.sin(a) * r })
  })
  materialNodes.forEach((n, i) => {
    const a = (Math.PI * 2 * i) / Math.max(materialNodes.length, 1) + Math.PI / 2
    const r = 105
    positions.set(n.id, { x: cx + Math.cos(a) * r, y: cy + Math.sin(a) * (r * 0.72) })
  })

  const activeMaterial = materials.find((m) => `material:${m.materialKey}` === selectedMaterial) || null

  return (
    <div className="graph-wrap">
      <svg className="graph" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Network graph of related records and materials">
        <defs>
          <marker id="arrow" viewBox="0 0 10 10" refX="18" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 0 L 10 5 L 0 10 z" fill="#77766D" />
          </marker>
        </defs>
        {edges.map((edge, i) => {
          const a = positions.get(edge.from)
          const b = positions.get(edge.to)
          if (!a || !b) return null
          const color = edge.status === 'definite' ? '#556B2F' : edge.status === 'possible' ? '#B58B5A' : '#A8A39A'
          const dash = edge.status === 'possible' ? '5 4' : undefined
          return (
            <g key={`${edge.from}-${edge.to}-${i}`}>
              <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={color} strokeWidth={edge.status ? 1.8 : 1.2} strokeDasharray={dash} />
              <text x={(a.x + b.x) / 2} y={(a.y + b.y) / 2 - 6} textAnchor="middle" className="graph-edge-label" fill={color}>{edge.label}</text>
            </g>
          )
        })}
        {nodes.map((node) => {
          const p = positions.get(node.id)
          if (!p) return null
          const isCurrent = node.kind === 'current'
          const isMaterial = node.kind === 'material'
          const fill = isCurrent ? '#3F5940' : isMaterial ? '#F3F0E6' : '#FBF8F1'
          const stroke = isCurrent ? '#3F5940' : isMaterial ? '#556B2F' : node.status === 'definite' ? '#556B2F' : '#B58B5A'
          const text = isCurrent ? '#F3F0E6' : '#242820'
          const r = isCurrent ? 34 : isMaterial ? 28 : 30
          return (
            <g key={node.id} className="graph-node" onClick={() => {
              if (node.kind === 'record' || node.kind === 'current') onOpenRecord(node.id)
              if (node.kind === 'material') setSelectedMaterial(node.id === selectedMaterial ? null : node.id)
            }} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (node.kind === 'record' || node.kind === 'current') onOpenRecord(node.id); if (node.kind === 'material') setSelectedMaterial(node.id === selectedMaterial ? null : node.id) } }} tabIndex={0} role="button" aria-label={`${node.kind} ${node.label}`}>
              <circle cx={p.x} cy={p.y} r={r} fill={fill} stroke={stroke} strokeWidth={isCurrent ? 2 : 1.5} />
              <text x={p.x} y={p.y - 2} textAnchor="middle" fill={text} className="graph-node-label">{node.label.length > 12 ? `${node.label.slice(0, 11)}…` : node.label}</text>
              <text x={p.x} y={p.y + 12} textAnchor="middle" fill={isCurrent ? '#E7E3D8' : '#77766D'} className="graph-node-kind">{node.kind}</text>
            </g>
          )
        })}
      </svg>
      <div className="graph-legend">
        <span className="legend-item"><i className="swatch olive" />user-confirmed / material</span>
        <span className="legend-item"><i className="swatch tan" />possible link (metadata-inferred)</span>
        <span className="legend-note">Click a record node to open it. Click a material node to see other records referencing it.</span>
      </div>
      {activeMaterial && (
        <div className="material-panel">
          <div className="material-panel-head">
            <div>
              <p className="eyebrow">{activeMaterial.kind}</p>
              <h4>{activeMaterial.name || activeMaterial.materialKey}</h4>
            </div>
            <span className="muted small">{activeMaterial.otherRecordIds.length} other record(s)</span>
          </div>
          {activeMaterial.otherRecordIds.length ? (
            <div className="material-links">
              {activeMaterial.otherRecordIds.map((id) => (
                <button key={id} className="chip-button" onClick={() => onOpenRecord(id)}>{id}</button>
              ))}
            </div>
          ) : <p className="muted small">No other records reference this material.</p>}
        </div>
      )}
      <div className="related-list">
        <div className="section-head compact">
          <h4>Related records</h4>
          <span className="muted small">{related.length} link(s)</span>
        </div>
        {related.length === 0 && <p className="muted small">No inferred or confirmed record links.</p>}
        {related.map((item) => (
          <div key={item.linkId} className="related-item">
            <button className="related-open" onClick={() => onOpenRecord(item.record.dataRecordId)}>
              <span className="related-title">{nodeLabel(item.record)}</span>
              <span className="muted small">{titleFor(item.record)} · {dateLabel(item.record.reportDate)}</span>
            </button>
            <div className="related-meta">
              <span className={`status-pill ${item.status}`}>{item.status === 'definite' ? 'user-confirmed' : 'possible (inferred)'}</span>
              {item.daysApart != null && <span className="muted small">{item.daysApart} day(s) apart</span>}
              <span className="muted small">{item.evidence.join(', ') || item.origin}</span>
              {item.status === 'possible' && (
                <button className="action-button small" disabled={promoting === item.linkId} onClick={() => onPromote(item.linkId)}>
                  {promoting === item.linkId ? 'Promoting…' : 'Confirm link'}
                </button>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

function optionLabel(item: OptionItem): string {
  const extra = [item.kind, item.service].filter(Boolean).join(' · ')
  return extra ? `${item.label} (${extra})` : item.label
}

export default function App() {
  const [nodeType, setNodeType] = useState<NodeType>('DataRecord')
  const [field, setField] = useState<string>('anyText')
  const [textValue, setTextValue] = useState('')
  const [dateValue, setDateValue] = useState('')
  const [optionQuery, setOptionQuery] = useState('')
  const [options, setOptions] = useState<OptionItem[]>([])
  const [optionsLoading, setOptionsLoading] = useState(false)
  const [selectedOption, setSelectedOption] = useState<OptionItem | null>(null)
  const [filters, setFilters] = useState<Filter[]>([])
  const [offset, setOffset] = useState(0)

  const [search, setSearch] = useState<SearchResponse | null>(null)
  const [searchLoading, setSearchLoading] = useState(false)
  const [searchError, setSearchError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [detail, setDetail] = useState<Detail | null>(null)
  const [related, setRelated] = useState<RelatedResponse | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState<string | null>(null)
  const [promoting, setPromoting] = useState<string | null>(null)

  const fields = FIELDS[nodeType]
  const activeField = fields.find((f) => f.value === field) || fields[0]

  useEffect(() => {
    setField(FIELDS[nodeType][0].value)
    setTextValue('')
    setDateValue('')
    setOptionQuery('')
    setSelectedOption(null)
    setOptions([])
  }, [nodeType])

  useEffect(() => {
    setTextValue('')
    setDateValue('')
    setOptionQuery('')
    setSelectedOption(null)
    setOptions([])
  }, [field])

  useEffect(() => {
    if (activeField.mode !== 'select' && activeField.mode !== 'autocomplete') return
    if (nodeType === 'DataRecord' && (field === 'anyText' || field === 'reportDateFrom' || field === 'reportDateTo')) return
    const controller = new AbortController()
    setOptionsLoading(true)
    const params = new URLSearchParams({ nodeType, field, q: optionQuery, limit: '25' })
    fetch(`/api/search/options?${params.toString()}`, { signal: controller.signal })
      .then(async (r) => { if (!r.ok) throw new Error('options'); return r.json() as Promise<{ items: OptionItem[] }> })
      .then((data) => { setOptions(data.items || []); setOptionsLoading(false) })
      .catch((err: unknown) => { if ((err as { name?: string }).name === 'AbortError') return; setOptions([]); setOptionsLoading(false) })
    return () => controller.abort()
  }, [nodeType, field, optionQuery, activeField.mode])

  useEffect(() => {
    const controller = new AbortController()
    setSearchLoading(true)
    setSearchError(null)
    const params = new URLSearchParams()
    for (const f of filters) {
      if (f.nodeType === 'DataRecord' && f.field === 'anyText') params.set('q', f.value)
      else if (f.nodeType === 'DataRecord' && f.field === 'reportDateFrom') params.set('from', f.value)
      else if (f.nodeType === 'DataRecord' && f.field === 'reportDateTo') params.set('to', f.value)
      else { params.set('nodeType', f.nodeType); params.set('field', f.field); params.set('value', f.value) }
    }
    params.set('offset', String(offset))
    params.set('limit', String(PAGE_SIZE))
    fetch(`/api/records?${params.toString()}`, { signal: controller.signal })
      .then(async (r) => {
        if (!r.ok) { const body = await r.json().catch(() => null); throw new Error(body?.detail || `Search failed (${r.status})`) }
        return r.json() as Promise<SearchResponse>
      })
      .then((data) => { setSearch(data); setSearchLoading(false) })
      .catch((err: unknown) => {
        if ((err as { name?: string }).name === 'AbortError') return
        setSearchError(err instanceof Error ? err.message : 'Search failed')
        setSearchLoading(false)
      })
    return () => controller.abort()
  }, [filters, offset])

  useEffect(() => {
    if (!selectedId) { setDetail(null); setRelated(null); setDetailError(null); return }
    const controller = new AbortController()
    setDetailLoading(true)
    setDetailError(null)
    const id = encodeURIComponent(selectedId)
    Promise.all([
      fetch(`/api/records/${id}`, { signal: controller.signal }).then(async (r) => { if (!r.ok) throw new Error(r.status === 404 ? 'Record not found.' : `Could not load record (${r.status})`); return r.json() as Promise<Detail> }),
      fetch(`/api/records/${id}/related`, { signal: controller.signal }).then(async (r) => { if (!r.ok) throw new Error(r.status === 404 ? 'Related records not found.' : `Could not load related records (${r.status})`); return r.json() as Promise<RelatedResponse> }),
    ]).then(([d, rel]) => { setDetail(d); setRelated(rel); setDetailLoading(false) })
      .catch((err: unknown) => { if ((err as { name?: string }).name === 'AbortError') return; setDetailError(err instanceof Error ? err.message : 'Could not load record'); setDetailLoading(false) })
    return () => controller.abort()
  }, [selectedId])

  const items = search?.items ?? []
  const total = search?.total ?? 0
  const pagePoints = items.flatMap((item) => item.mapPoints)

  function addFilter() {
    const f = activeField
    let value = ''
    let label = ''
    if (f.mode === 'text') { value = textValue.trim(); label = value }
    else if (f.mode === 'date') { value = dateValue; label = dateValue }
    else if (f.mode === 'select') { value = selectedOption?.value || optionQuery; label = selectedOption?.label || optionQuery }
    else { value = selectedOption?.value || ''; label = selectedOption ? optionLabel(selectedOption) : '' }
    if (!value) return
    // For autocomplete, require a selected option to avoid guessing.
    if (f.mode === 'autocomplete' && !selectedOption) return
    const next: Filter = { id: filterId(), nodeType, field: f.value, fieldLabel: f.label, value, label }
    setFilters((prev) => {
      const isStructured = !(next.nodeType === 'DataRecord' && (next.field === 'anyText' || next.field === 'reportDateFrom' || next.field === 'reportDateTo'))
      const without = prev.filter((p) => {
        if (p.nodeType === next.nodeType && p.field === next.field) return false
        // API supports one structured entity/property filter at a time; keep date/text filters.
        if (isStructured) {
          const pStructured = !(p.nodeType === 'DataRecord' && (p.field === 'anyText' || p.field === 'reportDateFrom' || p.field === 'reportDateTo'))
          return !pStructured
        }
        return true
      })
      return [...without, next]
    })
    setOffset(0)
    setTextValue(''); setDateValue(''); setOptionQuery(''); setSelectedOption(null)
  }

  function removeFilter(id: string) { setFilters((prev) => prev.filter((f) => f.id !== id)); setOffset(0) }
  function clearAll() { setFilters([]); setOffset(0); setTextValue(''); setDateValue(''); setOptionQuery(''); setSelectedOption(null) }
  function openRecord(id: string) {
    setSelectedId(id)
    window.requestAnimationFrame(() => { document.getElementById('detail-panel')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }) })
  }
  async function promote(linkId: string) {
    setPromoting(linkId)
    try {
      const r = await fetch(`/api/links/${encodeURIComponent(linkId)}/promote`, { method: 'POST' })
      if (!r.ok) { const body = await r.json().catch(() => null); throw new Error(body?.detail || `Could not promote link (${r.status})`) }
      if (selectedId) {
        const rel = await fetch(`/api/records/${encodeURIComponent(selectedId)}/related`).then((res) => res.json() as Promise<RelatedResponse>)
        setRelated(rel)
      }
    } catch (err) { setDetailError(err instanceof Error ? err.message : 'Could not promote link') }
    finally { setPromoting(null) }
  }

  const canPrev = offset > 0
  const canNext = offset + PAGE_SIZE < total

  return (
    <div className="app">
      <header className="masthead">
        <div>
          <p className="eyebrow">National Archives · RG 218</p>
          <h1>Situation Report Army</h1>
          <p className="masthead-sub">Ground combat operations in Vietnam, 1966–1973. Search records, inspect locations, and trace connections.</p>
        </div>
        <div className="masthead-mark" aria-hidden="true"><span>SITRA</span></div>
      </header>

      <main className="layout">
        <section className="panel controls" aria-label="Search controls">
          <div className="section-head">
            <div>
              <p className="eyebrow">Explore</p>
              <h2>Find records</h2>
            </div>
            <div className="result-count" aria-live="polite">
              <strong>{total.toLocaleString()}</strong>
              <span>{total === 1 ? 'record' : 'records'}</span>
            </div>
          </div>

          <div className="search-form">
            <label className="field">
              <span>Node type</span>
              <select value={nodeType} onChange={(e) => setNodeType(e.target.value as NodeType)}>
                {NODE_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </select>
            </label>

            <label className="field">
              <span>Property</span>
              <select value={activeField.value} onChange={(e) => setField(e.target.value)}>
                {fields.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
              </select>
            </label>

            {activeField.mode === 'text' && (
              <label className="field field-wide">
                <span>Value</span>
                <input type="search" value={textValue} onChange={(e) => setTextValue(e.target.value)} placeholder="Type a search term…" maxLength={256} />
              </label>
            )}

            {activeField.mode === 'date' && (
              <label className="field field-wide">
                <span>Value</span>
                <input type="date" value={dateValue} onChange={(e) => setDateValue(e.target.value)} min="1965-01-01" max="1973-12-31" />
              </label>
            )}

            {activeField.mode === 'select' && (
              <label className="field field-wide">
                <span>Value {optionsLoading ? '(loading…)' : ''}</span>
                <select value={selectedOption?.value || ''} onChange={(e) => {
                  const v = e.target.value
                  const opt = options.find((o) => o.value === v) || null
                  setSelectedOption(opt)
                  setOptionQuery(opt?.label || '')
                }}>
                  <option value="">Select a value…</option>
                  {options.map((o) => <option key={o.value} value={o.value}>{optionLabel(o)}</option>)}
                </select>
              </label>
            )}

            {activeField.mode === 'autocomplete' && (
              <div className="field field-wide">
                <label htmlFor="value-input"><span>Value (type to search, then pick)</span></label>
                <input id="value-input" type="text" value={optionQuery} onChange={(e) => { setOptionQuery(e.target.value); setSelectedOption(null) }}
                  placeholder={`Search ${activeField.label.toLowerCase()}…`} autoComplete="off" />
                <div className="suggestions" role="listbox" aria-label="Suggestions">
                  {optionsLoading && <div className="suggestion muted">Loading suggestions…</div>}
                  {!optionsLoading && optionQuery.trim() && options.length === 0 && <div className="suggestion muted">No matches. Try a different term.</div>}
                  {!optionsLoading && options.map((o) => (
                    <button type="button" key={`${o.value}-${o.label}`} role="option" aria-selected={selectedOption?.value === o.value}
                      className={`suggestion ${selectedOption?.value === o.value ? 'selected' : ''}`}
                      onClick={() => { setSelectedOption(o); setOptionQuery(optionLabel(o)) }}>
                      <span className="suggestion-label">{o.label}</span>
                      {(o.kind || o.service) && <span className="suggestion-meta">{[o.kind, o.service].filter(Boolean).join(' · ')}</span>}
                    </button>
                  ))}
                </div>
                {selectedOption && <p className="muted small selected-hint">Selected: {optionLabel(selectedOption)}</p>}
              </div>
            )}

            <div className="actions">
              <button type="button" className="primary" onClick={addFilter} disabled={activeField.mode === 'autocomplete' ? !selectedOption : (activeField.mode === 'select' ? !selectedOption : activeField.mode === 'date' ? !dateValue : !textValue.trim())}>Add filter</button>
              <button type="button" className="secondary" onClick={clearAll}>Clear all</button>
            </div>
          </div>

          {filters.length > 0 && (
            <div className="active-filters" aria-label="Active filters">
              {filters.map((f) => (
                <span key={f.id} className="filter-tag">
                  <span className="filter-tag-label">{NODE_TYPES.find(n=>n.value===f.nodeType)?.label} · {f.fieldLabel}:</span> {f.label}
                  <button type="button" className="filter-remove" aria-label={`Remove ${f.fieldLabel} filter`} onClick={() => removeFilter(f.id)}>×</button>
                </span>
              ))}
            </div>
          )}
          <p className="muted small hierarchy-note">Hierarchy: Node type → Property → Value. Entity filters (Unit, Location, Material, Event) return Data Records connected in the ontology.</p>
        </section>
        <section className="panel results" aria-label="Search results">
          <div className="section-head">
            <div>
              <p className="eyebrow">Results</p>
              <h2>Records</h2>
            </div>
            <div className="pager">
              <button className="secondary small" disabled={!canPrev || searchLoading} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</button>
              <span className="muted small">{total === 0 ? '0' : `${offset + 1}–${Math.min(offset + PAGE_SIZE, total)}`} of {total.toLocaleString()}</span>
              <button className="secondary small" disabled={!canNext || searchLoading} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</button>
            </div>
          </div>

          {searchError && <div className="state error" role="alert"><strong>Could not load results.</strong><p>{searchError}</p></div>}
          {searchLoading && <div className="state loading" aria-live="polite">Loading records…</div>}
          {!searchLoading && !searchError && items.length === 0 && (
            <div className="state empty">
              <strong>No records found.</strong>
              <p>{filters.length ? 'Try removing a filter or choosing a different value.' : 'No records are available.'}</p>
            </div>
          )}
          <ul className="record-list">
            {items.map((item) => {
              const selected = item.record.dataRecordId === selectedId
              return (
                <li key={item.record.dataRecordId}>
                  <button className={`record-card ${selected ? 'selected' : ''}`} onClick={() => openRecord(item.record.dataRecordId)} aria-pressed={selected}>
                    <div className="record-card-top">
                      <span className="record-id mono">{nodeLabel(item.record)}</span>
                      <span className="record-date">{dateLabel(item.record.reportDate)}</span>
                    </div>
                    <p className="record-title">{titleFor(item.record)}</p>
                    <p className="muted small">
                      {[asText(item.record.dataTypeLabel || item.record.DATAT), item.mapPoints.length ? `${item.mapPoints.length} map point${item.mapPoints.length === 1 ? '' : 's'}` : 'No verified map point'].filter(Boolean).join(' · ')}
                    </p>
                  </button>
                </li>
              )
            })}
          </ul>
        </section>
        <section className="panel map-panel" aria-label="Map">
          <div className="section-head">
            <div>
              <p className="eyebrow">Map</p>
              <h2>Verified locations</h2>
            </div>
            <span className="muted small">{pagePoints.length} point{pagePoints.length === 1 ? '' : 's'} on this page</span>
          </div>
          <div className="map-frame">
            <MapContainer center={mapCenter(pagePoints)} zoom={6} scrollWheelZoom={false} className="map">
              <TileLayer
                attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
                url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
              />
              <FitBounds points={pagePoints.length ? pagePoints : []} />
              {items.flatMap((item) =>
                item.mapPoints.map((point) => {
                  const selected = item.record.dataRecordId === selectedId
                  return (
                    <CircleMarker
                      key={`${item.record.dataRecordId}-${point.pointId}`}
                      center={[point.latitude, point.longitude]}
                      radius={selected ? 8 : 6}
                      pathOptions={{ color: selected ? '#3F5940' : '#B58B5A', weight: 2, fillColor: selected ? '#556B2F' : '#D7B48A', fillOpacity: 0.9 }}
                      eventHandlers={{ click: () => openRecord(item.record.dataRecordId) }}
                    >
                      <Tooltip>
                        <span>{nodeLabel(item.record)} · {dateLabel(item.record.reportDate)}</span>
                      </Tooltip>
                    </CircleMarker>
                  )
                }),
              )}
            </MapContainer>
          </div>
          <p className="muted small map-note">Only verified objective coordinates are plotted. Unresolved or ambiguous references remain in record details.</p>
        </section>

        <section className="panel timeline-panel" aria-label="Timeline">
          <div className="section-head">
            <div>
              <p className="eyebrow">Timeline</p>
              <h2>Report dates</h2>
            </div>
            <span className="muted small">Current page</span>
          </div>
          <Timeline items={items} selectedId={selectedId} onSelect={openRecord} />
        </section>

        <section className="panel detail" id="detail-panel" aria-label="Record details">
          <div className="section-head">
            <div>
              <p className="eyebrow">Record detail</p>
              <h2>{detail ? nodeLabel(detail.record) : 'Select a record'}</h2>
            </div>
            {detail?.record.reportDate && <span className="muted small">{dateLabel(detail.record.reportDate)}</span>}
          </div>

          {!selectedId && <div className="state empty"><strong>No record selected.</strong><p>Choose a record from the list, map, or timeline to see its details and connections.</p></div>}
          {detailError && <div className="state error" role="alert"><strong>Could not load record.</strong><p>{detailError}</p></div>}
          {detailLoading && <div className="state loading" aria-live="polite">Loading record details…</div>}

          {detail && !detailLoading && (
            <div className="detail-content">
              <div className="detail-summary">
                <div>
                  <p className="detail-title">{titleFor(detail.record)}</p>
                  <p className="muted small mono">ID: {detail.record.dataRecordId}</p>
                </div>
                <div className="summary-tags">
                  {asText(detail.record.dataTypeLabel || detail.record.DATAT) && <span className="chip">{asText(detail.record.dataTypeLabel || detail.record.DATAT)}</span>}
                  {Array.isArray(detail.record.sourceFiles) && detail.record.sourceFiles.map((f) => <span key={String(f)} className="chip">{String(f)}</span>)}
                </div>
              </div>

              <div className="detail-grid">
                <div className="detail-block">
                  <h3>Source fields</h3>
                  <dl className="props">
                    {Object.entries(detail.record)
                      .filter(([k, v]) => k !== 'searchText' && v !== null && v !== undefined && v !== '' && !(Array.isArray(v) && v.length === 0))
                      .map(([k, v]) => (
                        <div key={k} className="prop-row">
                          <dt>{k}</dt>
                          <dd className="mono">{asText(v)}</dd>
                        </div>
                      ))}
                  </dl>
                </div>

                <div className="detail-block">
                  <h3>Map points</h3>
                  {detail.mapPoints.length === 0 ? <p className="muted small">No verified coordinates for this record.</p> : (
                    <ul className="point-list">
                      {detail.mapPoints.map((p) => (
                        <li key={p.pointId} className="point-item">
                          <span className="mono">{p.sourceMgrs || p.sourceUtm || p.pointId}</span>
                          <span className="muted small">{p.latitude.toFixed(5)}, {p.longitude.toFixed(5)} {p.mgrsGzd ? `· ${p.mgrsGzd}` : ''}</span>
                        </li>
                      ))}
                    </ul>
                  )}

                  <h3 className="subhead">Source entities</h3>
                  {detail.entities.length === 0 ? <p className="muted small">No source-backed entity links.</p> : (
                    <ul className="entity-list">
                      {detail.entities.map((e, i) => (
                        <li key={`${e.relationship}-${i}`} className="entity-item">
                          <span className="entity-rel">{e.relationship}</span>
                          <span className="entity-name">{asText(e.properties.name || e.properties.locationName || e.properties.unitKey || e.properties.locationKey || e.properties.eventId || e.labels.join(', '))}</span>
                          <span className="muted small">{e.labels.join(', ')}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>

              <div className="detail-block">
                <div className="section-head compact">
                  <h3>Periodic occurrences</h3>
                  <span className="muted small">{detail.periodicSets.length} set(s)</span>
                </div>
                {detail.periodicSets.length === 0 ? <p className="muted small">No periodic sets.</p> : (
                  <div className="periodic-list">
                    {detail.periodicSets.map((set) => (
                      <details key={set.periodicSetId} className="periodic-item">
                        <summary>
                          <span className="periodic-title">Set {String(set.setNumber)} <span className="muted mono">· {set.periodicSetId}</span></span>
                          <span className="muted small">{Array.isArray(set.materials) && set.materials.length ? `${set.materials.length} material(s)` : asText(set.coordinateStatus || '')}</span>
                        </summary>
                        <div className="periodic-body">
                          <dl className="props compact">
                            {Object.entries(set).filter(([k, v]) => k !== 'materials' && v !== null && v !== undefined && v !== '').map(([k, v]) => (
                              <div key={k} className="prop-row">
                                <dt>{k}</dt>
                                <dd className="mono">{asText(v)}</dd>
                              </div>
                            ))}
                          </dl>
                          {Array.isArray(set.materials) && set.materials.length > 0 && (
                            <div className="materials">
                              <p className="eyebrow">Materials</p>
                              <ul>
                                {set.materials.map((m, i) => (
                                  <li key={asText(m.materialKey) || i} className="material-row">
                                    <span className="chip">{asText((m.labels as string[] | undefined)?.find((l) => l !== 'Material') || m.kind || 'Material')}</span>
                                    <span>{asText(m.name || m.materialKey)}</span>
                                    {m.quantity != null && <span className="muted small">qty {asText(m.quantity)}</span>}
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </div>
                      </details>
                    ))}
                  </div>
                )}
              </div>

              <div className="detail-block">
                <div className="section-head compact">
                  <h3>Connection network</h3>
                  <span className="muted small">Records and materials</span>
                </div>
                {related ? (
                  <NetworkGraph
                    current={detail.record}
                    related={related.items}
                    materials={related.materials}
                    onOpenRecord={openRecord}
                    onPromote={promote}
                    promoting={promoting}
                  />
                ) : <p className="muted small">Loading connections…</p>}
              </div>
            </div>
          )}
        </section>
      </main>

      <footer className="footer">
        <span>SITRA Viewer</span>
        <span className="muted">Data: NARA RG 218, Situation Report Army (1966–1973). Coordinates shown only when verified.</span>
      </footer>
    </div>
  )
}
