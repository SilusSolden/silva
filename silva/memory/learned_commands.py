"""What Silva has learned from you, as code she reads. Written only after you approve each entry.
Each entry says what it improves and how it works. Changes here start working when you say "update".
"""

ALIASES: dict[str, str] = {}
REPLIES: dict[str, str] = {}
FACTS: list[str] = []
SPEECH_SWAPS: dict[str, str] = {}
SPEECH_SETTINGS: dict = {}
CUSTOM_SKILLS: list[str] = []
HEARING: dict[str, dict[str, str]] = {}

# Say "gotcha" instead of "i understand"  (skill: speaking, approved 2026-12-22 01:52)
# Improves: Found online: people say "gotcha" instead of "i understand". I'll talk the way you like.
SPEECH_SWAPS['i understand'] = 'gotcha'

