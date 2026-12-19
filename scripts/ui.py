from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.rule import Rule

console = Console()


def make_progress():
    return Progress(
        SpinnerColumn(),
        TextColumn("[bold]{task.description}"),
        BarColumn(bar_width=32),
        MofNCompleteColumn(),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        console=console,
        transient=False,
    )


def print_step(step_num, total_steps, title, style="cyan"):
    console.print()
    console.print(
        Rule(
            f"[bold {style}]STEP {step_num}/{total_steps} · {title}[/bold {style}]",
            style=style,
        )
    )
