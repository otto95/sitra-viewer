# Vietnam Conflict Data Explorer MVP Plan

## Goal

Build a polished, container-ready web app for exploring NARA's *Situation Report Army* records (catalog ID 604416). Users can search and filter by date, inspect results on a map and creation-date timeline, and view the connections for an individual record. Keep the feature set limited to these workflows.

## Repository

GitHub repository: https://github.com/otto95/sitra-viewer

## Phase 1: Project foundation

- [x] Confirm NARA's source-level metadata and advertised file formats needed to assess search, dates, locations, and record relationships. Record confirmed details and defer exact source-file layouts to Phase 3.
- [x] Use Neo4j Community Edition as the only application database, running locally at no cost; no relational database or hosted database service.
- [x] Scaffold a Python API backend and a client-rendered React app in `frontend/` using current, widely adopted libraries.
- [x] Add `.gitignore`, dependency manifests/lockfiles, local configuration examples, and container build/run configuration for the app and local Neo4j Community Edition, with a persistent local data volume.
- [x] Scaffold a separate, documented import command entry point; starting the app must not trigger data ingestion. Implement the loader in Phase 3.
- [x] Add a minimal README with setup, run, and separate import instructions.
- [x] Establish a repeatable local development workflow and a health check for the backend.

**Success criteria**

- [x] A clean checkout can install dependencies and start the frontend, backend, and local Neo4j Community Edition using documented commands or containers; app startup does not import data, and import has a separate documented command.
- [x] The frontend can reach the backend health endpoint; no user credentials or user management are required.

## Phase 2: Graph schema from ontology

- [x] Use `docs/ontology_description.md` as the source for entity types, properties, and relationships.
- [x] Replace `Report` and `SourceGroup` in the Neo4j schema with one `DataRecord` per exact 12-character SITRA control key. Add constraints and indexes for record identity, search, and date filtering.
- [x] Define how NARA fields map to a canonical Data Record, distinct periodic occurrences, and source-backed entity links. Preserve source grid references alongside verified coordinates.
- [x] Compare relationships apparent in the source data with those expressible in the ontology. Recommend and document schema modifications wherever a useful relationship cannot be represented; incorporate needed changes before finalizing the schema.
- [x] Infer possible links only between records no more than seven calendar days apart that share a resolved unit or specific place. Keep the original evidence and distinguish user-confirmed links from source-stated relationships.
- [x] Validate Neo4j traversal through source-backed events, units, locations, and all three material types (`Weapon`, `Ammunition`, `Provision`). Verify that repeated periodic occurrences stay separate and that map queries return multiple verified points while excluding ambiguous references.
- [x] Run all 10 backend tests, including live Neo4j validation with synthetic records for search, date filtering, the seven-day cutoff, and link confirmation.

**Success criteria**

- [x] The graph schema is traceable to `docs/ontology_description.md`, with interpretation decisions documented.
- [x] Any schema changes recommended after reviewing the data are documented with their rationale and reflected in the finalized model.
- [x] A representative sample can be modeled and queried in Neo4j, including source-stated relationships and metadata-inferred possible links; a possible link can be promoted to a definite link without losing its evidence or provenance.
- [x] The schema supports the required search and date-filter workflows without adding unrelated data concepts.
- [x] The schema and run commands are documented in [docs/graph-schema.md](docs/graph-schema.md).

**Handoff:** Phase 2 is complete on `phase-2-canonical-sitra`; it is not merged into `main`. Bulk import, coordinate verification, and API integration remain in Phase 3. Map and network UI integration remain in Phase 4.

## Phase 3: One-time data ingestion and API

- [x] Provide a separate command that loads the four translated NARA files into local Neo4j, preserving the original control keys, fixed fields, and periodic occurrences. App startup does not import data.
- [x] Use the four fixed-width translations, index the raw and decoded searchable values, and normalize valid calendar and ordinal dates to ISO `YYYY-MM-DD` (1965–1973) while preserving the raw fields.
- [x] Test all four supported grid-zone candidates and preserve each raw reference. Store coordinates only when exactly one candidate falls within its geographic grid zone.
- [x] Implement and test link materialization: two report dates within seven calendar days inclusive, plus a shared resolved unit or specific place. Preserve evidence and inferred origin after confirmation.
- [x] Provide a documented API for search, date filters, pagination, record details, verified map points, material navigation, related records, and link promotion.
- [x] Keep incomplete records searchable without date bounds; do not invent dates or coordinates for unparseable fields.

**Success criteria**

- [x] Verify the complete source-record load against clean Neo4j: 742,591 rows, 264,089 logical records, 1,271,746 periodic occurrences, and zero skipped rows, with link materialization deferred.
- [x] Verify complete inferred-link materialization on the full dataset: the importer reported 16,106,651 links, matching the independent Neo4j count.
- [x] Document API responses and test search, dates, pagination, detail, verified map results, graph traversal, and promotion against live Neo4j.
- [x] Test search-text capture for all source fields and date handling across supported and invalid inputs.
- [x] Test known conversions for all four GZDs and exclusion of missing, invalid, and ambiguous references from plotted results.

## Phase 4: Explorer experience

- [x] Build a cohesive responsive interface in `frontend/` with a clear search field, date limits, result count, and readable record list.
- [x] Start the search interface with a node-type selector. For Data Record, show property filters (date from/to and all indexed-field text search); other node types are navigated through record connections.
- [x] Apply the supplied palette: Olive Drab `#556B2F`, Field Green `#3F5940`, Coyote Tan `#B58B5A`, Deep Charcoal `#242820`, Warm Gray `#77766D`, and Parchment `#F3F0E6`.
- [x] Plot all verified objective points for each current search result. Selecting a point opens its owning record; unresolved references remain in record details.
- [x] Plot results along a timeline by report date, keeping date filtering consistent with search results.
- [x] Provide a record detail view with a network graph of that record and its associated records. Material nodes are selectable and show other records referencing the same material. Inferred record links are labeled possible; promotion updates the link to user-confirmed.
- [x] Include clear loading, empty, and error states; keep controls and navigation limited to the MVP workflows.

**Success criteria**

- [x] Search terms and date limits update the same result set shown in the list, map, and timeline.
- [x] Selecting a result from the list or map opens its details and relationship graph; possible links are labeled, and promoting one changes its displayed status to definite.
- [x] The layout uses responsive breakpoints and keyboard-operable controls with no horizontal overflow in the implemented layout; full visual browser verification remains for Phase 5.

## Phase 5: Verification and polish

- [ ] Run backend and frontend unit tests; add focused tests for important UI behavior and data transformations.
- [ ] Add Playwright end-to-end coverage for search, date filtering, map/timeline synchronization, record relationship navigation, and promoting a possible link to a definite link.
- [ ] Exercise the containerized app with representative imported data and fix defects found in integration testing.
- [ ] Review accessibility basics, responsive layout, visual consistency, and performance for the intended dataset size.
- [ ] Confirm documentation accurately describes import, configuration, tests, and startup.

**Success criteria**

- [ ] Unit and end-to-end suites pass from documented commands.
- [ ] A fresh container startup can serve the app against the database; after the documented separate import command loads the dataset, the core workflows work without manual database edits.
- [ ] Final review confirms all MVP requirements work and no unrelated features have been added.

## Phase 6: Ready for use

- [ ] Start the completed app in the workspace using the documented container workflow.
- [ ] Verify the running frontend and API are reachable and the core search workflow works against the available dataset.
- [ ] Record the local URL, startup command, and any data-source limitation in the final handoff.

**Success criteria**

- [ ] The app is running and ready for the user to explore, with a clear note if NARA access or source data availability limits the loaded records.
