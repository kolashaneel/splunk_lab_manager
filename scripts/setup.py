import configparser
from pathlib import Path
import shutil
import subprocess
import sys

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

console = Console()

BASE_DIR = Path(__file__).resolve().parent.parent
SETTINGS_FILE = BASE_DIR / "settings.conf"

GCP_SETUP_GUIDES = [
    (
        "1. GCP Account Creation",
        "https://docs.learnsplunkeasy.workers.dev/Lab%20Environment%20Setup/2.%20GCP%20Setup/1.%20gcp_account_creation/",
    ),
    (
        "2. Create SSH Keys",
        "https://docs.learnsplunkeasy.workers.dev/Lab%20Environment%20Setup/2.%20GCP%20Setup/2.%20create%20SSH%20Keys/",
    ),
    (
        "3. Google Cloud CLI Setup",
        "https://docs.learnsplunkeasy.workers.dev/Lab%20Environment%20Setup/2.%20GCP%20Setup/3.%20google_cloud_cli_setup/",
    ),
]

ANSIBLE_SETUP_GUIDE = (
    "How to Setup Ansible",
    "https://docs.learnsplunkeasy.workers.dev/Lab%20Environment%20Setup/4.%20Ansible%20Setup/How%20to%20Setup%20Ansible/",
)

DEFAULTS = {
    "ansible_settings": {
        "ansible_ssh_user": "ansible_user",
        "ansible_ssh_key": "~/.ssh/gcp_ansible_key",
    },
    "mobxterm_settings": {
        "mobxterm_session_file_path": "/mnt/c/mobxterm_sessions",
    },
    "ssh_settings": {
        "ssh_user": "ssck",
        "ssh_key": r"C:\Users\shaneel\.ssh\gcp_shaneelsaichandrakolaobs1",
    },
}


def run_check(cmd):
    """Runs a quick shell check and returns (success, first_line_output)."""
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        out = res.stdout.strip().splitlines()
        return True, out[0].strip() if out else ""
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False, ""


def check_prerequisites():
    """Checks for gcloud CLI, GCP auth/project, and Ansible."""
    table = Table(
        title="Environment Prerequisites",
        border_style="cyan",
        header_style="bold cyan",
        show_lines=True,
    )
    table.add_column("Tool / Check", style="bold white")
    table.add_column("Status")
    table.add_column("Details", style="dim")

    has_issues = False
    gcp_missing = False
    ansible_missing = False

    # 1. Google Cloud CLI
    if shutil.which("gcloud"):
        ok, version = run_check(["gcloud", "--version"])
        table.add_row(
            "GCP CLI (gcloud)",
            "[bold green]✓ Installed[/bold green]" if ok else "[bold red]✗ Error[/bold red]",
            version or "Found in PATH",
        )

        # Active GCP Account
        _, account = run_check(
            ["gcloud", "auth", "list", "--filter=status:ACTIVE", "--format=value(account)"]
        )
        if account:
            table.add_row("GCP Auth", "[bold green]✓ Active[/bold green]", account)
        else:
            has_issues = True
            table.add_row(
                "GCP Auth",
                "[bold yellow]! Not Logged In[/bold yellow]",
                "Run: gcloud auth login",
            )

        # Active GCP Project
        _, project = run_check(["gcloud", "config", "get-value", "project"])
        if project and project != "(unset)":
            table.add_row("GCP Project", "[bold green]✓ Set[/bold green]", project)
        else:
            has_issues = True
            table.add_row(
                "GCP Project",
                "[bold yellow]! Not Set[/bold yellow]",
                "Run: gcloud config set project <PROJECT_ID>",
            )
    else:
        has_issues = True
        gcp_missing = True
        table.add_row(
            "GCP CLI (gcloud)",
            "[bold red]✗ Missing[/bold red]",
            "See GCP setup guides below",
        )
        table.add_row("GCP Auth", "[dim]— Skipped[/dim]", "")
        table.add_row("GCP Project", "[dim]— Skipped[/dim]", "")

    # 2. Ansible
    if shutil.which("ansible"):
        ok, version = run_check(["ansible", "--version"])
        table.add_row(
            "Ansible",
            "[bold green]✓ Installed[/bold green]" if ok else "[bold red]✗ Error[/bold red]",
            version or "Found in PATH",
        )
    else:
        has_issues = True
        ansible_missing = True
        table.add_row(
            "Ansible",
            "[bold red]✗ Missing[/bold red]",
            "See Ansible setup guide below",
        )

    console.print()
    console.print(table)

    # Show relevant setup guides if either tool is missing
    guide_lines = []
    if gcp_missing:
        guide_lines.append("[bold yellow]GCP CLI Setup Guides:[/bold yellow]")
        for title, url in GCP_SETUP_GUIDES:
            guide_lines.append(f"  • [bold]{title}:[/bold] [cyan underline]{url}[/cyan underline]")

    if ansible_missing:
        if guide_lines:
            guide_lines.append("")
        title, url = ANSIBLE_SETUP_GUIDE
        guide_lines.append("[bold yellow]Ansible Setup Guide:[/bold yellow]")
        guide_lines.append(f"  • [bold]{title}:[/bold] [cyan underline]{url}[/cyan underline]")

    if guide_lines:
        console.print()
        console.print(
            Panel(
                "\n".join(guide_lines),
                title="[bold red]Required Setup Guides[/bold red]",
                border_style="yellow",
                padding=(1, 2),
            )
        )

    if has_issues:
        console.print(
            "\n[yellow]Some prerequisites are missing or unconfigured.[/yellow]"
        )
        if not Confirm.ask("Continue configuring settings.conf anyway?", default=True):
            console.print("[yellow]Setup cancelled.[/yellow]")
            sys.exit(0)


def load_existing_defaults():
    """Loads current settings.conf values as defaults if the file exists."""
    values = {section: dict(opts) for section, opts in DEFAULTS.items()}
    if not SETTINGS_FILE.exists():
        return values

    cp = configparser.ConfigParser(interpolation=None)
    cp.read(SETTINGS_FILE)
    for section, opts in values.items():
        if cp.has_section(section):
            for key in opts:
                if cp.has_option(section, key):
                    values[section][key] = cp.get(section, key).strip()
    return values


def setup_settings():
    console.print(
        Panel(
            f"[bold]Target file:[/bold] {SETTINGS_FILE}\n"
            "[dim]Press Enter to keep the default value shown in brackets.[/dim]",
            title="[bold cyan]SPLUNK LAB · SETTINGS SETUP[/bold cyan]",
            border_style="cyan",
        )
    )

    check_prerequisites()

    defaults = load_existing_defaults()
    new_config = configparser.ConfigParser(interpolation=None)

    try:
        console.print("\n[bold green][ansible_settings][/bold green]")
        new_config["ansible_settings"] = {
            "ansible_ssh_user": Prompt.ask(
                "  Ansible SSH user",
                default=defaults["ansible_settings"]["ansible_ssh_user"],
            ).strip(),
            "ansible_ssh_key": Prompt.ask(
                "  Ansible SSH private key path",
                default=defaults["ansible_settings"]["ansible_ssh_key"],
            ).strip(),
        }

        console.print("\n[bold green][mobxterm_settings][/bold green]")
        new_config["mobxterm_settings"] = {
            "mobxterm_session_file_path": Prompt.ask(
                "  MobaXterm sessions folder path",
                default=defaults["mobxterm_settings"]["mobxterm_session_file_path"],
            ).strip(),
        }

        console.print("\n[bold green][ssh_settings][/bold green]")
        new_config["ssh_settings"] = {
            "ssh_user": Prompt.ask(
                "  SSH user (MobaXterm)",
                default=defaults["ssh_settings"]["ssh_user"],
            ).strip(),
            "ssh_key": Prompt.ask(
                "  SSH private key path (Windows path for MobaXterm)",
                default=defaults["ssh_settings"]["ssh_key"],
            ).strip(),
        }
    except (KeyboardInterrupt, EOFError):
        console.print("\n[yellow]Setup cancelled.[/yellow]")
        sys.exit(0)

    # Preview table before writing
    table = Table(title="Settings Preview", border_style="cyan", show_lines=True)
    table.add_column("Section", style="bold cyan")
    table.add_column("Key", style="bold white")
    table.add_column("Value", style="green")

    for section in new_config.sections():
        for key, val in new_config.items(section):
            table.add_row(section, key, val)

    console.print()
    console.print(table)

    if not Confirm.ask(f"\nSave to [bold]{SETTINGS_FILE}[/bold]?", default=True):
        console.print("[yellow]Aborted. No changes were written.[/yellow]")
        return

    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with SETTINGS_FILE.open("w", encoding="utf-8") as f:
        new_config.write(f)

    console.print(f"\n[bold green]✓ Settings saved to {SETTINGS_FILE}[/bold green]")


if __name__ == "__main__":
    setup_settings()