"""Versioned, thread-safe state store.

Contexts: keyed by (scope, context_id) -> {version, payload, stored_at}. A push is applied
only if its version is strictly greater than what we hold (same/lower version -> 409
stale_version, the stored context is untouched). Replacement is a single dict assignment
under a lock, so readers never see a half-updated context.

Also holds runtime state the engine needs: sent suppression keys, conversations,
opt-outs, and per-merchant auto-reply counters. Optional SQLite write-through lets the
process survive a restart mid-test; /v1/teardown wipes everything.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

SCOPES = ("category", "merchant", "customer", "trigger")


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Store:
    def __init__(self, sqlite_path: str = ""):
        self._lock = threading.RLock()
        self.started = time.time()
        self.contexts: dict[tuple[str, str], dict[str, Any]] = {}
        self.sent_suppression: set[str] = set()
        self.conversations: dict[str, dict[str, Any]] = {}
        self.opted_out_merchants: set[str] = set()
        self.opted_out_customers: set[str] = set()
        self.merchant_auto_replies: dict[str, dict[str, Any]] = {}
        self.merchant_last_sent: dict[str, float] = {}
        self._db: Optional[sqlite3.Connection] = None
        if sqlite_path:
            self._db = sqlite3.connect(sqlite_path, check_same_thread=False)
            self._db.execute("CREATE TABLE IF NOT EXISTS ctx (scope TEXT, cid TEXT, version INTEGER, payload TEXT, "
                             "stored_at TEXT, PRIMARY KEY (scope, cid))")
            self._db.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)")
            self._db.commit()
            self._load()

    # ------------------------------------------------------------------ persistence
    def _load(self) -> None:
        assert self._db is not None
        for scope, cid, version, payload, stored_at in self._db.execute("SELECT scope, cid, version, payload, stored_at FROM ctx"):
            self.contexts[(scope, cid)] = {"version": version, "payload": json.loads(payload), "stored_at": stored_at}
        row = self._db.execute("SELECT v FROM kv WHERE k='runtime'").fetchone()
        if row:
            rt = json.loads(row[0])
            self.sent_suppression = set(rt.get("sent_suppression", []))
            self.conversations = rt.get("conversations", {})
            self.opted_out_merchants = set(rt.get("opted_out_merchants", []))
            self.opted_out_customers = set(rt.get("opted_out_customers", []))

    def persist_runtime(self) -> None:
        if not self._db:
            return
        with self._lock:
            rt = {"sent_suppression": sorted(self.sent_suppression), "conversations": self.conversations,
                  "opted_out_merchants": sorted(self.opted_out_merchants),
                  "opted_out_customers": sorted(self.opted_out_customers)}
            self._db.execute("INSERT OR REPLACE INTO kv (k, v) VALUES ('runtime', ?)", (json.dumps(rt, default=str),))
            self._db.commit()

    # ------------------------------------------------------------------ contexts
    def put(self, scope: str, cid: str, version: int, payload: dict) -> tuple[bool, Optional[int], str]:
        """Returns (accepted, current_version_if_rejected, stored_at)."""
        with self._lock:
            cur = self.contexts.get((scope, cid))
            if cur is not None and cur["version"] >= version:
                return False, cur["version"], cur["stored_at"]
            stored_at = utcnow_iso()
            self.contexts[(scope, cid)] = {"version": version, "payload": payload, "stored_at": stored_at}
            if self._db:
                self._db.execute("INSERT OR REPLACE INTO ctx VALUES (?,?,?,?,?)",
                                 (scope, cid, version, json.dumps(payload, ensure_ascii=False), stored_at))
                self._db.commit()
            return True, None, stored_at

    def get(self, scope: str, cid: Optional[str]) -> Optional[dict]:
        if not cid:
            return None
        with self._lock:
            rec = self.contexts.get((scope, cid))
            return rec["payload"] if rec else None

    def version(self, scope: str, cid: Optional[str]) -> Optional[int]:
        with self._lock:
            rec = self.contexts.get((scope, cid or ""))
            return rec["version"] if rec else None

    def counts(self) -> dict[str, int]:
        out = {s: 0 for s in SCOPES}
        with self._lock:
            for scope, _ in self.contexts:
                out[scope] = out.get(scope, 0) + 1
        return out

    # ------------------------------------------------------------------ teardown
    def wipe(self) -> None:
        with self._lock:
            self.contexts.clear()
            self.sent_suppression.clear()
            self.conversations.clear()
            self.opted_out_merchants.clear()
            self.opted_out_customers.clear()
            self.merchant_auto_replies.clear()
            self.merchant_last_sent.clear()
            if self._db:
                self._db.execute("DELETE FROM ctx")
                self._db.execute("DELETE FROM kv")
                self._db.commit()

    @property
    def lock(self) -> threading.RLock:
        return self._lock
