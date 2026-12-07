"""Decisions shared by configuration editors and their host workflows."""

from enum import StrEnum


class EditDecision(StrEnum):
    """User intent at the boundary of editing and publishing."""

    PUBLISH = "apply"
    CONTINUE = "continue"
    DISCARD = "discard"
    KEEP_DRAFT = "cancel"


class EditEffect(StrEnum):
    RETURN = "return"
    CONTINUE = "continue"
    RESET = "reset"
    SAVE = "save"
    REQUEST_APPLICATION = "request_application"


def edit_effect(decision: EditDecision, *, active_session: bool) -> EditEffect:
    """Resolve a decision without reading files or starting resources."""
    match decision:
        case EditDecision.KEEP_DRAFT:
            return EditEffect.RETURN
        case EditDecision.CONTINUE:
            return EditEffect.CONTINUE
        case EditDecision.DISCARD:
            return EditEffect.RESET
        case EditDecision.PUBLISH:
            return EditEffect.REQUEST_APPLICATION if active_session else EditEffect.SAVE
