CREATE SCHEMA IF NOT EXISTS scanner;

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS scanner.scans (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  file_name text NOT NULL CHECK (length(trim(file_name)) BETWEEN 1 AND 255),
  file_path text NOT NULL UNIQUE CHECK (length(trim(file_path)) BETWEEN 1 AND 1024),
  status text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS scanner.findings (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  scan_id uuid NOT NULL REFERENCES scanner.scans(id) ON DELETE CASCADE,
  rule_id text NOT NULL CHECK (length(trim(rule_id)) BETWEEN 1 AND 255),
  severity text NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
  message text NOT NULL CHECK (length(trim(message)) BETWEEN 1 AND 5000),
  file_path text NOT NULL CHECK (length(trim(file_path)) BETWEEN 1 AND 2048),
  line_start integer NOT NULL CHECK (line_start > 0)
);

CREATE INDEX IF NOT EXISTS scans_status_idx
  ON scanner.scans (status);

CREATE INDEX IF NOT EXISTS findings_scan_id_idx
  ON scanner.findings (scan_id);
