import asyncio
import os
import uuid

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .db import get_next_repository_for_batch, mark_repository_as_processed
from .workflow import build_agent_graph


# Define Router
router = APIRouter()

BATCH_SIZE = int(os.getenv("BATCH_SIZE", 5))


# INPUT SCHEMA
class AgentInput(BaseModel):
    repo_url: str = Field(default="https://github.com/gradio-app/gradio")
    provider: str = Field(default="gemini")
    model: str = Field(default="gemini-2.0-flash")
    github_token: str | None = Field(default=None, description="Token for specific run (from User)")
    specific_issue: int | None = Field(default=None, description="Force analysis of this Issue ID")


# STREAMING GENERATOR
async def agent_stream_generator(input_data: AgentInput):
    """
    Runs the LangGraph workflow and yields logs line-by-line.
    Handles batch processing and repository rotation.
    """
    run_id_base = str(uuid.uuid4())

    target_repo = input_data.repo_url
    should_update_timestamp = False

    # Logic for Round-Robin / Auto Selection
    if target_repo == "AUTO":
        next_repo = get_next_repository_for_batch()
        should_update_timestamp = True
        if next_repo:
            target_repo = next_repo
            yield f"🔄 [Balancer] Selected target: {target_repo} (Least Recently Used)\n"
        else:
            target_repo = "https://github.com/gradio-app/gradio"
            yield f"⚠️ [Balancer] No repos found in DB. Using default: {target_repo}\n"

    yield f"🚀 [Job: {run_id_base}] Starting Batch for {target_repo}\n"

    if input_data.specific_issue:
        iterations = 1
    else:
        iterations = BATCH_SIZE

    try:
        # Main Batch Loop
        for i in range(int(iterations)):
            run_id = f"{run_id_base}-{i + 1}"

            initial_state = {
                "run_id": run_id,
                "repo_url": target_repo,
                "provider": input_data.provider,
                "model": input_data.model,
                "github_token": input_data.github_token,
                "specific_issue": input_data.specific_issue,
                "issue_data": None,
                "is_duplicate": False,
                "duplicate_id": None,
                "analysis_verdict": None,
                "analysis_body": "",
                "thought_process": "",
                "proposed_action": None,
            }

            graph = build_agent_graph()

            issue_found = False

            try:
                # Stream events from LangGraph
                for output in graph.stream(initial_state):
                    step_name = list(output.keys())[0]
                    step_data = output[step_name]

                    log_message = f"🔹 Step '{step_name}' completed.\n"

                    # Log specific details if available
                    if step_name == "check_queue":
                        if step_data.get("issue_data"):
                            issue_found = True
                            issue_num = step_data["issue_data"]["number"]
                            log_message += f"   🎯 Found Issue #{issue_num}\n"
                        elif not input_data.specific_issue:
                            yield "✅ Queue is empty. Stopping batch.\n"
                            # Return triggers the 'finally' block automatically
                            return

                    yield log_message
                    await asyncio.sleep(0.1)

                # If queue was empty (and not caught above), break loop
                if not issue_found and not input_data.specific_issue:
                    break

            except Exception as e:
                yield f"❌ Error in batch {i + 1}: {e}\n"
                if "Could not fetch config" in str(e) or "Connection" in str(e):
                    yield "🛑 Critical Connection Error. Aborting remaining batch.\n"
                    break
                continue

        yield f"🏁 [Job: {run_id_base}] Batch Finished.\n"

    finally:
        # This block ALWAYS runs, even if we return early or crash
        if should_update_timestamp:
            mark_repository_as_processed(target_repo)
            print(f"🔄 [Balancer] Timestamp updated for {target_repo}.")


# ROUTES
@router.post("/")
async def handle_request(payload: AgentInput):
    """
    Main entry point. Returns a StreamingResponse.
    """
    return StreamingResponse(agent_stream_generator(payload), media_type="text/plain")


@router.get("/health")
async def health_check():
    return {"status": "healthy"}
