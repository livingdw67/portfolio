"""The home page's "Ask about my work" panel: the /ask page's answers, at the top of the site.

Same logic, approved sources and word-for-word quotes as app_pages/ask.py (both use ask_my_work.py).
The panel offers a handful of the questions and the first quotes; the page has every question and source.
No model is involved, so a click costs nothing.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

import streamlit as st

from ask_my_work import TOPICS, Index, Quote, answer

BY_QUESTION = {topic.question: topic for topic in TOPICS}
# What the visitor is hiring for -> the questions offered for it, in order, with the short label each chip shows.
LENSES = {
    "Applied AI": {
        "How does he test AI systems?": "Testing AI",
        "Has he built a RAG system?": "RAG",
        "Has he built LLM agents?": "LLM agents",
        "What guardrails does he put on AI?": "Guardrails",
        "How does he keep an AI from making up numbers?": "No made-up numbers",
        "Has he worked on LLM evaluation?": "LLM evaluation",
    },
    "Data science": {
        "What business impact has he had?": "Business impact",
        "Does he run experiments and causal studies?": "Experiments",
        "Has he built churn and customer-value models?": "Churn and customer value",
        "What forecasting has he built?": "Forecasting",
        "How does he run models in production?": "Production and monitoring",
        "Has he used optimization?": "Optimization",
    },
    "Data platforms": {
        "What has he done with Snowflake?": "Snowflake",
        "What has he done with Databricks?": "Databricks",
        "What has he done with semantic layers?": "Semantic layers",
        "How does he run models in production?": "Production and monitoring",
    },
    "Energy": {
        "What energy and utility work has he done?": "Energy and utilities",
        "What forecasting has he built?": "Forecasting",
        "Has he built graph neural networks?": "Graph neural networks",
        "What's his predictive maintenance work?": "Predictive maintenance",
    },
}
SHOWN = 2  # quotes per answer here; the full page shows them all

CSS = """
<style>
.st-key-hero-ask { background: var(--surface); border: 1px solid var(--border); border-top: 3px solid var(--teal);
  border-radius: 10px; padding: 1rem 1.15rem .6rem 1.15rem; gap: .6rem; margin: 0 0 1.5rem 0; }
.ha-where { font-size: .8rem; color: var(--muted); font-weight: 500; line-height: 1.45; }
.ha-title { font-family: var(--display); font-weight: 600; font-size: 1.3rem; line-height: 1.2; color: var(--ink); }
/* Streamlit's own paragraph margins outrank a bare class, and its markdown block ends with margin-bottom: -1rem,
   which pulled the heading into the chips. The 1.4rem cancels that and leaves about 1rem above the chips. */
.st-key-hero-ask p.ha-where { margin: 0 0 .4rem 0; }
.st-key-hero-ask p.ha-title { margin: 0 0 1.4rem 0; }
.st-key-hero-ask [data-testid="stButtonGroup"] button p { font-size: .84rem; }
.st-key-hero-ask [data-testid="stWidgetLabel"] p { font-size: .8rem; color: var(--muted); font-weight: 500; }
.ha-q { display: flex; justify-content: flex-end; margin: 0 0 .55rem 0; }
.ha-q span { background: #1d3a4a; border: 1px solid #2f5a66; color: var(--ink); border-radius: 12px 12px 3px 12px;
  padding: .4rem .8rem; font-size: .92rem; max-width: 85%; }
.ha-quote { margin: 0 0 .7rem 0; padding: .1rem 0 .1rem .9rem; border-left: 2px solid var(--teal); }
.ha-quote p { color: var(--ink); font-size: .93rem; line-height: 1.55; margin: 0 0 .2rem 0; }
.ha-quote a { font-size: .8rem; color: var(--muted); text-decoration: none; }
.ha-quote a:hover { color: var(--teal); text-decoration: underline; }
.st-key-hero-ask .stButton button { background: transparent; border: none; min-height: 2rem; padding-left: 0; }
.st-key-hero-ask .stButton button p { font-size: .88rem; color: var(--teal); }
.st-key-hero-ask .stButton button:hover p { color: var(--teal-hover); text-decoration: underline; }
</style>
"""


@st.cache_resource(max_entries=1)
def load_index() -> Index:
    path = Path(__file__).parent / "ask_corpus.json"
    return Index(json.loads(path.read_text(encoding="utf-8"))["passages"])


def _text(s: str) -> str:
    # Escaped for HTML; "$" too, so two dollar figures in one answer don't render as maths.
    return html.escape(s).replace("$", "&#36;")


def _quote(q: Quote) -> str:
    return (f'<blockquote class="ha-quote"><p>{_text(q.text)}</p>'
            f'<a href="{html.escape(q.url, quote=True)}" target="_blank" rel="noopener">'
            f'{_text(q.source)} · {_text(q.section)} ↗</a></blockquote>')


@st.fragment  # a click reruns only this panel, not the page
def ask_panel(full_page) -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    with st.container(key="hero-ask"):
        st.markdown('<p class="ha-where">Runs here · answers quoted word for word from my write-ups, no AI model</p>'
                    '<p class="ha-title">Ask about my work</p>', unsafe_allow_html=True)
        first_lens = next(iter(LENSES))
        lens = st.segmented_control("What are you hiring for?", list(LENSES), default=first_lens,
                                    key="hero-ask-lens") or first_lens
        chips = LENSES[lens]
        first = next(iter(chips))
        # One pills widget per lens, so switching lens starts on that lens's first question.
        picked = st.pills("Pick a question", list(chips), format_func=chips.get, default=first,
                          key=f"hero-ask-topic-{lens}", label_visibility="collapsed")
        topic = BY_QUESTION[picked or first]
        quotes = answer(topic, load_index())
        st.markdown(f'<div class="ha-q"><span>{_text(topic.question)}</span></div>'
                    + "".join(_quote(q) for q in quotes[:SHOWN]), unsafe_allow_html=True)
        more = len(quotes) - SHOWN
        label = (f"{more} more source{'s' if more > 1 else ''}, and all {len(TOPICS)} questions" if more > 0
                 else f"All {len(TOPICS)} questions")
        if st.button(label, key="hero-ask-more", type="tertiary", icon=":material/arrow_forward:"):
            st.session_state["ask_topic"] = topic.question  # the full page opens on the same question
            st.switch_page(full_page)
