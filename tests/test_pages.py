"""Every page loads, and every button, pill and select on it works, run through Streamlit's AppTest.

Each click gets a fresh session, the way a visitor arrives. The home page asks GitHub for repos and READMEs;
when GitHub is unreachable the app falls back to projects.json, so these tests pass offline too.
The planner's sliders are left out: each change re-solves its programs, which takes seconds per move.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import TESTING_KEY

APP = str(Path(__file__).resolve().parent.parent / "streamlit_app.py")
PAGES = {  # page file -> what it's called in test ids
    None: "home",
    "app_pages/ask.py": "ask",
    "app_pages/agent_runs.py": "agent-runs",
    "app_pages/container_planner.py": "container-planner",
    "app_pages/fleet_architecture.py": "fleet-architecture",
    "app_pages/power_test.py": "power-test",
}


def open_page(page: str | None) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()  # st.navigation registers the pages; a custom url_path only resolves after this first run
    if page:
        at.switch_page(page).run()
    return at


def errors(at: AppTest) -> list[str]:
    return [e.value for e in at.exception]


def pick_pill(at: AppTest, group: int, option: int) -> None:
    """Select a pill by position. AppTest sets pills by value, and each page formats its own values, so the
    test swaps in an identity format function and selects the label shown on screen."""
    pills = at.get("button_group")[group]
    label = pills.proto.options[option].content
    at.session_state[TESTING_KEY][pills.id] = lambda value: value
    pills.set_value(label if pills._is_single_select else [label])


def inventory():
    """(page, kind, index, label) for every control on every page, read from one run of each page."""
    for page, name in PAGES.items():
        at = open_page(page)
        for i, button in enumerate(at.button):
            yield pytest.param(page, "button", i, None, id=f"{name}: button {button.label[:40]}")
        for g, pills in enumerate(at.get("button_group")):
            for k, option in enumerate(pills.proto.options):
                yield pytest.param(page, "pill", g, k, id=f"{name}: pill {option.content[:40]}")
        for kind in ("selectbox", "radio"):
            for i, widget in enumerate(getattr(at, kind)):
                for option in list(widget.options)[1:]:
                    yield pytest.param(page, kind, i, option, id=f"{name}: {widget.label[:30]} = {option[:30]}")


@pytest.mark.parametrize("page", PAGES, ids=PAGES.values())
def test_page_loads(page):
    at = open_page(page)
    assert not errors(at)
    assert at.markdown, "the page drew nothing"


@pytest.mark.parametrize("page,kind,index,choice", list(inventory()))
def test_control_works(page, kind, index, choice):
    at = open_page(page)
    if kind == "button":
        at.button[index].click().run()
    elif kind == "pill":
        pick_pill(at, index, choice)
        at.run()
    else:
        getattr(at, kind)[index].set_value(choice).run()
    assert not errors(at)


def test_follow_up_shows_the_second_answer():
    at = open_page(None)
    follow = next(b for b in at.button if b.label.startswith("Follow up"))
    question = follow.label.split("“", 1)[1].rstrip("”")
    follow.click().run()
    assert not errors(at)
    assert not any(b.label.startswith("Follow up") for b in at.button), "the button should give way to the answer"
    assert any(question in m.value for m in at.markdown), "the follow-up question should appear as a turn"

