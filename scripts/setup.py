import configparser
from pathlib import Path
import shutil
import subprocess

import os
import sys

# Resolve the absolute path to the local 'lib' folder
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB_DIR = os.path.join(BASE_DIR, "lib")

if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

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

DEFAULTS = {
    "ssh_settings": {
        "ssh_config_path": r"C:\Users\<user>\.ssh\config",
        "ssh_user": "gcp_user",
        "ssh_key": r"C:\Users\<user>\.ssh\<private_key>",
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
    """Checks for gcloud CLI and GCP auth/project."""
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

    if shutil.which("gcloud"):
        ok, version = run_check(["gcloud", "--version"])
        table.add_row(
            "GCP CLI (gcloud)",
            "[bold green]✓ Installed[/bold green]" if ok else "[bold red]✗ Error[/bold red]",
            version or "Found in PATH",
        )

        _, account = run_check(
            ["gcloud", "auth", "list", "--filter=status:ACTIVE",
                "--format=value(account)"]
        )
        if account:
            table.add_row(
                "GCP Auth", "[bold green]✓ Active[/bold green]", account)
        else:
            has_issues = True
            table.add_row(
                "GCP Auth",
                "[bold yellow]! Not Logged In[/bold yellow]",
                "Run: gcloud auth login",
            )

        _, project = run_check(["gcloud", "config", "get-value", "project"])
        if project and project != "(unset)":
            table.add_row(
                "GCP Project", "[bold green]✓ Set[/bold green]", project)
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

    console.print()
    console.print(table)

    if gcp_missing:
        guide_lines = ["[bold yellow]GCP CLI Setup Guides:[/bold yellow]"]
        for title, url in GCP_SETUP_GUIDES:
            guide_lines.append(
                f"  • [bold]{title}:[/bold] [cyan underline]{url}[/cyan underline]"
            )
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
        console.print("\n[bold green][ssh_settings][/bold green]")

        def to_wsl_path(path):
            """Convert a Windows drive path to its WSL /mnt/<drive> form."""
            path = path.strip()
            if len(path) >= 3 and path[1] == ':' and path[2] in "\\/":
                drive = path[0].lower()
                remainder = path[3:].replace("\\", "/")
                return f"/mnt/{drive}/{remainder}"
            return path

        def to_windows_path(path):
            """Convert a WSL /mnt/<drive>/ path to a Windows path for prompting."""
            path = path.strip()
            if (
                path.startswith("/mnt/")
                and len(path) > 7
                and path[5].isalpha()
                and path[6] == '/'
            ):
                return f"{path[5].upper()}:\\" + path[7:].replace("/", "\\")
            return path

        ssh_config_default = to_windows_path(
            defaults["ssh_settings"]["ssh_config_path"]
        )
        ssh_config_path = Prompt.ask(
            "  SSH config file path (Windows path, e.g. C:\\Users\\<user>\\.ssh\\config)",
            default=ssh_config_default,
        ).strip().replace('"', '').replace("'", '')

        new_config["ssh_settings"] = {
            "ssh_config_path": to_wsl_path(ssh_config_path),
            "ssh_user": Prompt.ask(
                "  SSH user (Tabby / OpenSSH)",
                default=defaults["ssh_settings"]["ssh_user"],
            ).strip(),
            "ssh_key": Prompt.ask(
                "  SSH private key path (Windows path for Tabby)",
                default=defaults["ssh_settings"]["ssh_key"],
            ).strip().replace('"', '').replace("'", ''),
        }
    except (KeyboardInterrupt, EOFError):
        console.print("\n[yellow]Setup cancelled.[/yellow]")
        sys.exit(0)

    table = Table(title="Settings Preview",
                  border_style="cyan", show_lines=True)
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

    console.print(
        f"\n[bold green]✓ Settings saved to {SETTINGS_FILE}[/bold green]")


if __name__ == "__main__":
    setup_settings()
