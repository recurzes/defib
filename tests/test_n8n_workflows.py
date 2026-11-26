"""Guards the exported n8n workflows: prompts match the repo copies, no secrets, links and error wiring intact."""
import json
from pathlib import Path

import pytest

N8N = Path(__file__).parent.parent / "n8n"
WORKFLOWS = {f.name: json.loads(f.read_text(encoding="utf-8")) for f in (N8N / "workflows").glob("*.json")}
ERROR_WF = WORKFLOWS["defib-error-alert.json"]


def node(wf, name):
    return next(n for n in wf["nodes"] if n["name"] == name)


def assignment(n, name):
    return next(a["value"] for a in n["parameters"]["assignments"]["assignments"] if a["name"] == name)


@pytest.mark.parametrize("wf, node_name, prompt", [
    ("defib-daily-batch-sender.json", "Draft prompt", "draft.md"),
    ("defib-reply-handler.json", "Classify prompt", "classify.md"),
])
def test_prompts_match_repo_copies(wf, node_name, prompt):
    assert assignment(node(WORKFLOWS[wf], node_name), "system") == (N8N / "prompts" / prompt).read_text(encoding="utf-8").strip()


@pytest.mark.parametrize("name", WORKFLOWS)
def test_no_secrets_and_valid_links(name):
    wf = WORKFLOWS[name]
    text = json.dumps(wf)
    for secret in ("sk-or-", "xoxb-", "pit-", "Bearer "):
        assert secret not in text
    for n in wf["nodes"]:
        for cred in n.get("credentials", {}).values():
            assert set(cred) == {"id", "name"}  # a reference only, never the value
        if n["type"] == "n8n-nodes-base.httpRequest":
            assert n["parameters"]["authentication"] == "genericCredentialType"  # no inline API keys
    names = {n["name"] for n in wf["nodes"]}
    for src, outputs in wf["connections"].items():
        assert src in names
        assert all(c["node"] in names for out in outputs["main"] for c in out)


@pytest.mark.parametrize("name", ["defib-daily-batch-sender.json", "defib-reply-handler.json"])
def test_flows_use_the_error_workflow(name):
    assert WORKFLOWS[name]["settings"]["errorWorkflow"] == ERROR_WF["id"]


def test_error_workflow_pauses_only_for_the_batch_sender():
    batch = WORKFLOWS["defib-daily-batch-sender.json"]
    assert assignment(node(ERROR_WF, "Config"), "batch_workflow_name") == batch["name"]
    assert node(ERROR_WF, "Pause campaign")["parameters"]["jsonBody"] == '{"status": "paused"}'


def test_send_never_retried_by_n8n_itself():
    # Retries are decided in 'Decide next step' (429/503 only); n8n's built-in retry would also repeat 422s.
    send = node(WORKFLOWS["defib-daily-batch-sender.json"], "POST /messages")
    assert not send.get("retryOnFail")
    assert send["parameters"]["options"]["response"]["response"]["neverError"] is True
