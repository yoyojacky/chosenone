PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('open', 'paused', 'completed')),
    group_names_json TEXT NOT NULL,
    group_sizes_json TEXT NOT NULL,
    tickets_json TEXT NOT NULL,
    next_ticket INTEGER NOT NULL DEFAULT 0,
    commitment TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS participants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    group_number INTEGER CHECK (group_number BETWEEN 1 AND 5),
    drawn_at TEXT,
    draw_order INTEGER,
    UNIQUE (event_id, position),
    UNIQUE (event_id, draw_order)
);

CREATE INDEX IF NOT EXISTS participants_event_drawn
ON participants(event_id, drawn_at);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER REFERENCES events(id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
