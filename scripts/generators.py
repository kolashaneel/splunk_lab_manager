from collections import defaultdict
import os
import re

from config import INVENTORY_FILE, SETTINGS
from ui import console

SSH_BLOCK_START = "# >>> SPLUNK_LAB_MANAGER START >>>"
SSH_BLOCK_END = "# <<< SPLUNK_LAB_MANAGER END <<<"

MANAGEMENT_ROLES = {
    "cluster_manager",
    "deployer",
    "deployment_server",
    "license_manager",
    "monitoring_console",
}


def generate_ansible_inventory(data, ip_map, output_path=INVENTORY_FILE):
    """Writes an Ansible inventory.ini file."""
    groups = defaultdict(list)
    for server, details in data.items():
        raw_group = (
            details.get("group") or details.get("role") or "splunk_lab"
        ).strip()
        roles = {r.strip() for r in raw_group.split(",") if r.strip()}

        if roles & MANAGEMENT_ROLES:
            group_name = "managernode"
        else:
            group_name = raw_group

        ext_ip = ip_map.get(server, "")
        groups[group_name].append(f"{server} ansible_host={ext_ip}")

    lines = []
    for group_name, hosts in groups.items():
        lines.append(f"[{group_name}]")
        lines.extend(hosts)
        lines.append("")

    lines.extend(
        [
            "[all:vars]",
            f"ansible_user={SETTINGS['ansible_ssh_user']}",
            f"ansible_ssh_private_key_file={SETTINGS['ansible_ssh_key']}",
            "ansible_ssh_common_args='-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null'",
        ]
    )

    output_path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    console.print(
        f"  [green]✓ Ansible inventory written to:[/green] {output_path}"
    )


def generate_ssh_config(data, ip_map, topology_name, output_path=None):
    """Writes/updates a managed Splunk lab block inside the OpenSSH config file for Tabby."""
    output_path = output_path or SETTINGS["ssh_config_file"]

    is_windows_target = os.name == "nt" or str(output_path).startswith("/mnt/")
    null_hosts = "NUL" if is_windows_target else "/dev/null"

    # Keep IdentityFile unquoted unless it contains spaces (avoids Tabby Windows quote bug)
    ssh_key = SETTINGS["ssh_key"]
    key_entry = f'"{ssh_key}"' if " " in ssh_key else ssh_key

    unique_sites = {
        details.get("site", "").strip()
        for details in data.values()
        if details.get("site", "").strip()
    }
    is_multisite = len(unique_sites) > 1

    grouped = defaultdict(list)
    for server, details in data.items():
        site = details.get("site", "").strip()
        if is_multisite:
            group_key = site or "global"
            if server.lower().startswith(f"{group_key.lower()}-"):
                host_alias = server
            else:
                host_alias = f"{group_key}-{server}"
        else:
            group_key = ""
            host_alias = server

        grouped[group_key].append((host_alias, ip_map.get(server, "")))

    block_lines = [
        SSH_BLOCK_START,
        f"# Topology: {topology_name}",
    ]

    for group_key, hosts in sorted(grouped.items()):
        if group_key:
            block_lines.append("")
            block_lines.append(f"# --- {group_key} ---")

        for host_alias, ext_ip in hosts:
            block_lines.extend(
                [
                    "",
                    f"Host {host_alias}",
                    f"    HostName {ext_ip}",
                    f"    User {SETTINGS['ssh_user']}",
                    "    Port 22",
                    f"    IdentityFile {key_entry}",
                    "    IdentitiesOnly yes",
                    "    StrictHostKeyChecking no",
                    f"    UserKnownHostsFile {null_hosts}",
                ]
            )

    block_lines.extend(["", SSH_BLOCK_END])
    managed_block = "\n".join(block_lines) + "\n"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    existing = output_path.read_text(
        encoding="utf-8") if output_path.exists() else ""

    pattern = re.compile(
        rf"{re.escape(SSH_BLOCK_START)}.*?{re.escape(SSH_BLOCK_END)}\n?",
        re.DOTALL,
    )

    if pattern.search(existing):
        updated = pattern.sub(lambda _: managed_block, existing)
    else:
        prefix = existing.rstrip("\n")
        updated = f"{prefix}\n\n{managed_block}" if prefix else managed_block

    output_path.write_text(updated, encoding="utf-8")
    console.print(
        f"  [green]✓ SSH config updated for Tabby:[/green] {output_path}"
    )


def remove_ssh_config(output_path=None):
    """Removes the managed Splunk lab block from the OpenSSH config file."""
    output_path = output_path or SETTINGS["ssh_config_file"]
    if not output_path.exists():
        return

    existing = output_path.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"\n*{re.escape(SSH_BLOCK_START)}.*?{re.escape(SSH_BLOCK_END)}\n?",
        re.DOTALL,
    )

    if not pattern.search(existing):
        return

    updated = pattern.sub("\n", existing).strip()
    output_path.write_text(
        (updated + "\n") if updated else "", encoding="utf-8")
    console.print(
        f"  [green]✓ Removed Splunk lab hosts from SSH config:[/green] {output_path}"
    )
