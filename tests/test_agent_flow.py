"""The agent diagram's replays follow each recorded run, and the HTML survives Streamlit's markdown."""
from __future__ import annotations

import re

import pytest

import agent_flow as af

RUNS = af.runs()


def lit(run: dict) -> set[str]:
    """The boxes a run's replay lights up."""
    return {el for el, fx, _ in af.plan(run).effects if fx in ("act", "done", "bad")}


@pytest.mark.parametrize("run_id", sorted(RUNS))
def test_every_replay_follows_its_run(run_id):
    run = RUNS[run_id]
    p = af.plan(run)
    boxes = lit(run)
    assert {"screen", "cp"} <= boxes
    if run["route"] == "blocked":
        assert "refused" in boxes and not boxes & {"sup", "gw", "wr"}
    elif run["route"] == "out_of_scope":
        assert {"sup", "gw", "oos"} <= boxes and not boxes & {"fc", "st", "wr", "chk"}
    else:
        assert {"sup", "gw", "wr", "chk"} <= boxes
        assert ("fc" in boxes) == (run["route"] in ("forecast", "both"))
        assert ("st" in boxes) == (run["route"] in ("staffing", "both"))
    # each time a box starts working it finishes later (the gateway works once per model call)
    for el in boxes:
        steps = [(fx, at) for e, fx, at in p.effects if e == el and fx in ("act", "done", "bad")]
        for (fx, at), (nxt, later) in zip(steps, steps[1:]):
            assert later >= at
            if fx == "act":
                assert nxt in ("done", "bad") and later > at
    assert p.end >= max(at for _, _, at in p.effects)
    assert max((at for el, fx, at in p.effects if el == "cp"), default=0) == max(at for _, _, at in p.effects)


def test_both_specialists_work_at_the_same_time():
    starts = {el: at for el, fx, at in af.plan(RUNS["b01"]).effects if fx == "act"}
    assert starts["fc"] == starts["st"]
    assert "c-st-get_staffing_plan" in lit(RUNS["b01"]) and "c-fc-explain_day" in lit(RUNS["b01"])


def test_a_tool_error_turns_its_chip_red_and_repeat_calls_are_counted():
    effects = af.plan(RUNS["e01"]).effects
    assert ("c-fc-get_forecast", "bad") in {(el, fx) for el, fx, _ in effects}
    f06 = af.plan(RUNS["f06"]).effects
    assert any(el == "c-fc-explain_day-n" and fx == "show" for el, fx, _ in f06)
    assert re.search(r'af-c-fc-explain_day-n">.*?>7</text>', af.diagram(RUNS["f06"]))


@pytest.mark.parametrize("run_id", sorted(RUNS))
def test_the_html_is_safe_inside_markdown(run_id):
    run = RUNS[run_id]
    for block in (af.diagram(run, 4), af.answer(run, 4), af.diagram(run, 4, animate=False), af.answer(run, 4, animate=False)):
        assert "\n\n" not in block          # a blank line would end the HTML block and turn the rest into markdown
        assert "$" not in block              # two dollar signs in one block would render as maths
        assert block.count("<style>") <= 1
    assert "infinite" not in af.diagram(run, 4, animate=False)


@pytest.mark.parametrize("run_id", sorted(RUNS))
def test_the_tool_chips_fit_inside_their_boxes(run_id):
    svg = af.diagram(RUNS[run_id])
    for x, width in re.findall(r'class="af-nd af-chip [^"]+"><rect class="af-s" x="(\d+)" y="\d+" width="(\d+)"', svg):
        assert 372 < int(x) and int(x) + int(width) <= 372 + 320 - 6


def test_the_showcase_covers_every_path_through_the_agent():
    routes = {RUNS[rid]["route"] for rid, _ in af.SHOWCASE}
    assert routes == {"forecast", "staffing", "both", "out_of_scope", "blocked"}
    assert any(c["error"] for rid, _ in af.SHOWCASE for c in RUNS[rid]["tools"])


def test_each_replay_gets_its_own_animation_names():
    first, second = af.diagram(RUNS["f01"], 1), af.diagram(RUNS["f01"], 2)
    assert "afact1" in first and "afact2" in second and "afact1" not in second


def test_the_answer_appears_in_the_writers_window():
    run = RUNS["f01"]
    p = af.plan(run)
    delays = [float(d) for d in re.findall(r'style="animation-delay:([\d.]+)s', af.answer(run, 1))]
    assert delays and p.words[0] <= min(delays) and max(delays) <= p.words[1]
    assert f"took {run['seconds']:.1f} s and cost {run['cost_usd'] * 100:.2f}¢ on gpt-5.4-mini" in af.summary(run)
    assert "returned an error" in af.summary(RUNS["e01"])
    assert "cost nothing" in af.summary(RUNS["x03"]) and "no model called" in af.summary(RUNS["x03"])
