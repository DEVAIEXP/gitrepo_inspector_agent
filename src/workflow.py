import os
from typing import TypedDict

from langgraph.graph import END, StateGraph

from .db import check_and_update_rate_limit, check_sync_needed, get_next_issue_to_analyze, log_trace, save_analysis_report, update_sync_timestamp
from .mcp_client import MCPClient


# STATE DEFINITION
class AgentState(TypedDict):
    run_id: str
    repo_url: str
    issue_data: dict
    provider: str
    model: str
    specific_issue: int | None
    github_token: str | None
    is_duplicate: bool
    duplicate_id: int
    analysis_verdict: str
    analysis_body: str
    thought_process: str
    proposed_action: dict


# NODES
def node_check_queue(state: AgentState):
    repo = state["repo_url"]

    # Manual analysis of specific issue
    if state.get("specific_issue"):
        issue_num = state["specific_issue"]
        log_trace(state["run_id"], "info", f"🎯 Manual Analysis requested for #{issue_num}")

        from .db import fetch_issue_metadata

        issue = fetch_issue_metadata(repo, issue_num)

        if issue:
            return {"issue_data": dict(issue)}
        else:
            log_trace(state["run_id"], "error", f"Issue #{issue_num} not found in sync cache.")
            return {"issue_data": None}

    # Cron analysis from queue
    log_trace(state["run_id"], "info", f"🔍 Searching queue for {repo}...")
    issue = get_next_issue_to_analyze(repo)

    if not issue:
        log_trace(state["run_id"], "info", "✅ No pending issues found.")
        return {"issue_data": None}

    log_trace(state["run_id"], "info", f"🚀 Found Issue #{issue['number']}")
    return {"issue_data": issue}


def node_check_limits(state: AgentState):
    if not state["issue_data"]:
        return {}
    provider = state["provider"]
    wait_time = check_and_update_rate_limit(provider)

    if wait_time > 0:
        log_trace(state["run_id"], "wait", f"⏳ Rate Limit ({provider}): Waiting {wait_time:.1f}s...")
        import time

        time.sleep(wait_time)
    return {}


def node_analyze_duplicate(state: AgentState):
    if not state["issue_data"]:
        return {}

    issue = state["issue_data"]
    client = MCPClient()

    log_trace(state["run_id"], "tool_call", f"Checking duplicates for #{issue['number']}...")

    try:
        report_html, thought = client.find_duplicates(state["repo_url"], issue["number"], state["provider"], state["model"])

        result_lower = str(report_html).lower()

        negation_phrases = ["no likely duplicates", "no duplicates found", "no candidates directly match", "none of the mentioned candidates"]

        has_negation = any(phrase in result_lower for phrase in negation_phrases)

        has_marker = "🔥 duplicate:" in result_lower

        is_dupe = has_marker and not has_negation

        dupe_id = None
        if is_dupe:
            import re

            match = re.search(r"🔥 Duplicate:.*?#(\d+)", str(report_html), re.IGNORECASE)
            if match:
                dupe_id = int(match.group(1))
            else:
                is_dupe = False

        log_trace(state["run_id"], "tool_result", f"Duplicate Check: {str(is_dupe)}")

        return {"is_duplicate": is_dupe, "duplicate_id": dupe_id, "analysis_body": report_html, "thought_process": thought}
    except Exception as e:
        log_trace(state["run_id"], "error", f"Duplicate check failed: {e}")
        return {"is_duplicate": False}


def node_analyze_resolution(state: AgentState):
    if not state["issue_data"] or state["is_duplicate"]:
        return {}
    issue = state["issue_data"]
    client = MCPClient(github_token_override=state.get("github_token"))

    log_trace(state["run_id"], "tool_call", f"Analyzing resolution for #{issue['number']}...")
    try:
        report_html, thought = client.analyze_issue(state["repo_url"], issue["number"], state["provider"], state["model"])
        verdict = "unresolved"
        if "✅ Resolved" in str(report_html):
            verdict = "resolved"
        elif "⚠️ Possibly Resolved" in str(report_html):
            verdict = "possibly_resolved"

        log_trace(state["run_id"], "tool_result", f"Verdict: {str(verdict)}")
        return {"analysis_body": report_html, "thought_process": thought, "analysis_verdict": verdict}
    except Exception as e:
        log_trace(state["run_id"], "error", f"Analysis failed: {e}")
        return {"analysis_verdict": "error"}


def node_decide_action(state: AgentState):
    if not state["issue_data"]:
        return {}

    action = None

    verdict = state.get("analysis_verdict") or "unresolved"

    if state.get("is_duplicate"):
        verdict = "duplicate"
        action = {"action": "close", "reason": "duplicate", "comment": f"Closing as duplicate of #{state['duplicate_id']}."}
    elif verdict == "resolved":
        if "issue is closed" in str(state.get("analysis_body", "")).lower():
            action = None
        else:
            action = {"action": "close", "reason": "resolved", "comment": "Analysis suggests this is resolved. Closing."}
    elif verdict == "possibly_resolved":
        action = {"action": "close", "reason": "resolved", "comment": "Analysis suggests this is resolved. Closing."}

    return {"proposed_action": action, "analysis_verdict": verdict}


def node_persist(state: AgentState):
    if not state["issue_data"]:
        return {}
    issue = state["issue_data"]
    save_analysis_report(
        repo_url=state["repo_url"],
        issue_number=issue["number"],
        provider=state["provider"],
        model=state["model"],
        verdict=state.get("analysis_verdict", "unknown"),
        body=state.get("analysis_body", "No report."),
        thought=state.get("thought_process", ""),
        action=state.get("proposed_action"),
        duplicate_of=state.get("duplicate_id"),
    )
    log_trace(state["run_id"], "success", f"Report saved for #{issue['number']}.")
    return {}


def node_sync_repo(state: AgentState):
    """
    Step 0: Sync repository if needed.
    """
    repo = state["repo_url"]

    if state.get("specific_issue"):
        return {}

    SYNC_INTERVAL = int(os.getenv("SYNC_INTERVAL_HOURS", 1))

    if check_sync_needed(repo, SYNC_INTERVAL):
        log_trace(state["run_id"], "info", f"🔄 Syncing repository {repo} (Interval > {SYNC_INTERVAL}h)...")

        try:
            client = MCPClient(github_token_override=state.get("github_token"))
            result = client.sync_repository(repo)
            log_trace(state["run_id"], "tool_result", f"Sync Result: {result}")

            update_sync_timestamp(repo)

        except Exception as e:
            log_trace(state["run_id"], "error", f"Sync failed: {e}")

    else:
        pass

    return {}


def build_agent_graph():
    wf = StateGraph(AgentState)
    wf.add_node("sync_repo", node_sync_repo)
    wf.add_node("check_queue", node_check_queue)
    wf.add_node("check_limits", node_check_limits)
    wf.add_node("analyze_duplicate", node_analyze_duplicate)
    wf.add_node("analyze_resolution", node_analyze_resolution)
    wf.add_node("decide_action", node_decide_action)
    wf.add_node("persist", node_persist)

    wf.set_entry_point("sync_repo")
    wf.add_edge("sync_repo", "check_queue")

    def check_queue_condition(state):
        return "end" if not state.get("issue_data") else "continue"

    wf.add_conditional_edges("check_queue", check_queue_condition, {"end": END, "continue": "check_limits"})

    wf.add_edge("check_limits", "analyze_duplicate")

    def check_dupe(state):
        return "found_duplicate" if state.get("is_duplicate") else "check_resolution"

    wf.add_conditional_edges("analyze_duplicate", check_dupe, {"found_duplicate": "decide_action", "check_resolution": "analyze_resolution"})

    wf.add_edge("analyze_resolution", "decide_action")
    wf.add_edge("decide_action", "persist")
    wf.add_edge("persist", END)

    return wf.compile()
