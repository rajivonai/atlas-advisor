"""Rich console report for Atlas advisor."""
from __future__ import annotations

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich import box

console = Console()


def print_snapshot_summary(snapshot: dict) -> None:
    cluster = snapshot.get("cluster_name", "?")
    hours   = snapshot.get("lookback_hours", 24)
    process = snapshot.get("process_id", "?")

    console.print(Panel.fit(
        f"[bold]MongoDB Atlas Advisor[/bold]\n"
        f"Cluster: [cyan]{cluster}[/cyan]  |  Process: [dim]{process}[/dim]  |  Window: last {hours}h",
        border_style="blue",
    ))

    # Suggested indexes table
    idxs = snapshot.get("suggested_indexes", [])
    if idxs:
        t = Table(title="Suggested Indexes (from Atlas Performance Advisor)",
                  box=box.ROUNDED, show_lines=True)
        t.add_column("#",  style="dim", width=3)
        t.add_column("Namespace", style="cyan")
        t.add_column("Index Keys")
        t.add_column("Score", justify="right")
        t.add_column("Weight", justify="right")
        for n, idx in enumerate(idxs[:10], 1):
            ns    = idx.get("namespace", "?")
            score = f"{idx.get('score', 0):.3f}"
            wt    = f"{idx.get('weight', 0):.3f}"
            keys  = ", ".join(f"{k['key']}:{k['order']}" for k in idx.get("index", []))
            t.add_row(str(n), ns, keys, score, wt)
        console.print(t)
    else:
        console.print("[green]No index suggestions — Atlas Performance Advisor found no slow patterns.[/green]\n")

    # Namespaces with slow queries
    ns_list = snapshot.get("namespaces_with_slow_queries", [])
    if ns_list:
        t2 = Table(title="Namespaces with Slow Queries", box=box.SIMPLE)
        t2.add_column("Namespace", style="yellow")
        t2.add_column("Count", justify="right")
        t2.add_column("Avg Ms", justify="right")
        for ns in ns_list[:10]:
            t2.add_row(ns.get("namespace","?"),
                       str(ns.get("count",0)),
                       str(ns.get("avgMs",0)))
        console.print(t2)

    # Key metrics
    metrics = snapshot.get("metrics", {})
    targeting = metrics.get("QUERY_TARGETING_SCANNED_OBJECTS_PER_RETURNED")
    cpu       = metrics.get("PROCESS_NORMALIZED_CPU_USER")
    conns     = metrics.get("CONNECTIONS")
    lag       = metrics.get("REPLICATION_LAG")

    parts = []
    if targeting is not None:
        color = "green" if targeting < 5 else ("yellow" if targeting < 20 else "red")
        parts.append(f"Query Targeting Ratio: [{color}]{targeting:.1f}x[/{color}]")
    if cpu is not None:
        color = "green" if cpu < 60 else ("yellow" if cpu < 85 else "red")
        parts.append(f"CPU: [{color}]{cpu:.1f}%[/{color}]")
    if conns is not None:
        parts.append(f"Connections: {conns:.0f}")
    if lag is not None:
        color = "green" if lag < 5 else ("yellow" if lag < 30 else "red")
        parts.append(f"Replication Lag: [{color}]{lag:.1f}s[/{color}]")

    if parts:
        console.print(Panel("  |  ".join(parts), title="Key Metrics", border_style="dim"))


def print_analysis(analysis: str) -> None:
    console.print()
    console.print(Panel(Markdown(analysis), title="[bold]Claude DBA Analysis[/bold]",
                        border_style="green", padding=(1, 2)))
