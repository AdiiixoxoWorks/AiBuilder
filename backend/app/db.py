"""SQLite persistence with small, explicit migrations."""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterable

from .util import dumps, now_iso

MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            mode TEXT NOT NULL DEFAULT 'creative',
            footprint_w INTEGER NOT NULL DEFAULT 9,
            footprint_d INTEGER NOT NULL DEFAULT 9,
            height INTEGER NOT NULL DEFAULT 6,
            style TEXT NOT NULL DEFAULT '',
            palette_pref TEXT NOT NULL DEFAULT '',
            complexity TEXT NOT NULL DEFAULT 'balanced',
            material_restrictions TEXT NOT NULL DEFAULT '',
            protected_structures TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            current_plan_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS project_images (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            filename TEXT NOT NULL,
            content_type TEXT NOT NULL,
            path TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            width INTEGER,
            height INTEGER,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS plans (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            status TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            data_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            plan_id TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'build',
            status TEXT NOT NULL,
            data_json TEXT NOT NULL,
            started_at TEXT NOT NULL,
            ended_at TEXT,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS checkpoints (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            job_id TEXT NOT NULL,
            screenshot_id TEXT,
            created_at TEXT NOT NULL,
            data_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS approvals (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            job_id TEXT,
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            data_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            decided_at TEXT
        );
        CREATE TABLE IF NOT EXISTS suggestions (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            dedupe_key TEXT NOT NULL,
            status TEXT NOT NULL,
            data_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS chat_messages (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            data_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS activity_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id TEXT,
            job_id TEXT,
            ts TEXT NOT NULL,
            level TEXT NOT NULL DEFAULT 'info',
            category TEXT NOT NULL DEFAULT 'system',
            message TEXT NOT NULL,
            data_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE TABLE IF NOT EXISTS screenshots (
            id TEXT PRIMARY KEY,
            project_id TEXT,
            job_id TEXT,
            path TEXT NOT NULL,
            width INTEGER,
            height INTEGER,
            captured_at TEXT NOT NULL,
            backend TEXT NOT NULL DEFAULT 'macos',
            sha256 TEXT,
            meta_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE TABLE IF NOT EXISTS inventory_observations (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            source TEXT NOT NULL,
            data_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            token_hash TEXT NOT NULL UNIQUE,
            csrf_token TEXT NOT NULL,
            device_name TEXT NOT NULL DEFAULT 'browser',
            created_at TEXT NOT NULL,
            last_seen TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_logs_project ON activity_logs(project_id, id);
        CREATE INDEX IF NOT EXISTS idx_jobs_project ON jobs(project_id, started_at);
        CREATE INDEX IF NOT EXISTS idx_checkpoints_job ON checkpoints(job_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_screenshots_project ON screenshots(project_id, captured_at);
        """,
    ),
    (
        2,
        """
        CREATE TABLE IF NOT EXISTS blueprints (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            version INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'validated',
            data_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS terrain_surveys (
            project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
            data_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_blueprints_project ON blueprints(project_id, version);
        """,
    ),
    (
        3,
        """
        CREATE TABLE IF NOT EXISTS material_checklist_progress (
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            material_id TEXT NOT NULL,
            gathered INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (project_id, material_id)
        );
        """,
    ),
]


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self.migrate()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def migrate(self) -> None:
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            applied = {
                row["version"]
                for row in self._conn.execute("SELECT version FROM schema_migrations").fetchall()
            }
            for version, sql in MIGRATIONS:
                if version in applied:
                    continue
                with self._conn:
                    self._conn.executescript(sql)
                    self._conn.execute(
                        "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                        (version, now_iso()),
                    )

    # ---- low-level helpers -------------------------------------------------
    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            with self._conn:
                return self._conn.execute(sql, tuple(params))

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(sql, tuple(params)).fetchall()
            return [dict(r) for r in rows]

    def query_one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    # ---- projects ----------------------------------------------------------
    def create_project(self, row: dict[str, Any]) -> None:
        cols = ", ".join(row.keys())
        marks = ", ".join("?" for _ in row)
        self.execute(f"INSERT INTO projects ({cols}) VALUES ({marks})", row.values())

    def update_project(self, project_id: str, fields: dict[str, Any]) -> None:
        if not fields:
            return
        fields = {**fields, "updated_at": now_iso()}
        assignments = ", ".join(f"{k} = ?" for k in fields)
        self.execute(
            f"UPDATE projects SET {assignments} WHERE id = ?", [*fields.values(), project_id]
        )

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        return self.query_one("SELECT * FROM projects WHERE id = ?", (project_id,))

    def list_projects(self) -> list[dict[str, Any]]:
        return self.query("SELECT * FROM projects ORDER BY updated_at DESC")

    def delete_project(self, project_id: str) -> None:
        self.execute("DELETE FROM projects WHERE id = ?", (project_id,))

    # ---- images ------------------------------------------------------------
    def add_project_image(self, row: dict[str, Any]) -> None:
        cols = ", ".join(row.keys())
        marks = ", ".join("?" for _ in row)
        self.execute(f"INSERT INTO project_images ({cols}) VALUES ({marks})", row.values())

    def list_project_images(self, project_id: str) -> list[dict[str, Any]]:
        return self.query(
            "SELECT * FROM project_images WHERE project_id = ? ORDER BY created_at", (project_id,)
        )

    def get_project_image(self, image_id: str) -> dict[str, Any] | None:
        return self.query_one("SELECT * FROM project_images WHERE id = ?", (image_id,))

    def delete_project_image(self, image_id: str) -> None:
        self.execute("DELETE FROM project_images WHERE id = ?", (image_id,))

    def count_project_images(self, project_id: str) -> int:
        row = self.query_one(
            "SELECT COUNT(*) AS n FROM project_images WHERE project_id = ?", (project_id,)
        )
        return int(row["n"]) if row else 0

    # ---- plans -------------------------------------------------------------
    def save_plan(self, plan: dict[str, Any]) -> None:
        now = now_iso()
        existing = self.get_plan(plan["id"])
        if existing:
            self.execute(
                "UPDATE plans SET status = ?, version = ?, data_json = ?, updated_at = ? WHERE id = ?",
                (plan["status"], plan.get("version", existing["version"] + 1), dumps(plan), now, plan["id"]),
            )
        else:
            self.execute(
                "INSERT INTO plans (id, project_id, status, version, data_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (plan["id"], plan["project_id"], plan["status"], plan.get("version", 1), dumps(plan), now, now),
            )
        self.update_project(plan["project_id"], {"current_plan_id": plan["id"]})

    def get_plan(self, plan_id: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM plans WHERE id = ?", (plan_id,))
        return self._plan_row(row) if row else None

    def get_project_plan(self, project_id: str) -> dict[str, Any] | None:
        project = self.get_project(project_id)
        if not project or not project.get("current_plan_id"):
            return None
        return self.get_plan(project["current_plan_id"])

    def list_plans(self, project_id: str | None = None) -> list[dict[str, Any]]:
        if project_id:
            rows = self.query("SELECT * FROM plans WHERE project_id = ? ORDER BY updated_at DESC", (project_id,))
        else:
            rows = self.query("SELECT * FROM plans ORDER BY updated_at DESC")
        return [self._plan_row(r) for r in rows]

    @staticmethod
    def _plan_row(row: dict[str, Any]) -> dict[str, Any]:
        from .util import loads

        data = loads(row["data_json"], {})
        data["id"] = row["id"]
        data["project_id"] = row["project_id"]
        data["status"] = row["status"]
        data["version"] = row["version"]
        data["created_at"] = row["created_at"]
        data["updated_at"] = row["updated_at"]
        return data

    # ---- jobs --------------------------------------------------------------
    def save_job(self, job: dict[str, Any]) -> None:
        now = now_iso()
        existing = self.get_job(job["id"])
        if existing:
            self.execute(
                "UPDATE jobs SET kind = ?, status = ?, data_json = ?, ended_at = ?, updated_at = ? WHERE id = ?",
                (
                    job.get("kind", "build"),
                    job["status"],
                    dumps(job),
                    job.get("ended_at"),
                    now,
                    job["id"],
                ),
            )
        else:
            self.execute(
                "INSERT INTO jobs (id, project_id, plan_id, kind, status, data_json, started_at, ended_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    job["id"],
                    job["project_id"],
                    job["plan_id"],
                    job.get("kind", "build"),
                    job["status"],
                    dumps(job),
                    job.get("started_at", now),
                    job.get("ended_at"),
                    now,
                ),
            )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM jobs WHERE id = ?", (job_id,))
        return self._job_row(row) if row else None

    def list_jobs(self, project_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if project_id:
            rows = self.query(
                "SELECT * FROM jobs WHERE project_id = ? ORDER BY started_at DESC LIMIT ?",
                (project_id, limit),
            )
        else:
            rows = self.query("SELECT * FROM jobs ORDER BY started_at DESC LIMIT ?", (limit,))
        return [self._job_row(r) for r in rows]

    def active_job(self) -> dict[str, Any] | None:
        row = self.query_one(
            "SELECT * FROM jobs WHERE status IN ('running','paused','waiting_approval') ORDER BY started_at DESC LIMIT 1"
        )
        return self._job_row(row) if row else None

    @staticmethod
    def _job_row(row: dict[str, Any]) -> dict[str, Any]:
        from .util import loads

        data = loads(row["data_json"], {})
        for key in ("id", "project_id", "plan_id", "kind", "status", "started_at", "ended_at", "updated_at"):
            data[key] = row[key]
        return data

    # ---- checkpoints -------------------------------------------------------
    def add_checkpoint(self, checkpoint: dict[str, Any]) -> None:
        self.execute(
            "INSERT INTO checkpoints (id, project_id, job_id, screenshot_id, created_at, data_json) VALUES (?, ?, ?, ?, ?, ?)",
            (
                checkpoint["id"],
                checkpoint["project_id"],
                checkpoint["job_id"],
                checkpoint.get("screenshot_id"),
                checkpoint.get("timestamp", now_iso()),
                dumps(checkpoint),
            ),
        )

    def list_checkpoints(
        self, project_id: str | None = None, job_id: str | None = None, limit: int = 25
    ) -> list[dict[str, Any]]:
        if job_id:
            rows = self.query(
                "SELECT * FROM checkpoints WHERE job_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (job_id, limit),
            )
        elif project_id:
            rows = self.query(
                "SELECT * FROM checkpoints WHERE project_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (project_id, limit),
            )
        else:
            rows = self.query("SELECT * FROM checkpoints ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,))
        return [self._checkpoint_row(r) for r in rows]

    def latest_checkpoint(self, job_id: str | None = None, project_id: str | None = None) -> dict[str, Any] | None:
        rows = self.list_checkpoints(project_id=project_id, job_id=job_id, limit=1)
        return rows[0] if rows else None

    @staticmethod
    def _checkpoint_row(row: dict[str, Any]) -> dict[str, Any]:
        from .util import loads

        data = loads(row["data_json"], {})
        data.setdefault("id", row["id"])
        data.setdefault("timestamp", row["created_at"])
        data.setdefault("screenshot_id", row["screenshot_id"])
        return data

    # ---- approvals ---------------------------------------------------------
    def save_approval(self, approval: dict[str, Any]) -> None:
        existing = self.get_approval(approval["id"])
        if existing:
            self.execute(
                "UPDATE approvals SET status = ?, data_json = ?, decided_at = ? WHERE id = ?",
                (approval["status"], dumps(approval), approval.get("decided_at"), approval["id"]),
            )
        else:
            self.execute(
                "INSERT INTO approvals (id, project_id, job_id, kind, status, data_json, created_at, decided_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    approval["id"],
                    approval["project_id"],
                    approval.get("job_id"),
                    approval["kind"],
                    approval["status"],
                    dumps(approval),
                    approval["created_at"],
                    approval.get("decided_at"),
                ),
            )

    def get_approval(self, approval_id: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM approvals WHERE id = ?", (approval_id,))
        return self._approval_row(row) if row else None

    def list_approvals(
        self, project_id: str | None = None, status: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        clauses, params = [], []
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.query(
            f"SELECT * FROM approvals {where} ORDER BY created_at DESC LIMIT ?", [*params, limit]
        )
        return [self._approval_row(r) for r in rows]

    @staticmethod
    def _approval_row(row: dict[str, Any]) -> dict[str, Any]:
        from .util import loads

        data = loads(row["data_json"], {})
        for key in ("id", "project_id", "job_id", "kind", "status", "created_at", "decided_at"):
            data[key] = row[key]
        return data

    # ---- suggestions -------------------------------------------------------
    def save_suggestion(self, s: dict[str, Any]) -> None:
        existing = self.get_suggestion(s["id"])
        if existing:
            self.execute(
                "UPDATE suggestions SET status = ?, data_json = ?, updated_at = ? WHERE id = ?",
                (s["status"], dumps(s), now_iso(), s["id"]),
            )
        else:
            self.execute(
                "INSERT INTO suggestions (id, project_id, dedupe_key, status, data_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (s["id"], s["project_id"], s["dedupe_key"], s["status"], dumps(s), s["created_at"], s["updated_at"]),
            )

    def get_suggestion(self, suggestion_id: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM suggestions WHERE id = ?", (suggestion_id,))
        return self._suggestion_row(row) if row else None

    def list_suggestions(self, project_id: str, limit: int = 30) -> list[dict[str, Any]]:
        rows = self.query(
            "SELECT * FROM suggestions WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (project_id, limit),
        )
        return [self._suggestion_row(r) for r in rows]

    @staticmethod
    def _suggestion_row(row: dict[str, Any]) -> dict[str, Any]:
        from .util import loads

        data = loads(row["data_json"], {})
        for key in ("id", "project_id", "dedupe_key", "status", "created_at", "updated_at"):
            data[key] = row[key]
        return data

    # ---- chat --------------------------------------------------------------
    def add_chat(self, project_id: str, role: str, content: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
        from .util import new_id

        message = {
            "id": new_id("msg"),
            "project_id": project_id,
            "role": role,
            "content": content,
            "meta": meta or {},
            "created_at": now_iso(),
        }
        self.execute(
            "INSERT INTO chat_messages (id, project_id, role, content, data_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (message["id"], project_id, role, content, dumps(meta or {}), message["created_at"]),
        )
        return message

    def list_chat(self, project_id: str, limit: int = 200) -> list[dict[str, Any]]:
        from .util import loads

        rows = self.query(
            "SELECT * FROM chat_messages WHERE project_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (project_id, limit),
        )
        out = []
        for row in reversed(rows):
            out.append(
                {
                    "id": row["id"],
                    "project_id": row["project_id"],
                    "role": row["role"],
                    "content": row["content"],
                    "meta": loads(row["data_json"], {}),
                    "created_at": row["created_at"],
                }
            )
        return out

    # ---- logs --------------------------------------------------------------
    def add_log(self, entry: dict[str, Any]) -> None:
        self.execute(
            "INSERT INTO activity_logs (project_id, job_id, ts, level, category, message, data_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                entry.get("project_id"),
                entry.get("job_id"),
                entry["ts"],
                entry.get("level", "info"),
                entry.get("category", "system"),
                entry["message"],
                dumps(entry.get("data") or {}),
            ),
        )

    def list_logs(
        self,
        project_id: str | None = None,
        limit: int = 200,
        level: str | None = None,
        category: str | None = None,
        after_id: int | None = None,
    ) -> list[dict[str, Any]]:
        from .util import loads

        clauses, params = [], []
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if level:
            clauses.append("level = ?")
            params.append(level)
        if category:
            clauses.append("category = ?")
            params.append(category)
        if after_id is not None:
            clauses.append("id > ?")
            params.append(after_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.query(
            f"SELECT * FROM activity_logs {where} ORDER BY id DESC LIMIT ?", [*params, limit]
        )
        rows.reverse()
        return [
            {
                "id": r["id"],
                "project_id": r["project_id"],
                "job_id": r["job_id"],
                "ts": r["ts"],
                "level": r["level"],
                "category": r["category"],
                "message": r["message"],
                "data": loads(r["data_json"], {}),
            }
            for r in rows
        ]

    def clear_logs(self, project_id: str | None = None) -> None:
        if project_id:
            self.execute("DELETE FROM activity_logs WHERE project_id = ?", (project_id,))
        else:
            self.execute("DELETE FROM activity_logs")

    # ---- screenshots -------------------------------------------------------
    def add_screenshot(self, row: dict[str, Any]) -> None:
        self.execute(
            "INSERT INTO screenshots (id, project_id, job_id, path, width, height, captured_at, backend, sha256, meta_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                row["id"],
                row.get("project_id"),
                row.get("job_id"),
                row["path"],
                row.get("width"),
                row.get("height"),
                row["captured_at"],
                row.get("backend", "macos"),
                row.get("sha256"),
                dumps(row.get("meta") or {}),
            ),
        )

    def get_screenshot(self, screenshot_id: str) -> dict[str, Any] | None:
        from .util import loads

        row = self.query_one("SELECT * FROM screenshots WHERE id = ?", (screenshot_id,))
        if not row:
            return None
        return {
            **{k: row[k] for k in ("id", "project_id", "job_id", "path", "width", "height", "captured_at", "backend", "sha256")},
            "meta": loads(row["meta_json"], {}),
        }

    def latest_screenshot(self, project_id: str | None = None) -> dict[str, Any] | None:
        if project_id:
            row = self.query_one(
                "SELECT id FROM screenshots WHERE project_id = ? ORDER BY captured_at DESC, rowid DESC LIMIT 1",
                (project_id,),
            )
        else:
            row = self.query_one("SELECT id FROM screenshots ORDER BY captured_at DESC, rowid DESC LIMIT 1")
        return self.get_screenshot(row["id"]) if row else None

    def list_screenshots(self, project_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if project_id:
            rows = self.query(
                "SELECT id FROM screenshots WHERE project_id = ? ORDER BY captured_at DESC, rowid DESC LIMIT ?",
                (project_id, limit),
            )
        else:
            rows = self.query("SELECT id FROM screenshots ORDER BY captured_at DESC, rowid DESC LIMIT ?", (limit,))
        return [s for r in rows if (s := self.get_screenshot(r["id"]))]

    def prune_screenshots(self, project_id: str | None, keep: int) -> list[str]:
        """Return paths that were removed from the index and can be deleted on disk."""
        if project_id:
            rows = self.query(
                "SELECT id, path FROM screenshots WHERE project_id = ? ORDER BY captured_at DESC, rowid DESC",
                (project_id,),
            )
        else:
            rows = self.query("SELECT id, path FROM screenshots ORDER BY captured_at DESC, rowid DESC")
        stale = rows[keep:]
        for row in stale:
            self.execute("DELETE FROM screenshots WHERE id = ?", (row["id"],))
        return [row["path"] for row in stale]

    # ---- observations ------------------------------------------------------
    def add_inventory_observation(self, project_id: str, source: str, data: dict[str, Any]) -> dict[str, Any]:
        from .util import new_id

        obs = {"id": new_id("inv"), "project_id": project_id, "source": source, "data": data, "created_at": now_iso()}
        self.execute(
            "INSERT INTO inventory_observations (id, project_id, source, data_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (obs["id"], project_id, source, dumps(data), obs["created_at"]),
        )
        return obs

    def latest_inventory_observation(self, project_id: str) -> dict[str, Any] | None:
        from .util import loads

        row = self.query_one(
            "SELECT * FROM inventory_observations WHERE project_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (project_id,),
        )
        if not row:
            return None
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "source": row["source"],
            "data": loads(row["data_json"], {}),
            "created_at": row["created_at"],
        }

    # ---- blueprints --------------------------------------------------------
    def next_blueprint_version(self, project_id: str) -> int:
        row = self.query_one("SELECT MAX(version) AS v FROM blueprints WHERE project_id = ?", (project_id,))
        return int(row["v"] or 0) + 1 if row else 1

    def save_blueprint(self, blueprint: dict[str, Any]) -> None:
        from .util import loads

        existing = self.get_blueprint(blueprint["blueprint_id"])
        now = now_iso()
        if existing:
            self.execute(
                "UPDATE blueprints SET version = ?, status = ?, data_json = ?, updated_at = ? WHERE id = ?",
                (
                    int(blueprint.get("version", existing.get("version", 1))),
                    blueprint.get("status", "validated"),
                    dumps(blueprint),
                    now,
                    blueprint["blueprint_id"],
                ),
            )
            return
        self.execute(
            "INSERT INTO blueprints (id, project_id, version, status, data_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                blueprint["blueprint_id"],
                blueprint["project_id"],
                int(blueprint.get("version", 1)),
                blueprint.get("status", "validated"),
                dumps(blueprint),
                blueprint.get("created_at", now),
                now,
            ),
        )
        _ = loads

    def get_blueprint(self, blueprint_id: str) -> dict[str, Any] | None:
        from .util import loads

        row = self.query_one("SELECT * FROM blueprints WHERE id = ?", (blueprint_id,))
        if not row:
            return None
        data = loads(row["data_json"], {})
        data["blueprint_id"] = row["id"]
        data["project_id"] = row["project_id"]
        data["version"] = row["version"]
        data["status"] = row["status"]
        data.setdefault("created_at", row["created_at"])
        data.setdefault("modified_at", row["updated_at"])
        return data

    def get_latest_blueprint(self, project_id: str) -> dict[str, Any] | None:
        row = self.query_one(
            "SELECT id FROM blueprints WHERE project_id = ? ORDER BY version DESC, updated_at DESC LIMIT 1",
            (project_id,),
        )
        return self.get_blueprint(row["id"]) if row else None

    def list_blueprints(self, project_id: str, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.query(
            "SELECT id FROM blueprints WHERE project_id = ? ORDER BY version DESC, updated_at DESC LIMIT ?",
            (project_id, limit),
        )
        return [bp for r in rows if (bp := self.get_blueprint(r["id"]))]

    def list_blueprint_summaries(self, project_id: str, limit: int = 30) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for bp in self.list_blueprints(project_id, limit=limit):
            out.append(
                {
                    "blueprint_id": bp["blueprint_id"],
                    "version": bp["version"],
                    "status": bp.get("status", "validated"),
                    "construction_mode": bp.get("construction_mode", "exact"),
                    "dimensions": bp.get("dimensions"),
                    "block_count": bp.get("block_count", 0),
                    "design_hash": bp.get("design_hash"),
                    "created_at": bp.get("created_at"),
                    "modified_at": bp.get("modified_at"),
                    "approved_at": bp.get("approved_at"),
                }
            )
        return out

    # ---- terrain surveys ---------------------------------------------------
    def get_terrain_survey(self, project_id: str) -> dict[str, Any] | None:
        from .util import loads

        row = self.query_one("SELECT * FROM terrain_surveys WHERE project_id = ?", (project_id,))
        if not row:
            return None
        data = loads(row["data_json"], {})
        data["project_id"] = project_id
        data["updated_at"] = row["updated_at"]
        return data

    def save_terrain_survey(self, project_id: str, data: dict[str, Any]) -> dict[str, Any]:
        now = now_iso()
        stored = {**data, "project_id": project_id, "updated_at": now}
        self.execute(
            "INSERT INTO terrain_surveys (project_id, data_json, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(project_id) DO UPDATE SET data_json = excluded.data_json, updated_at = excluded.updated_at",
            (project_id, dumps(stored), now),
        )
        return stored

    # ---- material checklist progress ---------------------------------------
    def get_checklist_progress(self, project_id: str) -> dict[str, int]:
        rows = self.query(
            "SELECT material_id, gathered FROM material_checklist_progress WHERE project_id = ?",
            (project_id,),
        )
        return {str(r["material_id"]): int(r["gathered"] or 0) for r in rows}

    def set_checklist_progress(self, project_id: str, material_id: str, gathered: int) -> None:
        now = now_iso()
        if int(gathered) <= 0:
            self.execute(
                "DELETE FROM material_checklist_progress WHERE project_id = ? AND material_id = ?",
                (project_id, material_id),
            )
            return
        self.execute(
            "INSERT INTO material_checklist_progress (project_id, material_id, gathered, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(project_id, material_id) DO UPDATE SET gathered = excluded.gathered, updated_at = excluded.updated_at",
            (project_id, material_id, int(gathered), now),
        )

    def reset_checklist_progress(self, project_id: str) -> None:
        self.execute("DELETE FROM material_checklist_progress WHERE project_id = ?", (project_id,))

    def prune_checklist_progress(self, project_id: str, required_by_material: dict[str, int]) -> None:
        """Drop progress for removed materials and clamp counts above the new requirement."""
        rows = self.query(
            "SELECT material_id, gathered FROM material_checklist_progress WHERE project_id = ?",
            (project_id,),
        )
        for row in rows:
            mid = str(row["material_id"])
            if mid not in required_by_material:
                self.execute(
                    "DELETE FROM material_checklist_progress WHERE project_id = ? AND material_id = ?",
                    (project_id, mid),
                )
                continue
            required = int(required_by_material[mid])
            if int(row["gathered"] or 0) > required:
                self.set_checklist_progress(project_id, mid, required)

    # ---- settings ----------------------------------------------------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        from .util import loads

        row = self.query_one("SELECT value_json FROM settings WHERE key = ?", (key,))
        return loads(row["value_json"], default) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        now = now_iso()
        self.execute(
            "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at",
            (key, dumps(value), now),
        )

    def all_settings(self) -> dict[str, Any]:
        from .util import loads

        return {r["key"]: loads(r["value_json"], None) for r in self.query("SELECT key, value_json FROM settings")}

    # ---- sessions ----------------------------------------------------------
    def create_session(self, row: dict[str, Any]) -> None:
        cols = ", ".join(row.keys())
        marks = ", ".join("?" for _ in row)
        self.execute(f"INSERT INTO sessions ({cols}) VALUES ({marks})", row.values())

    def find_session_by_hash(self, token_hash: str) -> dict[str, Any] | None:
        return self.query_one("SELECT * FROM sessions WHERE token_hash = ?", (token_hash,))

    def touch_session(self, session_id: str) -> None:
        self.execute("UPDATE sessions SET last_seen = ? WHERE id = ?", (now_iso(), session_id))

    def delete_session(self, session_id: str) -> None:
        self.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    def delete_expired_sessions(self, now: str) -> None:
        self.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))

    def delete_all_sessions(self) -> None:
        self.execute("DELETE FROM sessions")
