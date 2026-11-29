CREATE TABLE IF NOT EXISTS configured_devices (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    mac_address TEXT NOT NULL UNIQUE,
    firmware_version TEXT,
    last_connected_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
