"""The conversation tools: a message arrives -> deal created, scored, reply
drafted -> appears in the Approval Inbox. All hit real Postgres; no mocked
data.
"""

from contextlib import nullcontext

from strands import tool

from ..context import current_run_id, current_user_id
from ..db import Conn, connection, transaction
from ..greeting import apply_greeting, greeting_instruction, thread_greeting_source
from ..ids import clean_id
from ..ledger import invoke_model
from ..models import Role
from ..repo import NotFound, approvals, deals, profiles, threads
from ..schemas import ExtractedRequirements, LeadScore
from .approvals import create_approval
from .scheduling import write_task


@tool
def recall(query: str) -> dict:
    """Recall context relevant to the current work: the freelancer's
    profile (skills, rates, positioning, portfolio) plus their past won
    and lost deals. Use this before drafting anything client-facing, so
    the agent grounds itself in the freelancer's real practice rather
    than generic advice.

    Args:
        query: What you're trying to find context for, e.g. "React
            contract work" or "past clients in fintech".
    """
    user_id = current_user_id()
    with connection() as conn:
        profile = profiles.get(conn, user_id=user_id)
        past_deals = deals.closed(conn, user_id=user_id)

    return {
        "status": "success",
        "content": [{"json": {"profile": profile, "past_deals": past_deals, "query": query}}],
    }


@tool
def get_thread(thread_id: str) -> dict:
    """Fetch a conversation thread's full message history, oldest first.

    Args:
        thread_id: The thread's id.
    """
    thread_id = clean_id(thread_id)
    user_id = current_user_id()
    with connection() as conn:
        thread = threads.get(conn, thread_id, user_id=user_id)
        messages = threads.messages(conn, thread_id, user_id=user_id)

    return {
        "status": "success",
        "content": [{"json": {"thread": thread, "messages": messages}}],
    }


@tool
def log_message(thread_id: str, direction: str, body: str) -> dict:
    """Append a message to a thread and bump its last_message_at.

    Args:
        thread_id: The thread to append to.
        direction: Either "inbound" (from the client) or "outbound" (to
            the client).
        body: The message text.
    """
    thread_id = clean_id(thread_id)
    if direction not in ("inbound", "outbound"):
        return {
            "status": "error",
            "content": [{"text": "direction must be 'inbound' or 'outbound'"}],
        }

    try:
        with connection() as conn:
            user_id = current_user_id()
            # A run that is tried again must not log the same message twice.
            message = current_run_id() and threads.find_message(
                conn, thread_id, user_id=user_id, direction=direction, body=body
            )
            message = message or threads.add_message(
                conn, thread_id, user_id=user_id, direction=direction, body=body
            )
    except NotFound as exc:
        return {"status": "error", "content": [{"text": str(exc)}]}

    return {"status": "success", "content": [{"json": message}]}


@tool
def extract_requirements(thread_id: str) -> dict:
    """Extract structured requirements (intent, deliverables, deadline,
    budget hint) from a thread's messages. Cheap classification --
    runs on the small extractor model, never client-visible.

    Args:
        thread_id: The thread to extract requirements from.
    """
    thread_id = clean_id(thread_id)
    thread = get_thread(thread_id)
    messages = thread["content"][0]["json"]["messages"]
    transcript = "\n".join(f"[{m['direction']}] {m['body']}" for m in messages)

    result = invoke_model(
        Role.EXTRACTOR,
        f"Extract the client's requirements from this conversation:\n\n{transcript}",
        structured_output_model=ExtractedRequirements,
        system_prompt="You extract structured requirements from freelance client conversations.",
    )
    extracted: ExtractedRequirements = result.structured_output

    return {"status": "success", "content": [{"json": extracted.model_dump()}]}


@tool
def qualify_lead(deal_id: str) -> dict:
    """Score a deal hot/warm/cold with a one-sentence rationale citing the
    actual conversation, and write the score onto the deal. Also fills in
    deal.intent if it's still empty (e.g. deals created via /intake never
    get one otherwise -- this is the tool that's actually always called,
    unlike extract_requirements). Cheap classification -- runs on
    the small extractor model, never client-visible.

    Args:
        deal_id: The deal to qualify.
    """
    deal_id = clean_id(deal_id)
    user_id = current_user_id()
    with connection() as conn:
        deal = deals.get(conn, deal_id, user_id=user_id)
    if not deal:
        return {"status": "error", "content": [{"text": f"deal {deal_id} not found"}]}

    thread = get_thread(deal["thread_id"])
    messages = thread["content"][0]["json"]["messages"]
    transcript = "\n".join(f"[{m['direction']}] {m['body']}" for m in messages)

    result = invoke_model(
        Role.EXTRACTOR,
        f"Score this inbound lead for a freelancer:\n\n{transcript}",
        structured_output_model=LeadScore,
        system_prompt="You score inbound freelance leads as hot, warm, or cold.",
    )
    score: LeadScore = result.structured_output

    with connection() as conn:
        deals.qualify(
            conn,
            deal_id,
            user_id=user_id,
            score=score.score,
            rationale=score.rationale,
            estimated_value=score.estimated_value,
            intent=score.intent,
        )

    return {"status": "success", "content": [{"json": score.model_dump()}]}


def _drafted_already(thread_id: str, conn: Conn | None = None) -> dict | None:
    """The answer for a reply this run has already drafted on this thread: an
    earlier attempt's, or the model asking twice. One run, one card."""
    run_id = current_run_id()
    if run_id is None:
        return None
    with connection() if conn is None else nullcontext(conn) as open_conn:
        card = approvals.made_by_run(
            open_conn, user_id=current_user_id(), run_id=run_id,
            action_type="send_email", thread_id=thread_id,
        )
    if card is None:
        return None
    body = card["payload"].get("body")
    return {
        "status": "success",
        "content": [{"json": {"approval_id": card["id"], "queued": True, "body": body}}],
    }


@tool
def draft_reply(thread_id: str) -> dict:
    """Draft a reply to the client, grounded in the freelancer's profile
    and voice, and queue it for approval. Client-facing prose -- runs on the
    writer model, which has its own rate-limit budget so a long
    orchestrator run can't starve it. Does NOT send anything itself.

    Also schedules a follow-up check-in a few days out, in case the
    client goes quiet -- guaranteed, not left to the orchestrator's
    judgement, since a run only fires once and there's nothing else that
    would remember to look again later.

    Args:
        thread_id: The conversation to reply within.
    """
    thread_id = clean_id(thread_id)
    if drafted := _drafted_already(thread_id):
        return drafted
    thread = get_thread(thread_id)
    messages = thread["content"][0]["json"]["messages"]
    transcript = "\n".join(f"[{m['direction']}] {m['body']}" for m in messages)
    # A name typed into the intake form is worth checking; a pitched deal's
    # stored contact is a company or posting title and never is.
    contact = thread_greeting_source(thread["content"][0]["json"]["thread"])

    context = recall(f"drafting a reply for thread {thread_id}")
    profile = context["content"][0]["json"]["profile"] or {}

    result = invoke_model(
        Role.WRITER,
        (
            f"Freelancer profile: {profile}\n\n"
            f"Conversation so far:\n{transcript}\n\n"
            "Draft the freelancer's next reply. Match their voice, be specific, "
            "and only ask for what's genuinely missing before quoting."
        ),
        system_prompt=(
            "You write freelance client replies in the freelancer's own voice, "
            "grounded in their real profile and portfolio. Never invent facts "
            "about the freelancer that aren't in the profile.\n\n"
            f"{greeting_instruction(contact)}"
        ),
    )
    body = apply_greeting(str(result), contact)

    citations = [m["id"] for m in messages]
    with transaction() as conn:
        threads.lock(conn, thread_id, user_id=current_user_id())
        if drafted := _drafted_already(thread_id, conn):
            return drafted
        approval_id = create_approval(
            conn,
            action_type="send_email",
            risk="medium",
            payload={"thread_id": thread_id, "body": body},
            rationale="A reply to move this conversation forward, based on your profile and everything said so far.",
            citations=citations,
            state_diff={"thread_id": thread_id, "new_outbound_message": True},
        )

        task_id = write_task(
            conn,
            user_id=current_user_id(),
            kind="follow_up",
            subject_type="thread",
            subject_id=thread_id,
            due_in_days=3,
            reason=(
                "A reply was drafted for this thread; check whether the client "
                "responded before nudging -- if the reply was never approved or "
                "sent, or the client already replied, no action is needed."
            ),
        )

    return {
        "status": "success",
        "content": [
            {"json": {"approval_id": approval_id, "queued": True, "body": body, "follow_up_task_id": task_id}}
        ],
    }
