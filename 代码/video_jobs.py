"""Studio 和 /v1/videos 共用的 SQLite 任务队列。调用方持有同一把锁。"""

from __future__ import annotations

from dataclasses import dataclass
import json
import sqlite3
import time


FINISHED_JOB_STATES = {"completed", "failed", "cancelled"}


class RenderCancelled(Exception):
    pass


@dataclass
class RenderJob:
    job_id: str
    fingerprint: str
    request: dict
    video: dict | None = None
    state: str = "queued"
    result: dict | None = None
    error: str | None = None
    completed_at: int | None = None
    error_code: str | None = None
    started_at: float | None = None
    finished_at: float | None = None

    @property
    def owned_uploads(self) -> list[str]:
        uploads = self.request.get("owned_uploads")
        if uploads is not None:
            return uploads
        legacy = self.request.get("owned_upload")
        return [legacy] if legacy else []

    def check_cancellation(self) -> None:
        if self.state == "cancelling":
            raise RenderCancelled()

    def snapshot(self) -> dict:
        payload = {"ok": True, "job_id": self.job_id, "state": self.state}
        frames = self.request.get("payload", {}).get("frames")
        if frames is not None:
            payload["target_seconds"] = frames / 24
        end = self.finished_at if self.state in FINISHED_JOB_STATES else time.time()
        if self.started_at is not None and end is not None:
            payload["elapsed_seconds"] = max(0, end - self.started_at)
        if self.result is not None:
            payload["result"] = self.result
        if self.error is not None:
            payload["error"] = self.error
        return payload


class VideoJobs:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                id TEXT UNIQUE NOT NULL,
                state TEXT NOT NULL,
                api INTEGER NOT NULL,
                removed INTEGER NOT NULL DEFAULT 0,
                source_id TEXT,
                body TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS jobs_state ON jobs(state, seq);
            CREATE INDEX IF NOT EXISTS jobs_list ON jobs(api, removed, seq);
            CREATE INDEX IF NOT EXISTS jobs_source ON jobs(source_id, state);
            CREATE INDEX IF NOT EXISTS jobs_studio_state ON jobs(api, state, seq) WHERE removed=0;
        """)

    def restart(self) -> list[RenderJob]:
        interrupted = [self.decode(row) for row in self.db.execute(
            "SELECT body FROM jobs WHERE state IN ('loading', 'generating', 'cancelling')"
        )]
        for job in interrupted:
            if job.state == "cancelling" and job.error_code != "server_restarted":
                job.state = "cancelled"
                job.error_code = "cancelled"
            else:
                job.state = "failed"
                job.error_code = "server_restarted"
                job.error = "Studio 在生成期间退出，请重新提交这条任务。"
            # 重启只知道何时发现任务中断，无法确定任务实际停止的时间。
            job.completed_at = int(time.time())
            self.save(job)
        return interrupted

    @staticmethod
    def decode(row) -> RenderJob | None:
        return RenderJob(**json.loads(row["body"])) if row else None

    @staticmethod
    def encode(job: RenderJob) -> str:
        return json.dumps(vars(job), ensure_ascii=False)

    def get(self, job_id: str, *, api: bool | None = False, removed=False) -> RenderJob | None:
        filters = ["id=?"]
        params: list[object] = [job_id]
        if api is not None:
            filters.append("api=?")
            params.append(int(api))
        if not removed:
            filters.append("removed=0")
        row = self.db.execute(
            f"SELECT body FROM jobs WHERE {' AND '.join(filters)}",
            params,
        ).fetchone()
        return self.decode(row)

    def next(self) -> RenderJob | None:
        return self.decode(self.db.execute(
            "SELECT body FROM jobs WHERE state='queued' ORDER BY seq LIMIT 1"
        ).fetchone())

    def pending(self) -> int:
        return self.db.execute(
            "SELECT count(*) FROM jobs WHERE state IN ('queued', 'loading', 'generating', 'cancelling')"
        ).fetchone()[0]

    def insert(self, job: RenderJob) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO jobs(id, state, api, source_id, body) VALUES (?, ?, ?, ?, ?)",
                (job.job_id, job.state, job.video is not None, job.request.get("source_id"), self.encode(job)),
            )

    def save(self, job: RenderJob) -> None:
        if job.state in FINISHED_JOB_STATES and job.completed_at is None:
            job.finished_at = time.time()
            job.completed_at = int(job.finished_at)
        with self.db:
            self.db.execute("UPDATE jobs SET state=?, body=? WHERE id=?",
                            (job.state, self.encode(job), job.job_id))

    def list(self, limit: int, order: str, after: str | None) -> tuple[list[RenderJob], bool]:
        cursor = 0 if order == "asc" else 2**63 - 1
        if after is not None:
            row = self.db.execute("SELECT seq FROM jobs WHERE id=? AND api=1", (after,)).fetchone()
            if row is None:
                raise ValueError("找不到 after 指定的视频任务。")
            cursor = row[0]
        comparison, direction = (">", "ASC") if order == "asc" else ("<", "DESC")
        rows = self.db.execute(
            f"SELECT body FROM jobs WHERE api=1 AND removed=0 AND seq {comparison} ? ORDER BY seq {direction} LIMIT ?",
            (cursor, limit + 1),
        ).fetchall()
        return [self.decode(row) for row in rows[:limit]], len(rows) > limit

    def source_in_use(self, job_id: str) -> bool:
        return self.db.execute(
            "SELECT 1 FROM jobs WHERE source_id=? AND state IN ('queued', 'loading', 'generating', 'cancelling') LIMIT 1",
            (job_id,),
        ).fetchone() is not None

    def list_studio(self, scope: str, order: str, limit: int, after: str | None,
                    mode: str, search: str) -> tuple[list[RenderJob], str | None]:
        states = {
            "active": ("queued", "loading", "generating", "cancelling"),
            "history": ("completed", "failed", "cancelled"),
            "works": ("completed",),
        }[scope]
        filters = ["removed=0", f"state IN ({','.join('?' for _ in states)})"]
        params = list(states)
        comparison, direction = (">", "ASC") if order == "asc" else ("<", "DESC")
        if after:
            row = self.db.execute("SELECT seq FROM jobs WHERE id=?", (after,)).fetchone()
            if row is None:
                raise ValueError("列表已变更，请返回第一页。")
            filters.append(f"seq {comparison} ?")
            params.append(row[0])
        if mode:
            filters.append("json_extract(body, '$.request.mode')=?")
            params.append(mode)
        if search:
            filters.append("(instr(lower(json_extract(body, '$.request.payload.prompt')), lower(?))>0 OR instr(id, lower(?))>0)")
            params.extend((search, search))
        rows = self.db.execute(
            f"SELECT body FROM jobs WHERE {' AND '.join(filters)} ORDER BY seq {direction} LIMIT ?",
            (*params, limit + 1),
        ).fetchall()
        jobs = [self.decode(row) for row in rows[:limit]]
        return jobs, jobs[-1].job_id if len(rows) > limit else None

    def latest_studio_work(self) -> str | None:
        row = self.db.execute(
            "SELECT id FROM jobs WHERE removed=0 AND state='completed' ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        return row[0] if row else None

    def remove(self, job_id: str) -> None:
        with self.db:
            self.db.execute("UPDATE jobs SET removed=1 WHERE id=?", (job_id,))
