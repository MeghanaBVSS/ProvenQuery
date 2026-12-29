"""The LangGraph workflow.

    investigate -> baseline -> recall -> strategize -> experiment -> audit -> recommend -> remember
                                             ^             ^  |         |
                                             |             +--+---------+   while candidates are pending
                                             +--------------------------+   all rejected and rounds are left
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy
from psycopg.rows import dict_row

from provenquery.agents import nodes
from provenquery.agents.state import State
from provenquery.config import env


def after_strategize(state: State) -> Literal["experiment", "recommend"]:
    return "experiment" if state["pending"] else "recommend"


def after_test(state: State) -> Literal["audit", "experiment", "strategize", "recommend"]:
    if state.get("current"):
        return "audit"
    if state["pending"]:
        return "experiment"
    accepted = any(t["status"] == "accepted" for t in state["tested"])
    rounds = state["config"].get("budget", {}).get("max_rounds", 2)
    if accepted or state["round"] >= rounds:
        return "recommend"
    return "strategize"



def _transient(e: Exception) -> bool:
    """Only infrastructure hiccups are retried. A cancelled or failed experiment is a result, not a glitch."""
    return isinstance(e, psycopg.OperationalError | ConnectionError) and not isinstance(e, psycopg.errors.QueryCanceled)


def build() -> StateGraph[Any, Any, Any, Any]:
    g: StateGraph[Any, Any, Any, Any] = StateGraph(State)
    retry = RetryPolicy(max_attempts=3, initial_interval=1.0, retry_on=_transient)
    for name, fn in {
        "investigate": nodes.investigate, "baseline": nodes.establish_baseline, "recall": nodes.recall, "strategize": nodes.strategize,
        "experiment": nodes.experiment, "audit": nodes.audit, "recommend": nodes.recommend, "remember": nodes.remember,
    }.items():  # fmt: skip
        g.add_node(name, fn, retry_policy=retry)
    g.add_edge(START, "investigate")
    g.add_edge("investigate", "baseline")
    g.add_edge("baseline", "recall")
    g.add_edge("recall", "strategize")
    g.add_conditional_edges("strategize", after_strategize)
    g.add_conditional_edges("experiment", after_test)
    g.add_conditional_edges("audit", after_test, ["experiment", "strategize", "recommend"])
    g.add_edge("recommend", "remember")
    g.add_edge("remember", END)
    return g


@contextmanager
def compiled() -> Iterator[Any]:
    with psycopg.connect(env().app_dsn, autocommit=True, prepare_threshold=0, row_factory=dict_row) as conn:
        saver = PostgresSaver(conn)
        saver.setup()
        yield build().compile(checkpointer=saver)
