from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import shlex
import subprocess
import time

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


def wait_for_status(resource_type, list_cmd, expected_names, mode="create", timeout=300):
    """Polls GCP until all resources reach their target state, displaying a progress bar."""
    if not expected_names:
        return

    valid_statuses = {"running"} if resource_type == "vm" else {
        "reserved", "in_use"}
    label = "VMs" if resource_type == "vm" else "Static IPs"
    action = "Waiting for" if mode == "create" else "Removing"
    start_time = time.time()

    with make_progress() as progress:
        task_id = progress.add_task(
            f"[yellow]{action} {label}...", total=len(expected_names)
        )

        while True:
            result = run_gcloud_command(list_cmd)
            statuses = {item["name"]: item["status"] for item in result}

            if mode == "create":
                done_count = sum(
                    1
                    for n in expected_names
                    if statuses.get(n, "").lower() in valid_statuses
                )
            else:
                done_count = sum(
                    1 for n in expected_names if n not in statuses)

            progress.update(task_id, completed=done_count)

            if done_count == len(expected_names):
                done_label = "ready" if mode == "create" else "removed"
                progress.update(
                    task_id,
                    description=f"[bold green]{label} {done_label}[/bold green]",
                )
                break

            if time.time() - start_time > timeout:
                raise TimeoutError(
                    f"Timed out after {timeout}s waiting for {label} ({mode}). Last states: {statuses}"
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
