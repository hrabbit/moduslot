CREATE TABLE IF NOT EXISTS configured_esp32_devices (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    topic_prefix TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    is_virtual INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
