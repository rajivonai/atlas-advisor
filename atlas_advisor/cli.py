from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console

from . import __version__
from .atlas_api import AtlasClient, collect_snapshot
from .analyst import analyze, build_prompt
from .report import console, print_snapshot_summary, print_analysis

app     = typer.Typer(name="atlas-advisor",
                      help="MongoDB Atlas performance advisor powered by Claude AI.",
                      add_completion=False)
_con    = Console()


def _creds() -> tuple[str, str, str]:
    pub  = os.environ.get("ATLAS_PUBLIC_KEY", "")
    priv = os.environ.get("ATLAS_PRIVATE_KEY", "")
    proj = os.environ.get("ATLAS_PROJECT_ID", "")
    if not (pub and priv and proj):
        _con.print("[red]Missing Atlas credentials.[/]\n"
                   "Set ATLAS_PUBLIC_KEY, ATLAS_PRIVATE_KEY, ATLAS_PROJECT_ID")
        raise typer.Exit(1)
    return pub, priv, proj


@app.command()
def clusters() -> None:
    """List Atlas clusters in the project."""
    pub, priv, proj = _creds()
    client = AtlasClient(pub, priv, proj)
    results = client.list_clusters()
    if not results:
        _con.print("No clusters found."); return
    from rich.table import Table; from rich import box
    t = Table(title="Atlas Clusters", box=box.ROUNDED)
    t.add_column("Name", style="cyan")
    t.add_column("State")
    t.add_column("MongoDB Version")
    t.add_column("Tier")
    for c in results:
        t.add_row(
            c.get("name","?"),
            c.get("stateName","?"),
            c.get("mongoDBVersion","?"),
            c.get("providerSettings",{}).get("instanceSizeName","?"),
        )
    _con.print(t)


@app.command()
def processes() -> None:
    """List processes (mongod/mongos nodes) in the project."""
    pub, priv, proj = _creds()
    client = AtlasClient(pub, priv, proj)
    procs = client.list_processes()
    if not procs:
        _con.print("No processes found."); return
    from rich.table import Table; from rich import box
    t = Table(title="Atlas Processes", box=box.ROUNDED)
    t.add_column("Process ID (host:port)", style="cyan")
    t.add_column("Type")
    t.add_column("Version")
    for p in procs:
        t.add_row(
            f"{p.get('hostname','?')}:{p.get('port','?')}",
            p.get("typeName","?"),
            p.get("version","?"),
        )
    _con.print(t)


@app.command("analyze")
def analyze_cmd(
    cluster: str        = typer.Argument(help="Atlas cluster name"),
    process_id: Optional[str] = typer.Option(None, "--process", "-p",
                                              help="host:port (auto-detected if omitted)"),
    hours: int          = typer.Option(24, "--hours", "-H", help="Lookback window in hours"),
    no_ai: bool         = typer.Option(False, "--no-ai", help="Skip Claude analysis, show raw data only"),
    bedrock: bool       = typer.Option(False, "--bedrock", help="Use Amazon Bedrock instead of Anthropic API"),
    model: Optional[str]= typer.Option(None, "--model", "-m", help="Model override"),
    region: str         = typer.Option("us-east-1", "--region", help="AWS region (Bedrock only)"),
    output_json: bool   = typer.Option(False, "--json", help="Output snapshot as JSON"),
    save: Optional[Path]= typer.Option(None, "--save", help="Save snapshot JSON to file"),
) -> None:
    """Analyze an Atlas cluster — Performance Advisor + metrics + Claude."""
    pub, priv, proj = _creds()

    _con.print(f"[dim]Collecting snapshot for cluster [bold]{cluster}[/bold] (last {hours}h)...[/]")
    try:
        snapshot = collect_snapshot(pub, priv, proj, cluster, process_id, hours)
    except Exception as exc:
        _con.print(f"[red]Atlas API error:[/] {exc}"); raise typer.Exit(1)

    if save:
        save.write_text(json.dumps(snapshot, indent=2, default=str))
        _con.print(f"[dim]Snapshot saved to {save}[/]")

    if output_json:
        _con.print(json.dumps(snapshot, indent=2, default=str)); return

    print_snapshot_summary(snapshot)

    if not no_ai:
        _con.print("\n[dim]Sending to Claude for analysis...[/]")
        try:
            ai_text = analyze(snapshot, use_bedrock=bedrock, model=model, region=region)
            print_analysis(ai_text)
        except Exception as exc:
            _con.print(f"[yellow]Claude analysis failed:[/] {exc}\n"
                       "[dim](Tip: set ANTHROPIC_API_KEY or use --bedrock)[/]")


@app.command("from-snapshot")
def from_snapshot(
    snapshot_file: Path = typer.Argument(help="JSON snapshot file (from --save)"),
    no_ai: bool         = typer.Option(False, "--no-ai"),
    bedrock: bool       = typer.Option(False, "--bedrock"),
    model: Optional[str]= typer.Option(None, "--model", "-m"),
    region: str         = typer.Option("us-east-1", "--region"),
) -> None:
    """Re-analyze a saved snapshot without hitting the Atlas API."""
    if not snapshot_file.exists():
        _con.print(f"[red]File not found:[/] {snapshot_file}"); raise typer.Exit(1)
    snapshot = json.loads(snapshot_file.read_text())
    print_snapshot_summary(snapshot)
    if not no_ai:
        _con.print("\n[dim]Sending to Claude...[/]")
        try:
            ai_text = analyze(snapshot, use_bedrock=bedrock, model=model, region=region)
            print_analysis(ai_text)
        except Exception as exc:
            _con.print(f"[yellow]Claude analysis failed:[/] {exc}")


@app.command()
def indexes(
    cluster: str        = typer.Argument(help="Atlas cluster name"),
    process_id: Optional[str] = typer.Option(None, "--process", "-p"),
    hours: int          = typer.Option(24, "--hours", "-H"),
) -> None:
    """Show only the suggested index recommendations from Atlas PA."""
    pub, priv, proj = _creds()
    pid = process_id
    if pid is None:
        pid = AtlasClient(pub, priv, proj).get_primary_process(cluster)
    client = AtlasClient(pub, priv, proj)
    result = client.get_suggested_indexes(pid, hours)
    idxs   = result.get("suggestedIndexes", [])
    if not idxs:
        _con.print("[green]No suggested indexes.[/]"); return
    from rich.table import Table; from rich import box
    t = Table(title="Suggested Indexes", box=box.ROUNDED, show_lines=True)
    t.add_column("#", width=3); t.add_column("Namespace", style="cyan")
    t.add_column("Index"); t.add_column("Score", justify="right")
    for n, idx in enumerate(idxs, 1):
        keys = "{" + ", ".join(f"{k['key']}: {k['order']}" for k in idx.get("index",[])) + "}"
        t.add_row(str(n), idx.get("namespace","?"), keys, f"{idx.get('score',0):.3f}")
    _con.print(t)


@app.command("slow-queries")
def slow_queries(
    cluster: str        = typer.Argument(help="Atlas cluster name"),
    process_id: Optional[str] = typer.Option(None, "--process", "-p"),
    hours: int          = typer.Option(24, "--hours", "-H"),
    limit: int          = typer.Option(20, "--limit", "-n"),
) -> None:
    """Show slow query log entries from the Atlas Performance Advisor."""
    pub, priv, proj = _creds()
    pid = process_id
    if pid is None:
        pid = AtlasClient(pub, priv, proj).get_primary_process(cluster)
    client = AtlasClient(pub, priv, proj)
    result = client.get_slow_queries(pid, hours, n_logs=limit)
    slow   = result.get("slowQuery", [])
    if not slow:
        _con.print("[green]No slow queries in window.[/]"); return
    from rich.table import Table; from rich import box
    t = Table(title=f"Slow Queries (last {hours}h)", box=box.ROUNDED, show_lines=True)
    t.add_column("Namespace", style="cyan"); t.add_column("ms", justify="right")
    t.add_column("Query (truncated)")
    for q in slow[:limit]:
        t.add_row(q.get("namespace","?"), str(q.get("millis",0)),
                  str(q.get("line",""))[:120])
    _con.print(t)


@app.command("api-key-help")
def api_key_help() -> None:
    """Print instructions for creating an Atlas API key."""
    _con.print("""
[bold]Creating a MongoDB Atlas API Key[/bold]

1. In Atlas, go to [cyan]Organization > Access Manager > API Keys[/cyan]
2. Click [bold]Create API Key[/bold]
3. Grant [bold]Organization Read Only[/bold] permission (minimum)
4. Whitelist your IP address
5. Copy the Public Key and Private Key
6. In Atlas Project Settings, copy the [bold]Project ID[/bold]

Then set environment variables:

  export ATLAS_PUBLIC_KEY="xxxxxxxx"
  export ATLAS_PRIVATE_KEY="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
  export ATLAS_PROJECT_ID="xxxxxxxxxxxxxxxxxxxxxxxx"

For AI analysis, also set:

  export ANTHROPIC_API_KEY="sk-ant-..."

Then run:

  atlas-advisor analyze my-cluster-name
""")


@app.callback(invoke_without_command=True)
def main(ctx: typer.Context,
         version: bool = typer.Option(False, "--version")) -> None:
    if version:
        _con.print(f"atlas-advisor {__version__}"); raise typer.Exit()
    if ctx.invoked_subcommand is None:
        _con.print(ctx.get_help())
