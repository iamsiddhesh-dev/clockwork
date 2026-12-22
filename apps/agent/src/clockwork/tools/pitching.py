"""`draft_pitch` -- turning a sourced opportunity into outbound contact.

This closes `Source → Pitch` in the spine. Everything before it (fetch,
score) is read-only research; this is the first thing that would put
words in front of a stranger under the freelancer's name, so it goes
through the same approval gate as every other client-facing action.
Nothing here sends.

The whole point is that the pitch is *grounded*: it quotes the specific
portfolio case study that earned the fit score, in the freelancer's own
voice, answering what the posting actually asked for. A generic "I'd
love to help with your project" is worse than useless -- it's the thing
every recipient already deletes.
"""

from ..context import current_run_id, current_user_id
from ..db import connection, transaction
from ..evidence import evidence_text, strip_refs
from ..greeting import apply_greeting, greeting_instruction
from ..ids import clean_id
from ..ledger import invoke_model
from ..models import Role
from ..repo import NotFound, approvals, opportunities, profiles
from ..sources.checking import is_dead
from ..steps import save_result
from .approvals import Refused, create_approval
from .scheduling import write_task

# Same reasoning as the fit scorer's cap: the ask is near the top of a
# posting, and the writer model shares a per-minute token budget.
MAX_BODY_CHARS = 1200


def check_pitchable(opp: dict, profile: dict | None) -> None:
    """Why this posting cannot be pitched, if it cannot."""
    # The guard that makes link verification worth having. Writing to a
    # role that was filled three weeks ago wastes the freelancer's time
    # and is visibly sloppy to the one person they were trying to
    # impress -- so it is refused here rather than left to whoever reads
    # the approval card to notice.
    if is_dead(opp.get("link_status")):
        raise Refused(
            f"this posting is {opp['link_status']} — {opp.get('link_note') or 'the link no longer resolves'}. "
            "Pitching a role that has already closed is worse than not pitching at all."
        )

    if not profile:
        raise Refused(
            "No profile yet -- a pitch has to be written in your voice and cite your "
            "own work, so there is nothing to ground it in."
        )


def _standing(card: dict, opportunity_id: str) -> dict:
    """The answer for a pitch that is already there. `by_this_run` tells an
    earlier attempt's card from one somebody else queued."""
    run_id = current_run_id()
    return {
        "approval_id": card["id"],
        "opportunity_id": opportunity_id,
        "body": card["payload"].get("body"),
        "already_drafted": True,
        "by_this_run": run_id is not None and str(card["run_id"]) == str(run_id),
    }


def draft_pitch_for(opportunity_id: str) -> dict:
    """Draft an outbound pitch for one opportunity and queue it for
    approval. Returns the approval id and the drafted text. A posting with a
    pitch that was not turned down gets no second one."""
    opportunity_id = clean_id(opportunity_id)
    user_id = current_user_id()
    with connection() as conn:
        opp = opportunities.get(conn, opportunity_id, user_id=user_id)
        profile = profiles.get(conn, user_id=user_id)
        card = approvals.standing_pitch(conn, user_id=user_id, opportunity_id=opportunity_id)
    if not opp:
        raise NotFound("opportunity", opportunity_id)
    if card:
        return _standing(card, opportunity_id)
    check_pitchable(opp, profile)
    assert profile is not None

    evidence = (opp.get("fit_evidence") or {}).get("evidence") or []
    # A score no model gave is not one to quote as if it had.
    by_keyword = (opp.get("fit_evidence") or {}).get("method") == "keywords"
    scored = "Keyword match, not AI-scored:" if by_keyword else "Fit score"
    voice_samples = profile.get("voice_samples") or []

    result = invoke_model(
        Role.WRITER,
        (
            "FREELANCER\n"
            f"Name: {profile.get('name')}\n"
            f"Title: {profile.get('title') or 'not stated'}\n"
            f"Skills: {', '.join(profile.get('skills') or []) or 'none listed'}\n"
            f"Overview: {profile.get('positioning') or 'none given'}\n"
            f"Available: {profile.get('availability_hours') or 'unstated'} hours a week\n"
            f"Portfolio: {profile.get('portfolio') or []}\n"
            f"Rates: {profile.get('rates') or {}}\n\n"
            "HOW THEY WRITE (match this tone, do not copy the content):\n"
            + ("\n---\n".join(voice_samples[:2]) if voice_samples else "(no samples given)")
            + "\n\nTHE OPPORTUNITY\n"
            f"Title: {opp.get('title')}\n"
            # Labelled for what it is. A board's "author" is a username or
            # a company, and handed over as "Posted by" it got greeted as
            # a person: "Hi NOPE,".
            f"Posted by (a username or company, not a name to greet): {opp.get('author')}\n"
            f"Body:\n{(opp.get('body') or '')[:MAX_BODY_CHARS]}\n\n"
            "WHY THIS WAS FLAGGED AS A MATCH\n"
            + ("\n".join(f"- {evidence_text(e)}" for e in evidence) if evidence else "- (not scored yet)")
            + "\n\nWrite the outbound message."
        ),
        system_prompt=(
            "You write short cold outreach for a freelancer replying to a job or "
            "contract posting. Rules: open by naming the specific thing they asked "
            "for, cite ONE concrete result from the freelancer's own portfolio "
            "(with its number if there is one), and close with a single low-friction "
            "question. Under 150 words. No 'I hope this finds you well', no listing "
            "every skill they have, no inventing experience that isn't in the "
            "profile. If the portfolio has nothing genuinely relevant, say plainly "
            "what they would bring instead of stretching.\n\n"
            # Never by name. No board supplies a person's name: Hacker News
            # gives a username, Remotive and RemoteOK give a company, and
            # "Acme Labs" is shaped exactly like a person.
            f"{greeting_instruction(None)}"
        ),
    )
    body = apply_greeting(str(result), None)

    with transaction() as conn:
        # Checked again with the posting held: another draft may have landed
        # while the model was writing this one.
        opportunities.lock(conn, opportunity_id, user_id=user_id)
        if card := approvals.standing_pitch(conn, user_id=user_id, opportunity_id=opportunity_id):
            return _standing(card, opportunity_id)
        approval_id = create_approval(
            conn,
            action_type="send_pitch",
            risk="medium",
            payload={
                "opportunity_id": opportunity_id,
                "body": body,
                "opportunity_title": opp.get("title"),
                "opportunity_url": opp.get("url"),
            },
            rationale=(
                f"{scored} {opp.get('fit_score')}/100. {strip_refs(opp.get('fit_rationale')) or ''}".strip()
            ),
            # An opportunity's citation is the posting itself -- there is no
            # thread to point at yet, which is exactly what makes this
            # outbound rather than a reply.
            citations=[opp.get("url") or opportunity_id],
            state_diff={
                "opportunity_id": opportunity_id,
                "status": "scored -> pitched",
                "outbound_pitch": True,
            },
        )

        opportunities.mark_pitched(conn, opportunity_id, user_id=user_id)

        # Same reasoning as draft_reply's automatic follow-up: this run fires
        # once, and a pitch nobody answers is the most common way freelance
        # outreach dies. Guaranteed in code, not left to model judgement.
        write_task(
            conn,
            user_id=user_id,
            kind="follow_up",
            subject_type="opportunity",
            subject_id=opportunity_id,
            due_in_days=4,
            reason=(
                "An outbound pitch was drafted for this opportunity; check whether it was "
                "approved and whether anyone replied before nudging again."
            ),
        )
        written = {"approval_id": approval_id, "opportunity_id": opportunity_id, "body": body}
        save_result(conn, written)
    return written


def draft_pitch(opportunity_id: str) -> dict:
    """Draft outbound outreach for a sourced opportunity, in the
    freelancer's voice and citing their real portfolio, and queue it for
    approval. Does NOT send anything.

    Args:
        opportunity_id: The sourced opportunity to pitch for.
    """
    return draft_pitch_for(opportunity_id)
