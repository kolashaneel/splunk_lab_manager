import sys

from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from config import TOPOLOGIES_DIR, read_config_file
from lab import (
    deploy_lab,
    destroy_existing_lab,
    discover_existing_lab,
    get_active_lab_label,
    show_status,
)
from ui import console
from banner import print_banner


def interactive_menu():
    print_banner()
    while True:
        topologies = (
            sorted(TOPOLOGIES_DIR.glob("*.conf")
                   ) if TOPOLOGIES_DIR.exists() else []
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
            table.add_column("Nodes", style="white")

            for idx, conf_path in enumerate(topologies, start=1):
                try:
                    nodes = list(read_config_file(conf_path).keys())
                    preview = f"{len(nodes)} ({', '.join(nodes)})"
                except Exception as err:
                    preview = f"[red]{err}[/red]"
                table.add_row(str(idx), conf_path.name, preview)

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
                deploy_lab(selected_conf)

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
