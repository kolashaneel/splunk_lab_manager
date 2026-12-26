import platform
import os
import sys

# Resolve the absolute path to the local 'lib' folder
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB_DIR = os.path.join(BASE_DIR, "lib")

if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

from rich.align import Align
from rich.console import Group
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from ui import console

SPLUNK_LOGO = r"""   ____  ____  _     _   _ _   _ _  __     _        _    ____  
  / ___||  _ \| |   | | | | \ | | |/ /    | |      / \  | __ ) 
  \___ \| |_) | |   | | | |  \| | ' /     | |     / _ \ |  _ \ 
   ___) |  __/| |___| |_| | |\  | . \     | |___ / ___ \| |_) |
  |____/|_|   |_____|\___/|_| \_|_|\_\    |_____/_/   \_\____/ """

MANAGER_LOGO = r"""        __  __    _    _   _    _    ____ _____ ____  
       |  \/  |  / \  | \ | |  / \  / ___| ____|  _ \ 
       | |\/| | / _ \ |  \| | / _ \| |  _|  _| | |_) |
       | |  | |/ ___ \| |\  |/ ___ \ |_| | |___|  _ < 
       |_|  |_/_/   \_\_| \_/_/   \_\____|_____|_| \_\ """

MASCOT = r"""            ,%%%%%%%%,
          ,%%/\%%%%/\%%
         ,%%%\c "" J/%%%
%.       %%%%/ o  o \%%%
`%%.     %%%%    _  |%%%
 `%%     `%%%%(__Y__)%%'
 //       ;%%%%`\-/%%%'
((       /  `%%%%%%%'
 \\    .'          |
  \\  /       \  | |
   \\/         ) | |
    \         /_ | |__
    (___________)))))))"""


def print_banner():
    info_table = Table.grid(padding=(0, 1))
    info_table.add_column(style="bold white", justify="right")
    info_table.add_column(style="white")

    info_table.add_row("Author :", "Shaneel Sai Chandra Kola")
    info_table.add_row("Platform :", "Google Cloud Engine")
    info_table.add_row("Tools :", "Startup Script · Tabby (SSH Config)")
    info_table.add_row("Host OS :", platform.system())
    info_table.add_row(
        "Status :", "[bold green]● Ready to Deploy[/bold green]")

    info_card = Panel(
        info_table,
        title="[bold green]SPLUNK GCP LAB MANAGER[/bold green]",
        border_style="cyan",
        padding=(1, 2),
    )

    body = Table.grid(padding=(0, 3))
    body.add_column(vertical="middle")
    body.add_column(vertical="middle")
    body.add_row(Text(MASCOT, style="bold yellow"), info_card)

    content = Group(
        Align.center(Text(SPLUNK_LOGO, style="bold green")),
        Align.center(Text(MANAGER_LOGO, style="bold cyan")),
        Rule(style="dim"),
        Align.center(body),
    )

    console.print(Panel(content, border_style="cyan", padding=(1, 2)))
