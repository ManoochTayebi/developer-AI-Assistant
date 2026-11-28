CREATE TABLE IF NOT EXISTS runs (
 id uuid PRIMARY KEY, developer text NOT NULL, team text NOT NULL, item jsonb NOT NULL,
 scenario text NOT NULL, status text NOT NULL DEFAULT 'queued', stage text NOT NULL DEFAULT 'queued',
 worker text, gate jsonb, state jsonb NOT NULL DEFAULT '{}', created timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS jobs (
 id uuid PRIMARY KEY, run_id uuid NOT NULL REFERENCES runs, decision jsonb,
 status text NOT NULL DEFAULT 'ready', attempts integer NOT NULL DEFAULT 0,
 published timestamptz, created timestamptz NOT NULL DEFAULT now(), error text
);
CREATE TABLE IF NOT EXISTS events (
 id bigserial PRIMARY KEY, run_id uuid NOT NULL REFERENCES runs, kind text NOT NULL, data jsonb NOT NULL,
 created timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS events_run ON events(run_id,id);
CREATE TABLE IF NOT EXISTS workers (name text PRIMARY KEY, seen timestamptz NOT NULL, run_id uuid);
