-- ExportPilot schema (Postgres 16 + pgvector). Applied automatically by `docker compose up -d db`.
-- v1 of the API reads rates from data/rates/*.csv (the source of truth) and keeps shipments in memory;
-- these tables are for the Postgres-backed repositories and for Shivam's retrieval (chunks).
-- Column names follow data/rates/*.csv so the CSVs load with COPY ... CSV HEADER.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS rate_rodtep (
  row_id           TEXT PRIMARY KEY,
  hs_code          VARCHAR(8) NOT NULL CHECK (hs_code ~ '^[0-9]{8}$'),
  appendix         TEXT NOT NULL CHECK (appendix IN ('4R', '4RE')),
  description      TEXT,
  uqc              TEXT,
  rate_pct         NUMERIC(7,3) NOT NULL,
  cap_per_unit     NUMERIC(12,2),
  notification_ref TEXT NOT NULL,
  source           TEXT NOT NULL,
  page             INT  NOT NULL CHECK (page >= 1),
  effective_from   DATE NOT NULL,
  effective_to     DATE,
  verified_by      TEXT NOT NULL,
  verified_on      DATE NOT NULL,
  UNIQUE (hs_code, appendix, effective_from)
);

CREATE TABLE IF NOT EXISTS rate_rosctl (
  row_id           TEXT PRIMARY KEY,
  air_item         TEXT NOT NULL,
  component        TEXT NOT NULL CHECK (component IN ('state', 'central')),
  description      TEXT,
  uqc              TEXT,
  rate_pct         NUMERIC(7,3) NOT NULL,
  cap_per_unit     NUMERIC(12,2),
  notification_ref TEXT NOT NULL,
  source           TEXT NOT NULL,
  page             INT  NOT NULL CHECK (page >= 1),
  effective_from   DATE NOT NULL,
  effective_to     DATE,
  verified_by      TEXT NOT NULL,
  verified_on      DATE NOT NULL,
  UNIQUE (air_item, component, effective_from)
);

CREATE TABLE IF NOT EXISTS rate_drawback (
  row_id           TEXT PRIMARY KEY,
  tariff_item      TEXT NOT NULL,
  description      TEXT,
  uqc              TEXT,
  rate_pct         NUMERIC(7,3) NOT NULL,
  cap_per_unit     NUMERIC(12,2),
  notification_ref TEXT NOT NULL,
  source           TEXT NOT NULL,
  page             INT  NOT NULL CHECK (page >= 1),
  effective_from   DATE NOT NULL,
  effective_to     DATE,
  verified_by      TEXT NOT NULL,
  verified_on      DATE NOT NULL,
  UNIQUE (tariff_item, effective_from)
);

CREATE TABLE IF NOT EXISTS scheme_validity (
  window_id        TEXT PRIMARY KEY,
  scheme           TEXT NOT NULL CHECK (scheme IN ('RoDTEP', 'RoSCTL', 'Drawback')),
  applies_to       TEXT NOT NULL,
  effective_from   DATE NOT NULL,
  effective_to     DATE,
  notification_ref TEXT NOT NULL,
  source           TEXT NOT NULL,
  page             INT  NOT NULL CHECK (page >= 1),
  quote            TEXT NOT NULL,
  verified_by      TEXT NOT NULL,
  verified_on      DATE NOT NULL
);

CREATE TABLE IF NOT EXISTS hs_air_map (
  hs_code          VARCHAR(8) NOT NULL,
  hs_code_origin   TEXT NOT NULL,
  "table"          TEXT NOT NULL CHECK ("table" IN ('rosctl', 'drawback')),
  air_item         TEXT NOT NULL,
  condition        TEXT NOT NULL,
  source           TEXT NOT NULL,
  page             INT  NOT NULL CHECK (page >= 1),
  effective_from   DATE NOT NULL,
  effective_to     DATE,
  verified_by      TEXT NOT NULL,
  verified_on      DATE NOT NULL,
  PRIMARY KEY (hs_code, "table", effective_from)
);

-- RAG corpus (SPEC §5.2), owned by Shivam.
CREATE TABLE IF NOT EXISTS chunks (
  id           SERIAL PRIMARY KEY,
  source_doc   TEXT NOT NULL,
  scheme       TEXT,
  section_path TEXT,
  page_from    INT,
  page_to      INT,
  text         TEXT NOT NULL,
  embedding    VECTOR(384),
  tsv_en       TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
  tsv_simple   TSVECTOR GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED
);
CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS chunks_tsv_en ON chunks USING gin (tsv_en);
CREATE INDEX IF NOT EXISTS chunks_tsv_simple ON chunks USING gin (tsv_simple);

-- Shipments and audit trail (Postgres-backed store; v1 keeps these in memory).
CREATE TABLE IF NOT EXISTS shipments (
  id          TEXT PRIMARY KEY,
  body        JSONB NOT NULL,          -- app.models.Shipment
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS evaluations (
  id             SERIAL PRIMARY KEY,
  shipment_id    TEXT NOT NULL REFERENCES shipments(id) ON DELETE CASCADE,
  engine_version TEXT NOT NULL,
  inputs_hash    TEXT NOT NULL,
  result         JSONB NOT NULL,       -- app.models.EvaluationResult
  evaluated_at   TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS evaluations_shipment ON evaluations (shipment_id, evaluated_at DESC);
