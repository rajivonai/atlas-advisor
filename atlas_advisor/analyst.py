"""Claude integration — formats Atlas snapshot into a structured prompt and returns analysis."""
from __future__ import annotations

DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-4-6"
DEFAULT_BEDROCK_MODEL   = "anthropic.claude-3-5-sonnet-20241022-v2:0"

_SYSTEM_PROMPT = """\
You are a senior MongoDB Atlas DBA and performance engineer. You will be given:
- Suggested indexes from the MongoDB Atlas Performance Advisor
- Query shapes (slow query patterns with inefficiency scores)
- Cluster metrics (CPU, connections, query targeting ratio, cache pressure)

Your job:
1. **Prioritize the top 3 index recommendations** — explain WHY each helps
   (which query shapes it fixes, how bad the inefficiency score is).
   Provide the exact `db.collection.createIndex(...)` command for each.
2. **Interpret the query targeting ratio** — a ratio >> 1 means scanning far more
   documents than returned (missing index). Explain what it means for this cluster.
3. **Identify any config issues** — cache pressure, connection saturation,
   CPU-bound vs I/O-bound workload.
4. **Atlas-specific opportunities** — Atlas Search indexes, auto-archiving,
   online archive, cluster tier upgrade if warranted.
5. **Quick wins** — 2-3 actions to take today.

Be specific. Reference actual namespace names and index keys from the data.
Format as clean markdown.
"""


def _fmt_index(idx: dict, n: int) -> str:
    ns    = idx.get("namespace", "?")
    score = round(idx.get("score", 0), 3)
    weight = round(idx.get("weight", 0), 3)
    impact = ", ".join(idx.get("impact", []))
    keys   = ", ".join(f"{k['key']}:{k['order']}" for k in idx.get("index", []))
    return f"**{n}. `{ns}`** — score={score}, weight={weight}, impact=[{impact}]\n   Index: `{{{keys}}}`"


def _fmt_shape(shape: dict) -> str:
    ns    = shape.get("namespace", "?")
    avg   = shape.get("avgMs", 0)
    count = shape.get("count", 0)
    score = shape.get("inefficiencyScore", 0)
    ops   = shape.get("operations", [])
    op_type = ops[0].get("type", "?") if ops else "?"
    raw   = str(ops[0].get("raw", ""))[:200] if ops else ""
    return (f"- `{ns}` | type={op_type} | avgMs={avg} | count={count} | "
            f"inefficiency={score:,}\n  `{raw}`")


def _fmt_slow_q(q: dict) -> str:
    ns   = q.get("namespace", "?")
    ms   = q.get("millis", 0)
    line = str(q.get("line", ""))[:200]
    return f"- `{ns}` ({ms}ms): `{line}`"


def _fmt_metric(name: str, val: float | None) -> str:
    if val is None:
        return f"- {name}: _no data_"
    labels = {
        "QUERY_TARGETING_SCANNED_OBJECTS_PER_RETURNED": "Query Targeting Ratio (docs scanned / returned — 1.0 is perfect, >10 is concerning)",
        "PROCESS_NORMALIZED_CPU_USER": "CPU (normalized %)",
        "CONNECTIONS": "Connections (avg)",
        "MEMORY_RESIDENT": "Resident Memory (MB)",
        "CACHE_DIRTY_BYTES": "WT Cache Dirty (bytes)",
        "REPLICATION_LAG": "Replication Lag (seconds)",
    }
    label = labels.get(name, name)
    return f"- {label}: **{val}**"


def build_prompt(snapshot: dict) -> str:
    cluster = snapshot.get("cluster_name", "?")
    process = snapshot.get("process_id", "?")
    hours   = snapshot.get("lookback_hours", 24)

    # Suggested indexes
    idxs = snapshot.get("suggested_indexes", [])
    idx_block = "\n".join(_fmt_index(i, n+1) for n, i in enumerate(idxs[:10])) if idxs else "_None — no index suggestions from Atlas PA._"

    # Query shapes
    shapes = snapshot.get("query_shapes", [])
    shape_block = "\n".join(_fmt_shape(s) for s in shapes[:10]) if shapes else "_No slow query shapes._"

    # Slow queries sample
    slow = snapshot.get("slow_queries", [])
    slow_block = "\n".join(_fmt_slow_q(q) for q in slow[:10]) if slow else "_No slow query log entries._"

    # Metrics
    metrics = snapshot.get("metrics", {})
    key_metrics = [
        "QUERY_TARGETING_SCANNED_OBJECTS_PER_RETURNED",
        "PROCESS_NORMALIZED_CPU_USER",
        "CONNECTIONS",
        "MEMORY_RESIDENT",
        "CACHE_DIRTY_BYTES",
        "REPLICATION_LAG",
        "OPCOUNTERS_QUERY",
        "OPCOUNTERS_UPDATE",
        "OPCOUNTERS_INSERT",
    ]
    metric_block = "\n".join(_fmt_metric(m, metrics.get(m)) for m in key_metrics)

    # Namespaces
    ns_list = snapshot.get("namespaces_with_slow_queries", [])
    ns_block = "\n".join(f"- `{n.get('namespace','?')}` (count={n.get('count',0)}, avgMs={n.get('avgMs',0)})" for n in ns_list[:10]) if ns_list else "_None_"

    return f"""## MongoDB Atlas Performance Snapshot

**Cluster:** `{cluster}` | **Process:** `{process}` | **Window:** last {hours}h

---

## Atlas Performance Advisor — Suggested Indexes

{idx_block}

---

## Slow Query Shapes (by inefficiency score)

{shape_block}

---

## Namespaces with Slow Queries

{ns_block}

---

## Slow Query Log Sample

{slow_block}

---

## Cluster Metrics (avg over window)

{metric_block}

---

Please analyze the above and provide your prioritized recommendations.
"""


def analyze_with_anthropic(prompt: str, model: str) -> str:
    try:
        import anthropic
    except ImportError:
        raise RuntimeError("anthropic package not installed. Run: pip install anthropic")
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=model, max_tokens=3000,
        system=_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    )
    return msg.content[0].text


def analyze_with_bedrock(prompt: str, model: str, region: str) -> str:
    import boto3, json
    client = boto3.client("bedrock-runtime", region_name=region)
    body = json.dumps({"anthropic_version": "bedrock-2023-05-31", "max_tokens": 3000,
                       "system": _SYSTEM_PROMPT,
                       "messages": [{"role": "user", "content": prompt}]})
    resp = client.invoke_model(modelId=model, body=body)
    return json.loads(resp["body"].read())["content"][0]["text"]


def analyze(
    snapshot: dict,
    use_bedrock: bool = False,
    model: str | None = None,
    region: str = "us-east-1",
) -> str:
    prompt = build_prompt(snapshot)
    if use_bedrock:
        return analyze_with_bedrock(prompt, model or DEFAULT_BEDROCK_MODEL, region)
    return analyze_with_anthropic(prompt, model or DEFAULT_ANTHROPIC_MODEL)
