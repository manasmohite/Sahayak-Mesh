-- Sahayak Mesh HQ SQLite Schema

CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY,
    ts INTEGER NOT NULL,
    shelter TEXT NOT NULL,
    res TEXT NOT NULL,
    qty INTEGER NOT NULL,
    urg INTEGER NOT NULL,
    ppl INTEGER,
    loc TEXT,
    note TEXT,
    hops INTEGER DEFAULT 0,
    received_at INTEGER NOT NULL,
    status TEXT DEFAULT 'PENDING'
);

CREATE TABLE IF NOT EXISTS inventory (
    unit_id TEXT PRIMARY KEY,
    res TEXT NOT NULL,
    qty_total INTEGER NOT NULL DEFAULT 1,
    qty_available INTEGER NOT NULL DEFAULT 1,
    location TEXT DEFAULT 'HQ',
    status TEXT DEFAULT 'AVAILABLE'
);

CREATE TABLE IF NOT EXISTS shelters (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    loc TEXT,
    priority_weight REAL DEFAULT 1.0,
    capacity INTEGER DEFAULT 100
);

CREATE TABLE IF NOT EXISTS allocations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id TEXT NOT NULL,
    unit_id TEXT NOT NULL,
    shelter TEXT NOT NULL,
    res TEXT NOT NULL,
    qty INTEGER NOT NULL DEFAULT 1,
    ts INTEGER NOT NULL,
    FOREIGN KEY (plan_id) REFERENCES plans(plan_id)
);

CREATE TABLE IF NOT EXISTS plans (
    plan_id TEXT PRIMARY KEY,
    ts INTEGER NOT NULL,
    explanation TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    delivered_to TEXT DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS negotiation_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id TEXT NOT NULL,
    step INTEGER NOT NULL,
    agent TEXT NOT NULL,
    content TEXT NOT NULL,
    ts INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS seen_packets (
    msg_id TEXT PRIMARY KEY,
    first_seen INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS v2_request_highwater (
    origin_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    highest_revision INTEGER NOT NULL,
    kind TEXT NOT NULL,
    latest_msg_id TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (origin_id, request_id)
);

CREATE TABLE IF NOT EXISTS v2_reports (
    msg_id TEXT PRIMARY KEY,
    origin_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    kind TEXT NOT NULL,
    origin_ts INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    as_of_ts INTEGER NOT NULL,
    shelter TEXT NOT NULL,
    res TEXT NOT NULL,
    unit TEXT NOT NULL,
    qty INTEGER NOT NULL,
    urg INTEGER NOT NULL,
    ppl INTEGER,
    loc TEXT,
    note TEXT,
    hops INTEGER NOT NULL DEFAULT 0,
    authenticated INTEGER NOT NULL DEFAULT 0,
    received_at INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE'
);

CREATE INDEX IF NOT EXISTS idx_v2_reports_req_rev
    ON v2_reports (origin_id, request_id, revision DESC);
