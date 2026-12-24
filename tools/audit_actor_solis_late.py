#!/usr/bin/env python3
"""Derive the pin of the game's own actor LateUpdate from the original 6.1.1 clients.

Every performer of the game is a SolisActorController, whose LateUpdate calls the shared one
of the engine. The MP4 export accepts a performer only while its LateUpdate is gated.
"""
from __future__ import annotations

import audit_phone_subtitles as pins

HOOKS = ("mp4_actor_solis_late",)
METHODS = {"mp4_actor_solis_late": ("Solis.Common.SolisActorController", "LateUpdate", (), pins.SELF)}


def derive(original, platform):
    return pins.method_rows(original, platform, METHODS), {}


def main(argv=None):
    pins.run(__doc__, derive, argv, hooks=HOOKS, prefixes=("mp4_actor_solis_",))


if __name__ == "__main__":
    main()
