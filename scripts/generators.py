from collections import defaultdict

from config import INVENTORY_FILE, SETTINGS
from ui import console


def generate_ansible_inventory(data, ip_map, output_path=INVENTORY_FILE):
    """Writes an Ansible inventory.ini file."""
    groups = defaultdict(list)
    for server, details in data.items():
        group_name = details.get("group") or details.get(
            "role") or "splunk_lab"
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
        ]
    )

    output_path.write_text("\n".join(lines).strip() + "\n")
    console.print(
        f"  [green]✓ Ansible inventory written to:[/green] {output_path}")


def generate_mobaxterm_sessions(data, ip_map, topology_name, output_path=None):
    """Writes a MobaXterm .mxtsessions file (flat for single-site, site folders only for multi-site)."""
    output_path = output_path or SETTINGS["mobaxterm_file"]

    unique_sites = {
        details.get("site", "").strip()
        for details in data.values()
        if details.get("site", "").strip()
    }
    is_multisite = len(unique_sites) > 1

    groups = defaultdict(list)
    for server, details in data.items():
        site = details.get("site", "").strip()
        folder = f"{topology_name}\\{site}" if (
            is_multisite and site) else topology_name
        ext_ip = ip_map.get(server, "")
        groups[folder].append((server, ext_ip))

    lines = [
        "[Bookmarks]",
        "SubRep=",
        "ImgNum=42",
    ]

    for idx, (folder, hosts) in enumerate(sorted(groups.items()), start=1):
        lines.append(f"[Bookmarks_{idx}]")
        lines.append(f"SubRep={folder}")
        lines.append("ImgNum=41")

        for server, ext_ip in hosts:
            session_str = (
                f"#109#0%{ext_ip}%22%{SETTINGS['ssh_user']}%%-1%-1%%%%%0%0%0%"
                f"{SETTINGS['ssh_key']}%%-1%0%0%0%%1080%%0%0%1"
                f"#MobaFont%10%0%0%-1%15%236,236,236%30,30,30%180,180,192%0%-1%0%%xterm%-1%0%_Std_Colors_0_%80%24%0%1%-1%<none>%%0%0%-1#0# #-1"
            )
            lines.append(f"{server}={session_str}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n")
    console.print(
        f"  [green]✓ MobaXterm sessions written to:[/green] {output_path}")
