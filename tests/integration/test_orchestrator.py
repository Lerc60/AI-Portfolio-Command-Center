"""End-to-end pipeline test with a fake LLM."""
from agents.orchestrator import Orchestrator


def test_pipeline_runs_and_persists(store, fake_llm):
    run = Orchestrator(llm=fake_llm, store=store).run("local LLMs")
    assert run.status == "completed"
    assert len(run.results) == 5
    assert store.query("SELECT status FROM agent_runs")[0]["status"] == "completed"
    assert store.count("reports") == 1
