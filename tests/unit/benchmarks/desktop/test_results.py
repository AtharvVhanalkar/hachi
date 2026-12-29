"""Tests for summing up trials and the soak's growth."""

from __future__ import annotations

import pytest

from benchmarks.desktop.processes import Role
from benchmarks.desktop.results import Summary, summarize_soak, summarize_trials
from benchmarks.desktop.sampling import RoleCost
from benchmarks.desktop.scenario import Measurement, Stage, Trial
from benchmarks.desktop.soak import Point, Soak


def _create_trial(app_mb: float, content_mb: float) -> Trial:
    roles = {
        Role.APP: RoleCost(app_mb, app_mb, 1, cpu_percent=2.0, wakeups_per_s=300.0),
        Role.GATEWAY: RoleCost(110.0, 110.0, 1, cpu_percent=1.0, wakeups_per_s=20.0),
    }
    if content_mb:
        roles[Role.CONTENT] = RoleCost(content_mb, content_mb, 1, cpu_percent=1.0, wakeups_per_s=5)
    idle = Measurement(Stage.IDLE, roles, elements=267, discarded=1, load=4.0)
    return Trial(start_seconds=1.5, reopen_seconds=0.4, measurements=(idle,))


def _summarize() -> Summary:
    return summarize_trials([_create_trial(30, 60), _create_trial(28, 70), _create_trial(29, 0)])


def test_the_shell_is_everything_but_the_gateway_in_each_trial() -> None:
    idle = _summarize().stages[Stage.IDLE]

    assert (idle.shell_mb.min, idle.shell_mb.median, idle.shell_mb.max) == (29, 90, 98)
    assert idle.roles[Role.GATEWAY].mean_mb.median == 110.0
    assert idle.roles[Role.CONTENT].mean_mb.min == 0.0
    assert idle.discarded == 3


def test_the_soak_leaves_out_the_growth_of_the_first_third() -> None:
    warm_up = [Point(10 * n, n / 60, {Role.CONTENT: 50.0 + 20 * n}) for n in range(1, 4)]
    later = [Point(10 * n, n / 60, {Role.CONTENT: 110.0 + 0.5 * n}) for n in range(4, 10)]
    at_rest = [Point(90, 1 + n / 60, {Role.CONTENT: 100.0 - 0.1 * n}) for n in range(9)]

    growth = summarize_soak(Soak((*warm_up, *later), tuple(at_rest)))

    assert growth[Role.CONTENT].mb_per_100_turns == pytest.approx(5.0)
    assert growth[Role.CONTENT].mb_per_hour_at_rest == pytest.approx(-6.0)


def test_a_role_without_a_process_all_along_has_no_growth() -> None:
    points = tuple(Point(n, n / 60, {Role.APP: 30.0}) for n in range(1, 7))
    with_helper = Point(7, 7 / 60, {Role.APP: 30.0, Role.OTHER: 5.0})

    assert set(summarize_soak(Soak(points, (*points, with_helper)))) == {Role.APP}
