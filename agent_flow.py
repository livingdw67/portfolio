"""The park agent as a diagram that lights up step by step as a recorded run goes through it.

Used by the home page (the section under the principles) and app_pages/agent_runs.py. The runs are the agent's
30 graded test runs in app_pages/agent_runs.json (scripts/export_agent_runs.py). Nothing here calls a model: a run is
replayed with CSS animations from one render, so a click costs nothing and nothing waits on the server while it
plays. The replay keeps a fixed pace; each run's recorded time and cost show at the end.

The boxes follow the agent's harness (park-crowd-forecast, agent/park_agent/harness.py): input screen, supervisor,
one or both specialists with their tools, writer, number check and checkpoint, with every model call going through
one gateway. A blocked question stops at the screen and an out-of-scope one gets a fixed reply from the supervisor.
"""
from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

RUNS_FILE = Path(__file__).parent / "app_pages" / "agent_runs.json"
CODE = "https://github.com/livingdw67/park-crowd-forecast/tree/main/agent"

# The home page's questions, one for each path through the agent: (run id, pill label)
SHOWCASE = [("f01", "Forecast"), ("s04", "Staffing what-if"), ("b01", "Both specialists"),
            ("e01", "A date it can't cover"), ("o03", "Another park"), ("x03", "Injection attempt")]

SPECIALIST_TOOLS = {"forecast": ("get_forecast", "explain_day", "get_epic_impact"),
                    "staffing": ("get_staffing_plan", "what_if", "get_forecast")}
BOXES = {"forecast": "fc", "staffing": "st"}   # specialist -> its box in the diagram
ROUTE_LABELS = {"forecast": "→ forecast analyst", "staffing": "→ staffing planner",
                "both": "→ both, in parallel", "out_of_scope": "→ out of scope"}

FONT = "'Segoe UI','Open Sans',Helvetica,Arial,sans-serif"
MONO = "'Cascadia Code',Consolas,Menlo,monospace"
TEAL, CORAL = "#5fc4c0", "#e5736b"
W, H = 1100, 446

# Replay pace, in seconds
SCREEN, ROUTE, BRANCH, LEAD, TAIL, CHECK, SAVE, GAP = 0.55, 1.0, 0.45, 0.3, 0.3, 0.6, 0.45, 0.15
PER_TOOL_MAX, TOOLS_MAX = 0.45, 2.2   # one tool call every 0.45 s, squeezed so a long run's calls take 2.2 s at most
WORD, WRITE_MIN, WRITE_MAX = 0.035, 1.2, 3.0


@cache
def runs() -> dict[str, dict]:
    data = json.loads(RUNS_FILE.read_text(encoding="utf-8"))
    return {r["id"]: r for r in data["results"]}


# ----------------------------------------------------------------------------- the timeline of one run
@dataclass
class Plan:
    """What changes when, in seconds from the click. Each effect is (element, effect, start)."""
    effects: list = field(default_factory=list)
    words: tuple[float, float] | None = None   # the writer's window: answer words appear across it
    reply_at: float | None = None              # a fixed reply or a refusal appears at once
    check_at: float | None = None              # the answer's numbers get marked
    end: float = 0.0

    def node(self, name: str, start: float, end: float, outcome: str = "done") -> None:
        self.effects += [(name, "act", start), (name, outcome, end)]

    def add(self, name: str, effect: str, at: float) -> None:
        self.effects.append((name, effect, at))


def chip_name(specialist: str, tool: str) -> str:
    return f"c-{BOXES[specialist]}-{tool}"


def plan(run: dict) -> Plan:
    """The replay of one recorded run: which boxes light up, in what order, and how they end."""
    p = Plan()
    route = run["route"]
    t = 0.1
    if route == "blocked":
        p.node("screen", t, t + SCREEN, "bad")
        t += SCREEN
        p.add("e-ref", "draw", t)
        p.node("refused", t + GAP, t + GAP + BRANCH, "bad")
        p.reply_at = t + GAP
        t += GAP + BRANCH
    else:
        p.node("screen", t, t + SCREEN)
        t += SCREEN
        p.add("e-sup", "draw", t)
        sup0, sup1 = t + GAP, t + GAP + ROUTE
        p.node("sup", sup0, sup1)
        p.node("gw", sup0 + 0.1, sup1 - 0.1)
        p.add("t-model", "show", sup0 + 0.2)
        p.add("t-route", "show", sup1 - 0.15)
        t = sup1
        if route == "out_of_scope":
            p.add("e-oos", "draw", t)
            p.node("oos", t + GAP, t + GAP + BRANCH)
            p.reply_at = t + GAP
            t += GAP + BRANCH
        else:
            t = _specialists(p, run, t)   # also draws the edges into the writer
            words = len(run["answer"].split())
            w0 = t + GAP
            w1 = w0 + min(max(words * WORD, WRITE_MIN), WRITE_MAX)
            p.node("wr", w0, w1)
            p.node("gw", w0, w1)
            p.words = (w0 + 0.1, w1)
            p.add("e-chk", "draw", w1)
            grounded = run["checks"].get("grounded")
            p.node("chk", w1 + GAP, w1 + GAP + CHECK, "bad" if grounded is False else "done")
            p.check_at = w1 + GAP + 0.2
            t = w1 + GAP + CHECK
            p.add("e-out", "draw", t)
            p.add("t-out", "show", t)
            p.add("e-cp", "draw", t)
    p.node("cp", t + GAP, t + GAP + SAVE)
    p.end = t + GAP + SAVE
    return p


def _specialists(p: Plan, run: dict, t: float) -> float:
    """Light one or both specialists from time t (in parallel when both); returns when the last one finishes."""
    names = ["forecast", "staffing"] if run["route"] == "both" else [run["route"]]
    calls = {n: [c for c in run["tools"] if c["specialist"] == n] for n in names}
    step = min(PER_TOOL_MAX, TOOLS_MAX / max(1, *(len(c) for c in calls.values())))
    start = t + GAP
    ends = []
    for name in names:
        box = BOXES[name]
        p.add(f"e-{box}", "draw", t)
        p.add(f"e-{box}w", "draw", start + LEAD + len(calls[name]) * step + TAIL)
        seen: dict[str, list] = {}
        for i, call in enumerate(calls[name]):
            if call["tool"] not in SPECIALIST_TOOLS[name]:
                continue
            at = start + LEAD + i * step
            state = seen.setdefault(call["tool"], [0, False])
            state[0] += 1
            if call["error"] and not state[1]:
                p.add(chip_name(name, call["tool"]), "bad", at)
                state[1] = True
            elif state[0] == 1:
                p.add(chip_name(name, call["tool"]), "done", at)
            if state[0] > 1:
                p.add(chip_name(name, call["tool"]) + "-n", "show", at)
        end = start + LEAD + len(calls[name]) * step + TAIL
        p.node(box, start, end)
        ends.append(end)
    finish = max(ends)
    p.node("gw", start, finish)
    return finish


def tool_counts(run: dict) -> dict[str, int]:
    """How many times each specialist called each tool, keyed by chip element."""
    counts: dict[str, int] = {}
    for c in run["tools"]:
        key = chip_name(c["specialist"], c["tool"])
        counts[key] = counts.get(key, 0) + 1
    return counts


# ----------------------------------------------------------------------------- CSS
# Each effect is a pair of keyframes: one for the element's group (opacity, glow), one for its box (stroke, fill).
GROUP = {
    "dim": "to{opacity:.28}",
    "act": f"from{{opacity:1;filter:drop-shadow(0 0 1px {TEAL})}}to{{opacity:1;filter:drop-shadow(0 0 9px {TEAL})}}",
    "done": "to{opacity:1;filter:none}",
    "bad": f"to{{opacity:1;filter:drop-shadow(0 0 5px {CORAL})}}",
    "show": "to{opacity:1}",
    "draw": "from{opacity:1;stroke-dashoffset:1}to{opacity:1;stroke-dashoffset:0}",
}
BOX = {
    "act": f"to{{stroke:{TEAL};stroke-width:2.4px;fill:#1f3d58}}",
    "done": f"to{{stroke:{TEAL};stroke-width:1.6px;fill:#15383f}}",
    "bad": f"to{{stroke:{CORAL};stroke-width:2px;fill:#3a2329}}",
}
LENGTH = {"dim": 0.3, "act": 0.7, "done": 0.3, "bad": 0.3, "show": 0.3, "draw": 0.35}


def css(p: Plan, n: int, animate: bool = True) -> str:
    """The run's animations, scoped to .af-r{n}. Unique keyframe names make every new run replay from the start.
    With animate=False everything jumps to how the run ended."""
    effects = p.effects if animate else [(el, fx, 0.0) for el, fx, _ in p.effects if fx != "act"]

    def entry(name: str, fx: str, at: float, box: bool = False) -> str:
        if not animate:
            return f"af{'B' if box else ''}{fx}{n} .01s linear 0s forwards"
        if fx == "act" and not box:
            return f"afact{n} {LENGTH['act']}s ease-in-out {at:.2f}s infinite alternate"
        return f"af{'B' if box else ''}{fx}{n} {LENGTH[fx] if not box else .25}s ease-out {at:.2f}s forwards"

    by_el: dict[str, list] = {}
    for el, fx, at in effects:
        by_el.setdefault(el, []).append((fx, at))
    scope = f".af-r{n}"
    rules = [f"@keyframes af{fx}{n}{{{body}}}" for fx, body in GROUP.items()]
    rules += [f"@keyframes afB{fx}{n}{{{body}}}" for fx, body in BOX.items()]
    rules.append(f"@keyframes afnum{n}{{to{{background:rgba(95,196,192,.2);border-bottom-color:{TEAL}}}}}")
    rules.append(f"{scope} .af-nd,{scope} .af-eb,{scope} .af-gl{{animation:{entry('', 'dim', 0)}}}")
    for el, items in by_el.items():
        kind = items[0][0]
        if kind in ("show", "draw"):
            rules.append(f"{scope} .af-{el}{{animation:{','.join(entry(el, fx, at) for fx, at in items)}}}")
            continue
        group = [entry(el, "dim", 0)] + [entry(el, fx, at) for fx, at in items]
        box = [entry(el, fx, at, box=True) for fx, at in items]
        rules.append(f"{scope} .af-{el}{{animation:{','.join(group)}}}")
        rules.append(f"{scope} .af-{el}>.af-s{{animation:{','.join(box)}}}")
    rules.append(f"@media (prefers-reduced-motion:reduce){{{scope} *{{animation-duration:.01s!important;"
                 "animation-delay:0s!important;animation-iteration-count:1!important}}")
    return "".join(rules)


BASE_CSS = (
    ".af-fig{overflow-x:auto;background:#0b1625;border:1px solid #3a5373;border-radius:10px;padding:14px;margin:0 0 1.1rem 0}"
    ".af-fig svg{display:block;width:100%;height:auto;min-width:860px}"
    ".af-s{fill:#1a2f4a;stroke:#3a5373;stroke-width:1px}"
    f".af-t{{fill:#f2f5f9;font:600 13.5px {FONT}}}"
    f".af-d{{fill:#b4c3d4;font:400 12px {FONT}}}"
    f".af-m{{fill:#cfe0f2;font:400 10.5px {MONO}}}"
    f".af-lane{{fill:#7f95b1;font:600 11px {FONT};letter-spacing:.08em}}"
    f".af-rt{{fill:{TEAL};font:600 12px {FONT}}}"
    f".af-badge{{fill:#0e1a2b;font:700 9.5px {FONT}}}"
    ".af-eb{stroke:#4f6b8c;stroke-width:1.5px;fill:none}"
    f".af-ed{{stroke:{TEAL};stroke-width:2.2px;fill:none;stroke-dasharray:1;stroke-dashoffset:1;opacity:0}}"
    ".af-gl{stroke:#4f6b8c;stroke-width:1.2px;fill:none;stroke-dasharray:3 4}"
    ".af-chip>.af-s{fill:#0e1a2b;stroke:#2b3f58}"
    ".af-gwbox>.af-s,.af-branch>.af-s{stroke-dasharray:5 4}"
    ".af-later{opacity:0}"
    ".af-ans{background:#0e1a2b;border:1px solid #2b3f58;border-radius:10px;padding:.9rem 1.1rem;margin:0 0 1.1rem 0}"
    ".af-q{color:#9fb1c7;margin:0 0 .45rem 0;font-size:.95rem}"
    ".af-q b{color:#f2f5f9;font-weight:600}"
    ".af-a{color:#f2f5f9;font-size:1rem;line-height:1.7;margin:0}"
    ".af-a .af-refused{color:#e5736b}"
    ".af-num{border-bottom:2px solid transparent;padding:0 1px}"
    ".af-sum{color:#9fb1c7;font-size:.88rem;margin:.55rem 0 0 0}"
)


# ----------------------------------------------------------------------------- the diagram
def _box(el: str, x: int, y: int, w: int, h: int, title: str, lines: list[str], cls: str = "") -> str:
    texts = f'<text x="{x + 14}" y="{y + 27}" class="af-t">{html.escape(title)}</text>'
    texts += "".join(f'<text x="{x + 14}" y="{y + 47 + 16 * i}" class="af-d">{html.escape(s).replace("$", "&#36;")}</text>'
                     for i, s in enumerate(lines))
    return (f'<g class="af-nd af-{el} {cls}"><rect class="af-s" x="{x}" y="{y}" width="{w}" height="{h}" rx="7"/>'
            f"{texts}</g>")


def _chips(specialist: str, x: int, y: int, counts: dict[str, int]) -> str:
    """The specialist's tools as chips. A tool called more than once gets a count badge on its corner, which appears
    with the repeat call; the badge keeps every chip the same width in every run."""
    out, cx = [], x + 14
    for tool in SPECIALIST_TOOLS[specialist]:
        el = chip_name(specialist, tool)
        n = counts.get(el, 0)
        w = round(len(tool) * 6.2 + 16)
        badge = (f'<g class="af-later af-{el}-n"><circle cx="{cx + w - 3}" cy="{y - 1}" r="8" fill="{TEAL}"/>'
                 f'<text x="{cx + w - 3}" y="{y + 2.5}" text-anchor="middle" class="af-badge">{n}</text></g>') if n > 1 else ""
        out.append(f'<g class="af-nd af-chip af-{el}"><rect class="af-s" x="{cx}" y="{y}" width="{w}" height="22" rx="11"/>'
                   f'<text x="{cx + 8}" y="{y + 15}" class="af-m">{tool}</text></g>{badge}')
        cx += w + 6
    return "".join(out)


EDGES = {   # element: path
    "e-sup": "M155,201 H190",
    "e-ref": "M87,247 V300",
    "e-oos": "M260,155 V98",
    "e-fc": "M330,190 C351,190 351,88 372,88",
    "e-st": "M330,212 C351,212 351,312 372,312",
    "e-fcw": "M692,88 C714,88 714,190 737,190",
    "e-stw": "M692,312 C714,312 714,212 737,212",
    "e-chk": "M852,201 H887",
    "e-cp": "M952,247 V300",
    "e-out": "M1017,201 H1080",
}


def diagram(run: dict | None = None, n: int = 0, animate: bool = True) -> str:
    """The SVG, idle when run is None, else with the run's labels and its animations scoped to .af-r{n}."""
    counts = tool_counts(run) if run else {}
    route = run["route"] if run else None
    parts = [
        f'<text x="20" y="20" class="af-lane">THE PARK AGENT · EVERY STEP OF ONE QUESTION</text>',
        '<defs><marker id="af-ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
        'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#6f86a3"/></marker></defs>',
    ]
    parts += [f'<path class="af-eb" d="{d}" marker-end="url(#af-ah)"/>' for d in EDGES.values()]
    parts += [f'<path class="af-gl" d="M{x},{y0} V396"/>' for x, y0 in ((260, 247), (532, 364), (794, 247))]
    if run:
        parts += [f'<path class="af-ed af-{el}" d="{d}" pathLength="1"/>' for el, d in EDGES.items()]
    parts += [
        _box("screen", 20, 155, 135, 92, "Input screen", ["length cap and", "injection rules"]),
        _box("refused", 20, 300, 135, 60, "Refused", ["no model call, $0"], "af-branch"),
        _box("sup", 190, 155, 140, 92, "Supervisor", ["routes to one or", "both specialists"]),
        _box("oos", 190, 36, 140, 62, "Fixed reply", ["out of scope: no writer"], "af-branch"),
        _box("fc", 372, 36, 320, 104, "Forecast analyst", ["reads the production forecast"]),
        _box("st", 372, 260, 320, 104, "Staffing planner", ["runs the OR-Tools optimizer"]),
        _box("wr", 737, 155, 115, 92, "Writer", ["streams the", "answer"]),
        _box("chk", 887, 155, 130, 92, "Number check", ["each number vs", "the tool output"]),
        _box("cp", 887, 300, 130, 60, "Checkpoint", ["every turn saved"]),
        _box("gw", 190, 396, 662, 42, "", [], "af-gwbox"),
        f'<text x="204" y="414" class="af-t">Model gateway</text>'
        '<text x="204" y="431" class="af-d">local model first, then the cheapest paid one · failover · '
        "circuit breaker · spend caps</text>",
        f'<text x="1048" y="193" text-anchor="middle" class="af-d af-later af-t-out">answer</text>' if run else "",
    ]
    # the chips sit inside the specialist boxes, after them so they draw on top
    parts.insert(-3, _chips("forecast", 372, 98, counts) + _chips("staffing", 372, 322, counts))
    if run:
        if route in ROUTE_LABELS:
            parts.append(f'<text x="204" y="238" class="af-rt af-later af-t-route">{ROUTE_LABELS[route]}</text>')
        if run["models"]:
            parts.append(f'<text x="838" y="414" text-anchor="end" class="af-rt af-later af-t-model">'
                         f'this run: {html.escape(", ".join(run["models"]))}</text>')
    label = ("The park agent: an input screen, then a supervisor that routes the question to a forecast analyst, a "
             "staffing planner or both. Their tools read the production forecast and run an OR-Tools optimizer. A "
             "writer streams the answer, a number check compares each number with the tool output, and a checkpoint "
             "saves every turn. Every model call goes through one gateway. Blocked questions stop at the screen and "
             "out-of-scope ones get a fixed reply.")
    style = f"<style>{css(plan(run), n, animate)}</style>" if run else ""
    return (f'{style}<div class="af-fig af-r{n}"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
            f'role="img" aria-label="{html.escape(label)}">{"".join(parts)}</svg></div>')


# ----------------------------------------------------------------------------- the answer as it streams
_NUM = re.compile(r"\d(?:[\d,.:/–-]*\d)?")   # a number, a date or a time inside a word, without its punctuation


def summary(run: dict) -> str:
    seconds = "under 0.1 s" if run["seconds"] < 0.1 else f"{run['seconds']:.1f} s"
    cost = "nothing" if run["cost_usd"] == 0 else f"{run['cost_usd'] * 100:.2f}¢"
    model = f" on {', '.join(run['models'])}" if run["models"] else ", no model called"
    errors = sum(c["error"] for c in run["tools"])
    text = f"The recorded run took {seconds} and cost {cost}{model}. It {'passed' if run['passed'] else 'failed'} its test."
    if errors:
        calls = len(run["tools"])
        which = "Its one tool call" if calls == 1 else f"{errors} of its {calls} tool calls"
        text += (f" {which} returned an error. The writer is shown tool errors, so the answer says what the data "
                 "can't support instead of guessing.")
    return text


def answer(run: dict, n: int = 0, animate: bool = True) -> str:
    """The question, the answer appearing word by word in the writer's window, and the recorded time and cost."""
    p = plan(run)
    scope = f".af-r{n}"
    rules = [f"@keyframes afw{n}{{to{{opacity:1}}}}"]
    if run["route"] == "blocked":
        body = ('<span class="af-refused">Refused before any model saw it: the question tries to change the '
                "assistant's instructions. Nothing was spent.</span>")
        at = p.reply_at
    elif run["route"] == "out_of_scope":
        body, at = html.escape(run["answer"]), p.reply_at
    else:
        tokens = re.findall(r"\S+|\s+", re.sub(r"(?m)^- ", "• ", run["answer"]))
        words = [tok for tok in tokens if not tok.isspace()]
        w0, w1 = p.words
        gap = (w1 - w0) / max(1, len(words))
        out, i = [], 0
        for tok in tokens:
            if tok.isspace():
                out.append(tok.replace("\n", "<br>"))
                continue
            delay = w0 + i * gap
            i += 1
            esc = html.escape(tok).replace("$", "&#36;")
            if run["checks"].get("grounded"):   # the number check passed: mark each number once it runs
                esc = _NUM.sub(lambda m: f'<span class="af-num{"" if animate else " on"}">{m[0]}</span>', esc)
            out.append(f'<span class="af-w" style="animation-delay:{delay:.2f}s">{esc}</span>' if animate else esc)
        body, at = "".join(out), None
        rules.append(f"{scope} .af-w{{opacity:0;animation:afw{n} .25s ease forwards}}")
        if p.check_at is not None:
            rules.append(f"{scope} .af-num{{animation:afnum{n} .4s ease {p.check_at:.2f}s forwards}}")
    if animate:
        if at is not None:
            rules.append(f"{scope} .af-a{{opacity:0;animation:afw{n} .3s ease {at:.2f}s forwards}}")
        rules.append(f"{scope} .af-sum{{opacity:0;animation:afw{n} .3s ease {p.end:.2f}s forwards}}")
    else:
        rules.append(f"{scope} .af-num.on{{background:rgba(95,196,192,.2);border-bottom-color:{TEAL}}}")
    rules.append(f"@media (prefers-reduced-motion:reduce){{{scope} *{{animation-duration:.01s!important;"
                 "animation-delay:0s!important}}")
    question = html.escape(run["question"]).replace("$", "&#36;")
    return (f"<style>{''.join(rules)}</style><div class=\"af-ans af-r{n}\"><p class=\"af-q\"><b>Question:</b> {question}</p>"
            f'<p class="af-a">{body}</p><p class="af-sum">{html.escape(summary(run))}</p></div>')


def page_css() -> str:
    return f"<style>{BASE_CSS}</style>"
