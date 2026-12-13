CREATE TABLE IF NOT EXISTS configured_carrera_devices (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    device_path TEXT NOT NULL UNIQUE,
    transport_type TEXT NOT NULL DEFAULT 'serial',
    firmware_version TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    is_virtual INTEGER NOT NULL DEFAULT 0,
    last_connected_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
