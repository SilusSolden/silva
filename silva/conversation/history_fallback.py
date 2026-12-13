"""Fresh replies. Past Silva lines are not spoken again."""

from __future__ import annotations


def history_based_reply(user_id: str, user_text: str) -> str | None:
    """Past lines are not spoken again. Replaying them is what made her repeat."""
    del user_id, user_text
    return None


def combined_fallback(user_id: str, user_text: str, cursor: dict[str, int]) -> str:
    """A new line from the words just said, not a stored reply."""
    from silva.conversation.vocabulary import vocabulary_fallback

    del user_id
    return vocabulary_fallback(user_text, cursor)
