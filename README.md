# atlas-advisor

MongoDB Atlas performance advisor — pulls index recommendations, slow query patterns, and cluster metrics from the Atlas Performance Advisor API, then sends everything to Claude for prioritized DBA analysis.

**Part of the [rajivonai](https://github.com/rajivonai) polyglot database toolkit.**

---

## What it does

- Queries the **Atlas Performance Advisor API** for suggested indexes and slow query shapes
- Pulls **cluster metrics** (query targeting ratio, CPU, connections, replication lag, cache)
- Sends all data to **Claude** (Anthropic API or Amazon Bedrock) for root-cause analysis
- Outputs a prioritized action plan with exact `createIndex()` commands

## Install

```bash
pip install atlas-advisor

# With Amazon Bedrock support
pip install "atlas-advisor[bedrock]"
```

## Setup

### Atlas API Key

1. In Atlas: **Organization → Access Manager → API Keys → Create API Key**
2. Grant **Organization Read Only** permission, whitelist your IP
3. Copy the **Public Key**, **Private Key**, and **Project ID** (Project Settings)

```bash
export ATLAS_PUBLIC_KEY="xxxxxxxx"
export ATLAS_PRIVATE_KEY="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
export ATLAS_PROJECT_ID="xxxxxxxxxxxxxxxxxxxxxxxx"

# For Claude analysis
export ANTHROPIC_API_KEY="sk-ant-..."
```

Run `atlas-advisor api-key-help` for step-by-step instructions.

## Usage

```bash
# Full analysis — Performance Advisor + metrics + Claude
atlas-advisor analyze my-cluster-name

# Last 48 hours
atlas-advisor analyze my-cluster-name --hours 48

# No AI — just show the raw Performance Advisor data
atlas-advisor analyze my-cluster-name --no-ai

# Save snapshot then re-analyze offline
atlas-advisor analyze my-cluster-name --save snapshot.json
atlas-advisor from-snapshot snapshot.json

# Use Amazon Bedrock instead of Anthropic API
atlas-advisor analyze my-cluster-name --bedrock --region us-west-2

# List clusters and processes
atlas-advisor clusters
atlas-advisor processes

# Just the index suggestions
atlas-advisor indexes my-cluster-name

# Just the slow query log
atlas-advisor slow-queries my-cluster-name --limit 30

# Get help setting up API keys
atlas-advisor api-key-help
```

## Sample output

```
╭─ MongoDB Atlas Advisor ──────────────────────────────────────╮
│ Cluster: prod-cluster  |  Process: ...  |  Window: last 24h  │
╰──────────────────────────────────────────────────────────────╯

┌─ Suggested Indexes (from Atlas Performance Advisor) ─────────┐
│ # │ Namespace              │ Index Keys          │ Score      │
│ 1 │ mydb.orders            │ status:1, userId:1  │ 8.412      │
│ 2 │ mydb.events            │ createdAt:-1        │ 6.201      │
└──────────────────────────────────────────────────────────────┘

Query Targeting Ratio: 47.3x  |  CPU: 34%  |  Connections: 128

╭─ Claude DBA Analysis ────────────────────────────────────────╮
│                                                              │
│ ## Priority Index Recommendations                            │
│                                                              │
│ ### 1. mydb.orders — Critical (score 8.4)                   │
│ The targeting ratio of 47x means MongoDB scans 47 documents  │
│ for every 1 returned. This index directly fixes the top      │
│ query shape...                                               │
│                                                              │
│ db.orders.createIndex({ status: 1, userId: 1 })             │
╰──────────────────────────────────────────────────────────────╯
```

## Architecture

```
atlas_advisor/
├── atlas_api.py   # Atlas Admin API client (Digest auth)
├── analyst.py     # Claude integration + prompt builder
├── report.py      # Rich terminal output
└── cli.py         # Typer CLI
```

## Key metrics explained

| Metric | Good | Concerning |
|--------|------|------------|
| Query Targeting Ratio | < 5x | > 20x |
| CPU (normalized) | < 60% | > 85% |
| Replication Lag | < 5s | > 30s |
| Cache Dirty % | < 5% | > 20% |

A **Query Targeting Ratio >> 1** is the most important signal — it means the database is scanning far more documents than it returns, which is the primary symptom of a missing index.

## License

Apache 2.0
