from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import shlex
import subprocess
import time

import os
import sys

# Resolve the absolute path to the local 'lib' folder
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB_DIR = os.path.join(BASE_DIR, "lib")

if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)


from rich.live import Live
from rich.table import Table

from ui import console, make_progress


def run_gcloud_command(cmd_str, ignore_errors=(), expect_json=True):
    cmd = shlex.split(cmd_str)
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, check=True)
        if not expect_json:
            return result.stdout.strip()
        return json.loads(result.stdout) if result.stdout.strip() else []
    except subprocess.CalledProcessError as e:
        err_lower = e.stderr.lower()
        if any(msg in err_lower for msg in ignore_errors):
            return [] if expect_json else ""
        raise RuntimeError(
            f"Command failed: {cmd_str}\n{e.stderr.strip()}") from e


def run_parallel(tasks, action_label, ignore_errors=(), expect_json=True, max_workers=5):
    """Runs (resource_name, cmd_str[, count]) tasks concurrently with a live progress bar."""
    if not tasks:
        return

    normalized = [(t[0], t[1], t[2] if len(t) > 2 else 1) for t in tasks]
    total_items = sum(count for _, _, count in normalized)

    with make_progress() as progress:
        task_id = progress.add_task(
            f"[cyan]{action_label}...", total=total_items)
        with ThreadPoolExecutor(
            max_workers=min(len(normalized), max_workers)
        ) as executor:
            future_to_info = {
                executor.submit(run_gcloud_command, cmd, ignore_errors, expect_json): (
                    name,
                    count,
                )
                for name, cmd, count in normalized
            }

            for future in as_completed(future_to_info):
                name, count = future_to_info[future]
                future.result()
                progress.update(
                    task_id,
                    advance=count,
                    description=f"[green]{action_label} ({name})[/green]",
                )

        progress.update(
            task_id, description=f"[bold green]{action_label} complete[/bold green]"
        )


def wait_for_status(resource_type, list_cmd, expected_names, timeout=300):
    """Polls GCP until all created resources reach their ready state."""
    if not expected_names:
        return

    valid_statuses = {"running"} if resource_type == "vm" else {
        "reserved", "in_use"}
    label = "VMs" if resource_type == "vm" else "Static IPs"
    start_time = time.time()

    with make_progress() as progress:
        task_id = progress.add_task(
            f"[yellow]Waiting for {label}...", total=len(expected_names)
        )

        while True:
            result = run_gcloud_command(list_cmd)
            statuses = {item["name"]: item["status"] for item in result}

            done_count = sum(
                1
                for n in expected_names
                if statuses.get(n, "").lower() in valid_statuses
            )
            progress.update(task_id, completed=done_count)

            if done_count == len(expected_names):
                progress.update(
                    task_id, description=f"[bold green]{label} ready[/bold green]"
                )
                break

            if time.time() - start_time > timeout:
                raise TimeoutError(
                    f"Timed out after {timeout}s waiting for {label}. Last states: {statuses}"
                )

            time.sleep(3)


def fetch_external_ips(vm_names):
    """Fetches a {vm_name: external_ip} mapping for the given VMs."""
    vm_filter = f"({', '.join(vm_names)})"
    with console.status("[cyan]Fetching VM external IPs...[/cyan]"):
        vm_list = run_gcloud_command(
            f'gcloud compute instances list --filter="name={vm_filter}" '
            f'--format="json(name,networkInterfaces[0].accessConfigs[0].natIP)"'
        )

    ip_map = {}
    for item in vm_list:
        nics = item.get("networkInterfaces") or []
        access_configs = (nics[0].get("accessConfigs") or []) if nics else []
        ip_map[item["name"]] = (
            access_configs[0].get("natIP", "") if access_configs else ""
        )
    return ip_map


def get_guest_attribute(vm_name, zone, query_path="splunk/status"):
    """Fetches a single GCP guest attribute value, returning '' if not yet set."""
    cmd = (
        f"gcloud compute instances get-guest-attributes {shlex.quote(vm_name)} "
        f"--zone {shlex.quote(zone)} "
        f"--query-path={shlex.quote(query_path)} --format=json"
    )
    result = run_gcloud_command(
        cmd,
        ignore_errors=("was not found", "not found",
                       "404", "invalid_argument"),
        expect_json=True,
    )
    if not result:
        return ""
    if isinstance(result, list):
        first = result[0]
        return str(first.get("value", "")) if isinstance(first, dict) else ""
    if isinstance(result, dict):
        if "value" in result:
            return str(result["value"])
        items = (result.get("queryValue") or {}).get("items") or []
        if items and isinstance(items[0], dict):
            return str(items[0].get("value", ""))
    return ""


def fetch_guest_attributes_parallel(vm_zones, query_path="splunk/status", max_workers=10):
    """Fetches a guest attribute across multiple {vm_name: zone} entries in parallel."""
    if not vm_zones:
        return {}

    statuses = {}
    with ThreadPoolExecutor(max_workers=min(len(vm_zones), max_workers)) as executor:
        future_to_vm = {
            executor.submit(get_guest_attribute, vm, zone, query_path): vm
            for vm, zone in vm_zones.items()
        }
        for future in as_completed(future_to_vm):
            vm = future_to_vm[future]
            try:
                statuses[vm] = future.result()
            except Exception:
                statuses[vm] = ""
    return statuses


def format_startup_status(status):
    """Applies Rich styling to a splunk/status guest attribute value."""
    if not status:
        return "[dim]Waiting for VM boot...[/dim]"
    if status.startswith("DONE"):
        return f"[bold green]{status}[/bold green]"
    if status.startswith("FAILED"):
        return f"[bold red]{status}[/bold red]"
    return f"[cyan]{status}[/cyan]"


def wait_for_startup_scripts(vm_targets, timeout=600, poll_interval=5):
    """Polls splunk/status guest attributes in parallel with a live Rich table.

    vm_targets maps vm_name -> (zone, product_label).
    """
    if not vm_targets:
        return {}

    statuses = {vm: "" for vm in vm_targets}
    start_time = time.time()

    def build_table():
        elapsed = int(time.time() - start_time)
        done_count = sum(1 for s in statuses.values() if s.startswith("DONE"))
        fail_count = sum(1 for s in statuses.values()
                         if s.startswith("FAILED"))
        title = (
            f"Splunk Startup Script Progress  "
            f"({done_count}/{len(vm_targets)} done"
            + (f", {fail_count} failed" if fail_count else "")
            + f" · {elapsed // 60}m {elapsed % 60:02d}s)"
        )
        table = Table(
            title=title,
            border_style="cyan",
            header_style="bold cyan",
            show_lines=True,
        )
        table.add_column("VM Name", style="bold white")
        table.add_column("Product", style="magenta")
        table.add_column("Zone", style="dim")
        table.add_column("Install Status")

        for vm, (zone, product) in vm_targets.items():
            table.add_row(
                vm,
                product,
                zone,
                format_startup_status(statuses.get(vm, "")),
            )
        return table

    console.print(
        "  [dim]Press Ctrl+C anytime to stop watching (installations continue on VMs).[/dim]"
    )

    with Live(build_table(), console=console, refresh_per_second=2) as live:
        while True:
            pending_zones = {
                vm: zone
                for vm, (zone, _) in vm_targets.items()
                if not statuses[vm].startswith(("DONE", "FAILED"))
            }
            if not pending_zones:
                live.update(build_table())
                break

            latest = fetch_guest_attributes_parallel(pending_zones)
            statuses.update(latest)
            live.update(build_table())

            if all(s.startswith(("DONE", "FAILED")) for s in statuses.values()):
                break

            if time.time() - start_time > timeout:
                raise TimeoutError(
                    f"Timed out after {timeout}s waiting for Splunk startup scripts."
                )

            time.sleep(poll_interval)

    return statuses
