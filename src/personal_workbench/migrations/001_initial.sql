CREATE TABLE projects (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 200),
    description TEXT NOT NULL,
    search_name TEXT NOT NULL,
    search_description TEXT NOT NULL,
    archived_at TEXT,
    revision INTEGER NOT NULL CHECK(revision > 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE tasks (
    id TEXT PRIMARY KEY NOT NULL,
    project_id TEXT REFERENCES projects(id) ON DELETE RESTRICT,
    title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 200),
    description TEXT NOT NULL,
    search_title TEXT NOT NULL,
    search_description TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('todo','in_progress','done')),
    priority TEXT NOT NULL CHECK(priority IN ('none','low','medium','high')),
    due_date TEXT,
    completed_at TEXT,
    revision INTEGER NOT NULL CHECK(revision > 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK((status = 'done') = (completed_at IS NOT NULL))
);
CREATE TABLE entries (
    id TEXT PRIMARY KEY NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('note','bookmark')),
    project_id TEXT REFERENCES projects(id) ON DELETE RESTRICT,
    title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 200),
    body TEXT NOT NULL,
    url TEXT,
    search_title TEXT NOT NULL,
    search_body TEXT NOT NULL,
    search_url TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision > 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK((kind = 'bookmark') = (url IS NOT NULL))
);
CREATE TABLE tags (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 64),
    normalized_name TEXT NOT NULL UNIQUE,
    revision INTEGER NOT NULL CHECK(revision > 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE entry_tags (
    entry_id TEXT NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    tag_id TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (entry_id, tag_id)
);
CREATE TABLE attachments (
    id TEXT PRIMARY KEY NOT NULL,
    entry_id TEXT NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    media_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK(size_bytes >= 0),
    sha256 TEXT NOT NULL CHECK(length(sha256) = 64),
    created_at TEXT NOT NULL
);
CREATE TABLE settings (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    timezone TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision > 0)
);
CREATE INDEX task_project_status_date ON tasks(project_id, status, due_date);
CREATE INDEX task_status_date ON tasks(status, due_date);
CREATE INDEX entry_kind_project_updated ON entries(kind, project_id, updated_at);
CREATE INDEX tag_entries ON entry_tags(tag_id, entry_id);
CREATE INDEX attachment_entries ON attachments(entry_id);
