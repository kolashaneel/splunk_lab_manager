from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import shlex
import os
import sys

# Resolve the absolute path to the local 'lib' folder
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB_DIR = os.path.join(BASE_DIR, "lib")

if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

# Now import rich normally
from rich.console import Console

from rich.panel import Panel
from rich.table import Table

from config import (
    LAB_LABEL,
    STARTUP_SCRIPT_FILE,
    STATE_FILE,
    is_uf_node,
    read_config_file,
)
from gcloud import (
    fetch_external_ips,
    fetch_guest_attributes_parallel,
    format_startup_status,
    run_gcloud_command,
    run_parallel,
    wait_for_startup_scripts,
    wait_for_status,
)
from generators import generate_ssh_config, remove_ssh_config
from ui import console, make_progress, print_step

ZONE_EXHAUSTED_MARKERS = (
    "zone_resource_pool_exhausted",
    "does not have enough resources",
)


def discover_existing_lab(extra_config_data=None):
    """Finds live GCP VMs and static IPs belonging to the current or target lab."""
    vms = {}
    ips = {}
    candidate_ips = set()
    nat_ips_in_use = set()

    if STATE_FILE.exists():
        try:
            saved = json.loads(STATE_FILE.read_text())
            candidate_ips.update(saved.get("ips", {}).keys())
        except json.JSONDecodeError:
            pass

    if extra_config_data:
        for details in extra_config_data.values():
            candidate_ips.add(details["address"])

    if extra_config_data:
        target_names = ", ".join(extra_config_data.keys())
        vm_filter = f"labels.{LAB_LABEL} OR name=({target_names})"
    else:
        vm_filter = f"labels.{LAB_LABEL}"

    with console.status("[cyan]Scanning GCP for existing lab resources...[/cyan]"):
        live_vms = run_gcloud_command(
            f'gcloud compute instances list --filter="{vm_filter}" '
            f'--format="json(name,zone,networkInterfaces[0].accessConfigs[0].natIP)"'
        )
        for vm in live_vms:
            vms[vm["name"]] = vm["zone"].split("/")[-1]
            for nic in vm.get("networkInterfaces") or []:
                for ac in nic.get("accessConfigs") or []:
                    if ac.get("natIP"):
                        nat_ips_in_use.add(ac["natIP"])

        if candidate_ips or nat_ips_in_use:
            live_ips = run_gcloud_command(
                'gcloud compute addresses list --format="json(name,region,address)"'
            )
            for addr in live_ips:
                if (
                    addr["name"] in candidate_ips
                    or addr.get("address") in nat_ips_in_use
                ):
                    ips[addr["name"]] = addr["region"].split("/")[-1]

    return vms, ips


def destroy_existing_lab(extra_config_data=None, step_offset=0, total_steps=2):
    print_step(
        step_offset + 1, total_steps, "Scanning & Deleting Existing Lab VMs", style="red"
    )
    vms, ips = discover_existing_lab(extra_config_data)

    if not vms and not ips:
        console.print(
            "  [green]✓ No existing lab resources found. Clean slate.[/green]"
        )
        if STATE_FILE.exists():
            STATE_FILE.unlink()
        remove_ssh_config()
        return

    if vms:
        vms_by_zone = defaultdict(list)
        for name, zone in vms.items():
            vms_by_zone[zone].append(name)

        vm_delete_tasks = [
            (
                f"{zone} ({len(names)} VMs)",
                f"gcloud compute instances delete {' '.join(names)} --zone {zone} --no-graceful-shutdown --quiet",
                len(names),
            )
            for zone, names in vms_by_zone.items()
        ]
        run_parallel(
            vm_delete_tasks,
            "Deleting VMs",
            ignore_errors=("was not found",),
            expect_json=False,
            max_workers=len(vm_delete_tasks),
        )
    else:
        console.print("  [green]✓ No existing VMs to delete.[/green]")

    print_step(
        step_offset + 2, total_steps, "Releasing Static IP Addresses", style="red"
    )
    if ips:
        ips_by_region = defaultdict(list)
        for name, region in ips.items():
            ips_by_region[region].append(name)

        ip_delete_tasks = [
            (
                f"{region} ({len(names)} IPs)",
                f"gcloud compute addresses delete {' '.join(names)} --region {region} --quiet",
                len(names),
            )
            for region, names in ips_by_region.items()
        ]
        run_parallel(
            ip_delete_tasks,
            "Releasing IPs",
            ignore_errors=("was not found",),
            expect_json=False,
            max_workers=len(ip_delete_tasks),
        )
    else:
        console.print("  [green]✓ No static IPs to release.[/green]")

    if STATE_FILE.exists():
        STATE_FILE.unlink()

    remove_ssh_config()

    console.print(
        "\n[bold green]✓ Cleanup complete.[/bold green] Previous lab resources removed."
    )


def _build_startup_flags(product, tar_url):
    metadata_pairs = [
        "enable-guest-attributes=TRUE",
        f"splunk-product={product}",
    ]
    if tar_url:
        metadata_pairs.append(f"splunk-tar-url={tar_url}")
    return (
        f"--metadata={shlex.quote(','.join(metadata_pairs))} "
        f"--metadata-from-file=startup-script={shlex.quote(str(STARTUP_SCRIPT_FILE))}"
    )


def _fetch_region_zones(target_regions):
    """Returns {region: [zone1, zone2, ...]} for all UP zones in the requested regions."""
    region_zones = defaultdict(list)
    zones = run_gcloud_command(
        'gcloud compute zones list --filter="status=UP" --format="json(name,region)"'
    )
    for item in zones:
        region = item.get("region", "").split("/")[-1]
        if region in target_regions:
            region_zones[region].append(item["name"])

    for region in region_zones:
        region_zones[region].sort()
    return region_zones


def _create_vm_with_fallback(server, det, startup_flags, fallback_zones):
    """Creates a VM synchronously, automatically retrying other zones in the same region on stockout."""
    preferred_zone = det["zone"]
    candidate_zones = [preferred_zone] + [
        z for z in fallback_zones if z != preferred_zone
    ]

    last_error = None
    for zone in candidate_zones:
        cmd = (
            f'gcloud compute instances create {server} --zone {zone} '
            f'--machine-type {det["machine-type"]} --image-family {det["image-family"]} '
            f'--image-project {det["image-project"]} --boot-disk-size {det["boot-disk-size"]} '
            f'--address {det["address"]} --labels={LAB_LABEL} '
        )
        if startup_flags:
            cmd += f"{startup_flags} "
        cmd += "--format=json"

        try:
            run_gcloud_command(cmd, expect_json=True)
            fell_back_from = preferred_zone if zone != preferred_zone else None
            return server, zone, fell_back_from
        except RuntimeError as err:
            err_lower = str(err).lower()
            if any(marker in err_lower for marker in ZONE_EXHAUSTED_MARKERS):
                last_error = err
                continue
            raise

    raise RuntimeError(
        f"All zones in region '{det['region']}' exhausted for {server} "
        f"(tried: {', '.join(candidate_zones)}).\n{last_error}"
    )


def _create_vms_parallel(data, enterprise_vms, uf_vms, enterprise_flags, uf_flags):
    """Creates all VMs concurrently with same-region zone fallback and returns {vm: actual_zone}."""
    target_regions = {det["region"] for det in data.values()}
    with console.status("[cyan]Fetching available GCP zones for fallback...[/cyan]"):
        region_zones = _fetch_region_zones(target_regions)

    actual_zones = {}
    fallbacks = []

    with make_progress() as progress:
        task_id = progress.add_task("[cyan]Creating VMs...", total=len(data))
        with ThreadPoolExecutor(max_workers=len(data)) as executor:
            future_to_server = {}
            for server, det in data.items():
                if server in enterprise_vms and enterprise_flags:
                    flags = enterprise_flags
                elif server in uf_vms and uf_flags:
                    flags = uf_flags
                else:
                    flags = ""

                future = executor.submit(
                    _create_vm_with_fallback,
                    server,
                    det,
                    flags,
                    region_zones.get(det["region"], []),
                )
                future_to_server[future] = server

            for future in as_completed(future_to_server):
                server, landed_zone, fell_back_from = future.result()
                actual_zones[server] = landed_zone
                if fell_back_from:
                    fallbacks.append((server, fell_back_from, landed_zone))
                progress.update(
                    task_id,
                    advance=1,
                    description=f"[green]Creating VMs ({server})[/green]",
                )

        progress.update(
            task_id, description="[bold green]Creating VMs complete[/bold green]"
        )

    for server, old_zone, new_zone in fallbacks:
        console.print(
            f"  [yellow]! {server}: {old_zone} exhausted → created in {new_zone}[/yellow]"
        )

    return actual_zones


def deploy_lab(
    config_path,
    install_enterprise=True,
    splunk_tar_url="",
    install_uf=True,
    uf_tar_url="",
):
    data = read_config_file(config_path)

    enterprise_vms = {
        srv: det["zone"] for srv, det in data.items() if not is_uf_node(srv, det)
    }
    uf_vms = {
        srv: det["zone"] for srv, det in data.items() if is_uf_node(srv, det)
    }

    run_enterprise = install_enterprise and bool(enterprise_vms)
    run_uf = install_uf and bool(uf_vms)
    run_any_startup = run_enterprise or run_uf

    if run_any_startup and not STARTUP_SCRIPT_FILE.exists():
        raise FileNotFoundError(
            f"Startup script not found: {STARTUP_SCRIPT_FILE}")

    total_steps = 7 if run_any_startup else 6

    print_step(1, total_steps, f"Loading Topology: {Path(config_path).name}")
    console.print(
        f"  [green]✓ Loaded {len(data)} node(s):[/green] {', '.join(data.keys())}"
    )
    if run_enterprise:
        console.print(
            f"  [cyan]✓ Enterprise startup:[/cyan] {STARTUP_SCRIPT_FILE.name} "
            f"({len(enterprise_vms)} node(s))"
        )
        if splunk_tar_url:
            console.print(f"    [dim]Package: {splunk_tar_url}[/dim]")
    if run_uf:
        console.print(
            f"  [magenta]✓ UF startup:[/magenta] {STARTUP_SCRIPT_FILE.name} "
            f"({len(uf_vms)} node(s))"
        )
        if uf_tar_url:
            console.print(f"    [dim]Package: {uf_tar_url}[/dim]")

    destroy_existing_lab(
        extra_config_data=data, step_offset=1, total_steps=total_steps
    )

    state_payload = {
        "config": str(config_path),
        "vms": {srv: det["zone"] for srv, det in data.items()},
        "ips": {det["address"]: det["region"] for det in data.values()},
        "enterprise_install": run_enterprise,
        "splunk_tar_url": splunk_tar_url,
        "uf_install": run_uf,
        "uf_tar_url": uf_tar_url,
    }
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state_payload, indent=2))

    print_step(4, total_steps, "Reserving Static IP Addresses")
    ip_tasks = [
        (
            det["address"],
            f'gcloud compute addresses create {det["address"]} --region {det["region"]} --format=json',
        )
        for det in data.values()
    ]
    expected_ips = [det["address"] for det in data.values()]
    run_parallel(
        ip_tasks,
        "Reserving IPs",
        ignore_errors=("already exists",),
        max_workers=len(ip_tasks),
    )

    ip_filter = f"({', '.join(expected_ips)})"
    ip_status_cmd = f'gcloud compute addresses list --filter="name={ip_filter}" --format="json(name,status,address)"'
    wait_for_status("ip", ip_status_cmd, expected_ips)

    print_step(5, total_steps, "Provisioning Compute Engine VMs")
    enterprise_flags = (
        _build_startup_flags(
            "enterprise", splunk_tar_url) if run_enterprise else ""
    )
    uf_flags = _build_startup_flags("uf", uf_tar_url) if run_uf else ""

    actual_zones = _create_vms_parallel(
        data, enterprise_vms, uf_vms, enterprise_flags, uf_flags
    )

    state_payload["vms"] = actual_zones
    STATE_FILE.write_text(json.dumps(state_payload, indent=2))

    expected_vms = list(data.keys())
    vm_filter = f"({', '.join(expected_vms)})"
    vm_status_cmd = f'gcloud compute instances list --filter="name={vm_filter}" --format="json(name,status)"'
    wait_for_status("vm", vm_status_cmd, expected_vms)

    print_step(6, total_steps, "Generating SSH Config (Tabby)")
    ip_map = fetch_external_ips(expected_vms)
    generate_ssh_config(data, ip_map, topology_name=Path(config_path).stem)

    failed_vms = {}
    if run_any_startup:
        startup_targets = {}
        if run_enterprise:
            for srv in enterprise_vms:
                startup_targets[srv] = (actual_zones[srv], "Enterprise")
        if run_uf:
            for srv in uf_vms:
                startup_targets[srv] = (actual_zones[srv], "UF")

        print_step(7, total_steps, "Installing Splunk via Startup Script")
        try:
            final_statuses = wait_for_startup_scripts(startup_targets)
            failed_vms = {
                vm: st for vm, st in final_statuses.items() if st.startswith("FAILED")
            }
        except KeyboardInterrupt:
            console.print(
                "\n[yellow]Stopped watching startup scripts. Installation continues in the background.[/yellow]"
            )
            console.print(
                "[dim]Use [s] Status & IPs from the menu anytime to check progress.[/dim]"
            )

    console.print()
    if failed_vms:
        fail_lines = "\n".join(
            f"• {vm}: {st}" for vm, st in failed_vms.items())
        console.print(
            Panel(
                f"[bold yellow]Lab '{Path(config_path).stem}' is RUNNING, "
                f"but Splunk setup failed on {len(failed_vms)} node(s):[/bold yellow]\n\n"
                f"{fail_lines}\n\n"
                "[dim]Inspect logs on a failed VM with: "
                "sudo journalctl -u google-startup-scripts.service -n 50[/dim]",
                border_style="yellow",
                expand=False,
            )
        )
    else:
        console.print(
            Panel(
                f"[bold green]Lab '{Path(config_path).stem}' is active and RUNNING.[/bold green]",
                border_style="green",
                expand=False,
            )
        )


def show_status():
    vms, ips = discover_existing_lab()
    if not vms and not ips:
        console.print(
            "\n[yellow]No active Splunk lab resources found.[/yellow]\n")
        return

    if vms:
        vm_filter = f"({', '.join(vms.keys())})"
        with console.status("[cyan]Fetching VM details & Splunk setup status...[/cyan]"):
            vm_list = run_gcloud_command(
                f'gcloud compute instances list --filter="name={vm_filter}" '
                f'--format="json(name,status,networkInterfaces[0].accessConfigs[0].natIP)"'
            )
            running_zones = {
                item["name"]: vms[item["name"]]
                for item in vm_list
                if item["status"].lower() == "running" and item["name"] in vms
            }
            splunk_statuses = fetch_guest_attributes_parallel(running_zones)

        table = Table(
            title="Active Splunk Lab VMs",
            border_style="cyan",
            header_style="bold cyan",
            show_lines=True,
        )
        table.add_column("VM Name", style="bold white")
        table.add_column("Status")
        table.add_column("External IP", style="magenta")
        table.add_column("Splunk Setup")

        for item in vm_list:
            nics = item.get("networkInterfaces") or []
            access_configs = (nics[0].get(
                "accessConfigs") or []) if nics else []
            nat_ip = (
                access_configs[0].get(
                    "natIP", "N/A") if access_configs else "N/A"
            )
            status = item["status"].lower()
            status_style = "green" if status == "running" else "yellow"
            setup_raw = splunk_statuses.get(item["name"], "")
            setup_display = (
                format_startup_status(
                    setup_raw) if setup_raw else "[dim]—[/dim]"
            )
            table.add_row(
                item["name"],
                f"[{status_style}]{status}[/{status_style}]",
                nat_ip,
                setup_display,
            )

        console.print()
        console.print(table)
        console.print()


def get_active_lab_label():
    if not STATE_FILE.exists():
        return "[yellow]None[/yellow]"
    try:
        saved = json.loads(STATE_FILE.read_text())
        config_name = ((Path(saved.get("config", "unknown")).name).replace("_", " ")).replace(".conf","")[2::]
        vm_count = len(saved.get("vms", {}))
        return f"[bold green]{config_name}[/bold green] ({vm_count} node(s))"
    except Exception:
        return "[yellow]Unknown[/yellow]"
