# SITRA Viewer

Containerized React and FastAPI scaffold for the National Archives' Situation Report Army records (NAID 604416). Source details are in [docs/nara-source.md](docs/nara-source.md).

## Run

Requires Docker Compose.

Copy `.env.example` to `.env` to override the local Neo4j connection defaults.

```sh
docker compose up --build
```

Open <http://localhost:8080>. The API health endpoint is proxied at <http://localhost:8080/api/health>; Neo4j Browser is at <http://localhost:7474>. Neo4j runs locally without authentication and stores data in a persistent Docker volume.

For hot-reload development, run:

```sh
docker compose -f compose.yaml -f compose.dev.yaml up --build
```

Open <http://localhost:8080> for the frontend in development mode too.

Run backend unit and integration tests against a disposable Neo4j instance:

```sh
docker compose -f compose.yaml -f compose.dev.yaml exec -e NEO4J_TEST_URI=bolt://neo4j:7687 backend uv run --no-sync pytest
```

## Import command

Put the four translated [NARA SITRA files](docs/nara-source.md) in `data/`. Start Neo4j, then run the importer separately from app startup:

```sh
docker compose up -d neo4j
docker compose run --rm backend uv run --no-sync python -m app.import_data \
  --source /data/SITRA.TR.6668.txt --source /data/SITRA.TR.69.txt \
  --source /data/SITRA.TR.70.txt --source /data/SITRA.TR.7173.txt
```

Pass one `--source` per file. The command prints source-row, skipped-row, logical-record, occurrence, and inferred-link counts. Full link materialization can be lengthy; use `--defer-links` to make records available first, then run the same command with `--infer-only` instead of the source arguments. See [API documentation](docs/api.md).
