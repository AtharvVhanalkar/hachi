"""The most that the app may cost, and the check that a run stays within it."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from benchmarks.desktop.processes import Role
from benchmarks.desktop.results import Summary
from benchmarks.desktop.soak import Growth


@dataclass(frozen=True, slots=True)
class Budget:
    """The most that one figure may be, as the median of the trials."""

    figure: str
    limit: float


# A limit is the highest of at least three trials plus 10%, rounded up, because the load of the
# computer moves a median less than that. A figure with fewer trials has no budget. Four trials at
# idle gave 143-159 MB for the shell, 57-59 MB for the page, 110-112 MB for the gateway, and
# 2.0-3.8% of a CPU core. The page's budget is the one that notices a second page process: the
# shell also holds WebKit's drawing memory, which changes by more than such a process costs.
BUDGETS = (
    Budget("idle: shell MB", 176),
    Budget("idle: content MB", 65),
    Budget("idle: content processes", 1),
    Budget("idle: gateway MB", 124),
    Budget("idle: shell CPU %", 4.3),
)


def collect_figures(app: Summary | None, soak: Mapping[Role, Growth] | None) -> dict[str, float]:
    """Return the figures that can have a budget, by name."""
    figures = {}
    if app is not None:
        if app.start_seconds and app.reopen_seconds:
            figures["start: seconds"] = app.start_seconds.median
            figures["reopen: seconds"] = app.reopen_seconds.median
        for stage, found in app.stages.items():
            shell = [cost for role, cost in found.roles.items() if role != Role.GATEWAY]
            figures[f"{stage}: shell MB"] = found.shell_mb.median
            figures[f"{stage}: gateway MB"] = found.roles[Role.GATEWAY].mean_mb.median
            if Role.CONTENT in found.roles:
                content = found.roles[Role.CONTENT]
                figures[f"{stage}: content MB"] = content.mean_mb.median
                figures[f"{stage}: content processes"] = content.processes.median
            figures[f"{stage}: shell CPU %"] = sum(cost.cpu_percent.median for cost in shell)
    for role, growth in (soak or {}).items():
        figures[f"soak: {role} MB per 100 turns"] = growth.mb_per_100_turns
        figures[f"soak: {role} MB per hour at rest"] = growth.mb_per_hour_at_rest
    return figures


def find_excesses(figures: Mapping[str, float], budgets: Sequence[Budget]) -> list[str]:
    """Return a line for each figure that is over its budget. Figures not measured don't count."""
    return [
        f"{budget.figure}: {figures[budget.figure]:.2f} is over the budget of {budget.limit:g}"
        for budget in budgets
        if figures.get(budget.figure, 0.0) > budget.limit
    ]
