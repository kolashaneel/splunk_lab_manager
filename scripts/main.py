import sys
import os

# Resolve the absolute path to the local 'lib' folder
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB_DIR = os.path.join(BASE_DIR, "lib")

if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)


from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from banner import print_banner
from config import TOPOLOGIES_DIR, is_uf_node, read_config_file
from lab import (
    deploy_lab,
    destroy_existing_lab,
    discover_existing_lab,
    get_active_lab_label,
    show_status,
)
from splunk_url import get_all_splunk_versions, get_all_uf_versions
from ui import console


def prompt_product_install(product_name, fetch_fn, node_count, preferred_version=""):
    """Asks whether to install a Splunk product via startup script and picks a version."""
    if not Confirm.ask(
        f"[cyan]Install {product_name} on {node_count} node(s) via startup script?[/cyan]",
        default=True,
    ):
        return False, "", ""

    versions = []
    try:
        with console.status(f"[cyan]Fetching {product_name} releases...[/cyan]"):
            versions = list(fetch_fn().items())
    except Exception as err:
        console.print(
            f"  [yellow]Could not fetch {product_name} version list ({err}).[/yellow]"
        )

    if versions:
        display_versions = versions[:10]
        default_idx = 1

        # Match Enterprise version automatically for UF when available
        if preferred_version:
            for idx, (ver, _) in enumerate(display_versions, start=1):
                if ver == preferred_version:
                    default_idx = idx
                    break

        table = Table(
            title=f"Available {product_name} Releases",
            border_style="dim",
            header_style="bold cyan",
            show_lines=False,
        )
        table.add_column("#", style="bold cyan", width=4)
        table.add_column("Version", style="bold white")
        table.add_column("Archive", style="dim")

        for idx, (ver, url) in enumerate(display_versions, start=1):
            tags = []
            if idx == 1:
                tags.append("[green]latest[/green]")
            if preferred_version and ver == preferred_version:
                tags.append("[cyan]matches Enterprise[/cyan]")
            tag_str = f" ({', '.join(tags)})" if tags else ""
            table.add_row(str(idx), f"{ver}{tag_str}", url.rsplit("/", 1)[-1])

        console.print()
        console.print(table)
        console.print(
            f"[dim]Options: enter a number (default {default_idx}), [bold]c[/bold] for custom/GCS URL, "
            "or [bold]a[/bold] to auto-resolve on each VM.[/dim]"
        )

        while True:
            pick = Prompt.ask(
                f"Select {product_name} version", default=str(default_idx)
            ).strip().lower()
            if pick.isdigit() and 1 <= int(pick) <= len(display_versions):
                ver, url = display_versions[int(pick) - 1]
                console.print(
                    f"  [green]✓ Selected {product_name} {ver}[/green]")
                return True, url, ver
            if pick == "c":
                custom_url = Prompt.ask(
                    f"Enter direct {product_name} .tgz / .tar.gz or gs:// URL"
                ).strip()
                if custom_url:
                    return True, custom_url, ""
                console.print("  [red]URL cannot be empty.[/red]")
            elif pick == "a":
                return True, "", ""
            else:
                console.print("[red]Invalid choice.[/red]")

    custom_url = Prompt.ask(
        f"Enter direct {product_name} .tgz URL (leave blank to auto-resolve on each VM)",
        default="",
    ).strip()
    return True, custom_url, ""


def interactive_menu():
    print_banner()
    while True:
        topologies = (
            sorted(TOPOLOGIES_DIR.glob("*.conf"))
            if TOPOLOGIES_DIR.exists()
            else []
        )

        console.print()
        console.print(
            Panel(
                f"[bold]Active Lab:[/bold] {get_active_lab_label()}",
                title="[bold cyan]SPLUNK GCP LAB MANAGER[/bold cyan]",
                border_style="cyan",
            )
        )

        if not topologies:
            console.print(
                f"[yellow]No .conf files found in {TOPOLOGIES_DIR}[/yellow]"
            )
        else:
            table = Table(
                border_style="dim", header_style="bold white", show_lines=True
            )
            table.add_column("#", style="bold cyan", width=4)
            table.add_column("Topology", style="cyan")
            table.add_column("No. of Nodes", style="cyan")
            table.add_column("Nodes", style="white")

            for idx, conf_path in enumerate(topologies, start=1):
                try:
                    nodes = list(read_config_file(conf_path).keys())
                    no_of_nodes = f"{len(nodes)}"
                    preview = f"({', '.join(nodes)})"
                except Exception as err:
                    preview = f"[red]{err}[/red]"
                topology_name = (conf_path.stem.replace("_", " "))[2::]
                table.add_row(str(idx), topology_name,no_of_nodes,preview)

            console.print(table)

        console.print(
            "[bold]Actions:[/bold]  "
            "[bold cyan]\\[s][/bold cyan] Status & IPs   "
            "[bold red]\\[d][/bold red] Destroy Lab   "
            "[bold yellow]\\[q][/bold yellow] Quit"
        )

        try:
            choice = Prompt.ask(
                "\n[bold]Enter your choice[/bold]").strip().lower()
        except (KeyboardInterrupt, EOFError):
            console.print("\n[yellow]Exiting Lab Manager.[/yellow]")
            sys.exit(0)

        try:
            if choice == "q":
                console.print("[yellow]Exiting Lab Manager.[/yellow]")
                break

            elif choice == "s":
                show_status()

            elif choice == "d":
                if Confirm.ask(
                    "[red]Destroy all active lab VMs and static IPs?[/red]",
                    default=False,
                ):
                    destroy_existing_lab()
                else:
                    console.print("  [yellow]Teardown cancelled.[/yellow]")

            elif choice.isdigit() and 1 <= int(choice) <= len(topologies):
                selected_conf = topologies[int(choice) - 1]
                existing_vms, existing_ips = discover_existing_lab()
                if existing_vms or existing_ips:
                    msg = (
                        f"[yellow]Found {len(existing_vms)} VM(s) and {len(existing_ips)} IP(s). "
                        f"Tear down and deploy '{selected_conf.name}'?[/yellow]"
                    )
                    if not Confirm.ask(msg, default=False):
                        console.print(
                            "  [yellow]Deployment cancelled.[/yellow]")
                        continue

                topology_data = read_config_file(selected_conf)
                enterprise_count = sum(
                    1 for srv, det in topology_data.items() if not is_uf_node(srv, det)
                )
                uf_count = len(topology_data) - enterprise_count

                install_enterprise, splunk_tar_url, ent_ver = (False, "", "")
                if enterprise_count:
                    install_enterprise, splunk_tar_url, ent_ver = prompt_product_install(
                        "Splunk Enterprise",
                        get_all_splunk_versions,
                        enterprise_count,
                    )

                install_uf, uf_tar_url, _ = (False, "", "")
                if uf_count:
                    install_uf, uf_tar_url, _ = prompt_product_install(
                        "Splunk Universal Forwarder",
                        get_all_uf_versions,
                        uf_count,
                        preferred_version=ent_ver,
                    )

                deploy_lab(
                    selected_conf,
                    install_enterprise=install_enterprise,
                    splunk_tar_url=splunk_tar_url,
                    install_uf=install_uf,
                    uf_tar_url=uf_tar_url,
                )

            else:
                console.print(
                    "[red]Invalid selection. Choose a topology number, 's', 'd', or 'q'.[/red]"
                )

        except (RuntimeError, ValueError, FileNotFoundError, TimeoutError) as e:
            console.print(
                Panel(f"[bold red]{e}[/bold red]",
                      title="Error", border_style="red")
            )


if __name__ == "__main__":
    interactive_menu()
