from collections import defaultdict
import json
from pathlib import Path

from rich.panel import Panel
from rich.table import Table

from config import LAB_LABEL, STATE_FILE, read_config_file
from gcloud import fetch_external_ips, run_gcloud_command, run_parallel, wait_for_status
from generators import generate_ansible_inventory, generate_ssh_config, remove_ssh_config
from ui import console, print_step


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


def deploy_lab(config_path):
    total_steps = 6

    print_step(1, total_steps, f"Loading Topology: {Path(config_path).name}")
    data = read_config_file(config_path)
    console.print(
        f"  [green]✓ Loaded {len(data)} node(s):[/green] {', '.join(data.keys())}"
    )

    destroy_existing_lab(
        extra_config_data=data, step_offset=1, total_steps=total_steps
    )

    state_payload = {
        "config": str(config_path),
        "vms": {srv: det["zone"] for srv, det in data.items()},
        "ips": {det["address"]: det["region"] for det in data.values()},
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
    run_parallel(ip_tasks, "Reserving IPs", ignore_errors=("already exists",))

    ip_filter = f"({', '.join(expected_ips)})"
    ip_status_cmd = f'gcloud compute addresses list --filter="name={ip_filter}" --format="json(name,status,address)"'
    wait_for_status("ip", ip_status_cmd, expected_ips, mode="create")

    print_step(5, total_steps, "Provisioning Compute Engine VMs")
    vm_tasks = [
        (
            server,
            f'gcloud compute instances create {server} --zone {det["zone"]} '
            f'--machine-type {det["machine-type"]} --image-family {det["image-family"]} '
            f'--image-project {det["image-project"]} --boot-disk-size {det["boot-disk-size"]} '
            f'--address {det["address"]} --labels={LAB_LABEL} --async --format=json',
        )
        for server, det in data.items()
    ]
    expected_vms = list(data.keys())
    run_parallel(vm_tasks, "Creating VMs")

    vm_filter = f"({', '.join(expected_vms)})"
    vm_status_cmd = f'gcloud compute instances list --filter="name={vm_filter}" --format="json(name,status)"'
    wait_for_status("vm", vm_status_cmd, expected_vms, mode="create")

    print_step(6, total_steps,
               "Generating Ansible Inventory & SSH Config (Tabby)")
    ip_map = fetch_external_ips(expected_vms)
    generate_ansible_inventory(data, ip_map)
    generate_ssh_config(data, ip_map, topology_name=Path(config_path).stem)

    console.print()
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
            "\n[yellow]No active Splunk lab resources found.[/yellow]\n"
        )
        return

    if vms:
        vm_filter = f"({', '.join(vms.keys())})"
        with console.status("[cyan]Fetching VM details...[/cyan]"):
            vm_list = run_gcloud_command(
                f'gcloud compute instances list --filter="name={vm_filter}" '
                f'--format="json(name,status,networkInterfaces[0].accessConfigs[0].natIP)"'
            )

        table = Table(
            title="Active Splunk Lab VMs",
            border_style="cyan",
            header_style="bold cyan",
            show_lines=True,
        )
        table.add_column("VM Name", style="bold white")
        table.add_column("Status")
        table.add_column("External IP", style="magenta")

        for item in vm_list:
            nics = item.get("networkInterfaces") or []
            access_configs = (
                nics[0].get("accessConfigs") or []
            ) if nics else []
            nat_ip = (
                access_configs[0].get("natIP", "N/A")
                if access_configs
                else "N/A"
            )
            status = item["status"].lower()
            status_style = "green" if status == "running" else "yellow"
            table.add_row(
                item["name"],
                f"[{status_style}]{status}[/{status_style}]",
                nat_ip,
            )

        console.print()
        console.print(table)
        console.print()


def get_active_lab_label():
    if not STATE_FILE.exists():
        return "[yellow]None[/yellow]"
    try:
        saved = json.loads(STATE_FILE.read_text())
        config_name = Path(saved.get("config", "unknown")).name
        vm_count = len(saved.get("vms", {}))
        return f"[bold green]{config_name}[/bold green] ({vm_count} node(s))"
    except Exception:
        return "[yellow]Unknown[/yellow]"
