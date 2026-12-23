"""What only the running server knows, for the features as ``context.runtime``.

app_runtime makes one object for each start and fills it before it builds the
Application. The command line server, the tools and most tests keep the
defaults, so a feature must stay off, not guess, while its field is empty.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple


class Text(NamedTuple):
    """A text that no master holds, in every language of language_settings.LANGUAGES."""

    ja: str
    ko: str
    en: str


@dataclass(slots=True)
class RuntimeFacts:
    # Condition identities that the served client pack has reopened. Set by gacha.
    reopened_conditions: frozenset[str] = frozenset()
    # The picture files that the asset server receives and serves. Set by photos.
    photo_pictures: object | None = None
    # The language of the served texts, one of language_settings.LANGUAGES. The original ones are Japanese.
    language: str = "ja"

    def text(self, text: Text) -> str:
        """The text in the language of the served game texts."""
        return getattr(text, self.language)
