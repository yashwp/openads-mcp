"""What to do right after a plan is applied: a note for the dashboard timeline."""

from datetime import date

from openads.actions.models import ActionStatus, ExecutionResult


def timeline_note(result: ExecutionResult, today: date) -> str | None:
    """One plain line for the dashboard timeline, or None when nothing was applied."""
    applied = [o for o in result.outcomes if o.status == ActionStatus.APPLIED]
    if not applied:
        return None
    note = f"{today:%b} {today.day}: applied from OpenAds after approval. " + "; ".join(o.description for o in applied) + "."
    if len(applied) < len(result.outcomes):
        note += f" {len(applied)} of {len(result.outcomes)} applied, the rest failed or were not attempted."
    return note
