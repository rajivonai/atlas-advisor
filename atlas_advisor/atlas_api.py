"""
MongoDB Atlas Admin API client — Digest authentication.

Credentials:
  ATLAS_PUBLIC_KEY   — Atlas API public key  (Organization > Access Manager > API Keys)
  ATLAS_PRIVATE_KEY  — Atlas API private key
  ATLAS_PROJECT_ID   — Atlas Project (Group) ID  (Project Settings > Project ID)

Minimum role required: Project Read Only + Data Access Read Only
"""
from __future__ import annotations

import time
from typing import Any

import requests
from requests.auth import HTTPDigestAuth

BASE_URL = "https://cloud.mongodb.com/api/atlas/v2"
_ACCEPT  = "application/vnd.atlas.2023-01-01+json"


class AtlasClient:
    def __init__(self, public_key: str, private_key: str, project_id: str) -> None:
        self.auth       = HTTPDigestAuth(public_key, private_key)
        self.project_id = project_id
        self._base      = f"{BASE_URL}/groups/{project_id}"

    def _get(self, path: str, params: dict | None = None) -> Any:
        url = self._base + path
        resp = requests.get(url, auth=self.auth,
                            headers={"Accept": _ACCEPT},
                            params=params, timeout=30)
        resp.raise_for_status()
        return resp.json()

    # ── Cluster / Process discovery ─────────────────────────────────────────
    def list_clusters(self) -> list[dict]:
        return self._get("/clusters").get("results", [])

    def list_processes(self) -> list[dict]:
        return self._get("/processes").get("results", [])

    def get_primary_process(self, cluster_name: str) -> str:
        """Return the host:port of the primary for a given cluster name."""
        procs = self.list_processes()
        # Processes are labeled with the cluster name prefix in hostname
        cluster_procs = [p for p in procs if cluster_name.lower() in p.get("hostname", "").lower()]
        if not cluster_procs:
            raise ValueError(
                f"No processes found for cluster '{cluster_name}'. "
                f"Available: {[p.get('hostname') for p in procs[:5]]}"
            )
        # Pick the one with typeName PRIMARY, fall back to first
        for p in cluster_procs:
            if p.get("typeName") in ("REPLICA_PRIMARY", "SHARD_MONGOS"):
                return f"{p['hostname']}:{p['port']}"
        return f"{cluster_procs[0]['hostname']}:{cluster_procs[0]['port']}"

    # ── Performance Advisor ──────────────────────────────────────────────────
    def get_suggested_indexes(
        self,
        process_id: str,
        lookback_hours: int = 24,
    ) -> dict:
        """
        Suggested indexes from the Atlas Performance Advisor.
        Returns: {suggestedIndexes: [...], shapes: [...]}
        """
        since_ms    = int((time.time() - lookback_hours * 3600) * 1000)
        duration_ms = lookback_hours * 3600 * 1000
        return self._get(
            f"/processes/{process_id}/performanceAdvisor/suggestedIndexes",
            params={"since": since_ms, "duration": duration_ms},
        )

    def get_slow_queries(
        self,
        process_id: str,
        lookback_hours: int = 24,
        n_logs: int = 100,
    ) -> dict:
        """Raw slow query log entries from the Performance Advisor."""
        since_ms    = int((time.time() - lookback_hours * 3600) * 1000)
        duration_ms = lookback_hours * 3600 * 1000
        return self._get(
            f"/processes/{process_id}/performanceAdvisor/slowQueryLogs",
            params={"since": since_ms, "duration": duration_ms, "nLogs": n_logs},
        )

    def get_namespaces(self, process_id: str, lookback_hours: int = 24) -> dict:
        """Namespaces that have slow queries."""
        since_ms    = int((time.time() - lookback_hours * 3600) * 1000)
        duration_ms = lookback_hours * 3600 * 1000
        return self._get(
            f"/processes/{process_id}/performanceAdvisor/namespaces",
            params={"since": since_ms, "duration": duration_ms},
        )

    # ── Metrics ──────────────────────────────────────────────────────────────
    def get_metrics(
        self,
        process_id: str,
        period: str = "PT1H",
        granularity: str = "PT5M",
    ) -> dict:
        """
        Key Atlas process metrics.
        period: ISO 8601 duration (PT1H, PT24H, P7D)
        granularity: PT1M, PT5M, PT1H, etc.
        """
        metrics = [
            "CONNECTIONS",
            "QUERY_TARGETING_SCANNED_OBJECTS_PER_RETURNED",  # efficiency ratio — key signal
            "QUERY_EXECUTOR_SCANNED",
            "QUERY_EXECUTOR_SCANNED_OBJECTS",
            "DOCUMENT_METRICS_RETURNED",
            "OPCOUNTERS_QUERY",
            "OPCOUNTERS_UPDATE",
            "OPCOUNTERS_INSERT",
            "OPCOUNTERS_DELETE",
            "PROCESS_NORMALIZED_CPU_USER",
            "MEMORY_RESIDENT",
            "CACHE_BYTES_READ_INTO",
            "CACHE_DIRTY_BYTES",
            "REPLICATION_LAG",
        ]
        return self._get(
            f"/processes/{process_id}/measurements",
            params={"granularity": granularity, "period": period, "m": metrics},
        )


def summarize_metrics(raw: dict) -> dict[str, float | None]:
    """Average each metric's data points into a single value for the prompt."""
    summary: dict[str, float | None] = {}
    for m in raw.get("measurements", []):
        name   = m.get("name", "")
        points = [dp["value"] for dp in m.get("dataPoints", []) if dp.get("value") is not None]
        summary[name] = round(sum(points) / len(points), 4) if points else None
    return summary


def collect_snapshot(
    public_key: str,
    private_key: str,
    project_id: str,
    cluster_name: str,
    process_id: str | None = None,
    lookback_hours: int = 24,
) -> dict:
    """Pull the full Atlas snapshot: suggested indexes + slow queries + metrics."""
    client = AtlasClient(public_key, private_key, project_id)

    if process_id is None:
        process_id = client.get_primary_process(cluster_name)

    suggested  = client.get_suggested_indexes(process_id, lookback_hours)
    slow_q     = client.get_slow_queries(process_id, lookback_hours, n_logs=50)
    namespaces = client.get_namespaces(process_id, lookback_hours)
    period     = f"PT{lookback_hours}H" if lookback_hours <= 24 else f"P{lookback_hours//24}D"
    metrics_raw = client.get_metrics(process_id, period=period)
    metrics     = summarize_metrics(metrics_raw)

    return {
        "cluster_name": cluster_name,
        "process_id": process_id,
        "project_id": project_id,
        "lookback_hours": lookback_hours,
        "suggested_indexes": suggested.get("suggestedIndexes", []),
        "query_shapes": suggested.get("shapes", []),
        "slow_queries": slow_q.get("slowQuery", []),
        "namespaces_with_slow_queries": namespaces.get("namespaces", []),
        "metrics": metrics,
    }
