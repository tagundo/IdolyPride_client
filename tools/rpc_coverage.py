#!/usr/bin/env python3
"""Compare docs/rpc-coverage-6.1.1.csv with what the server really answers.

Every RPC of the client descriptor gets one empty request through the whole
Application: as the ordinary account, with the main live switch on, with a Dream
capture, and as the media account. Who answers, and why a request is refused, gives
default_status, module and media_module. Only scope_limit is written by hand, and
every route that some account can use must have one.

An answer here means that a handler owns the route. It does not mean that the
original function is complete; scope_limit says what is missing.

Needs the client descriptor and an installed master-json directory. No network,
game process or existing account is used.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import io
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TABLE = ROOT / "docs/rpc-coverage-6.1.1.csv"
DESCRIPTOR = ROOT / "data/protocol/idolypride-6.1.1.pb"
COLUMNS = ("rpc_path", "request_type", "response_type", "default_status", "module", "media_module", "scope_limit")
UNSUPPORTED = "no_imported_user_fixture_assumed"

# Refusals that every request meets until something outside the game is supplied.
REFUSALS = {
    "No local text fixture": "fixture_only",
    "event_disabled_or_outside_period": "needs_enabled_event",
    "Preserved photo scene unlocks are unavailable": "needs_private_capture",
    "VENUS capture unavailable": "needs_private_capture",
}
# Refused at the end of every request, also with all data in place.
NEVER_SUCCEEDS = frozenset({"/api.Photo/CreateShootings"})
# What a handler tells the media account when a route is closed to it.
MEDIA_CLOSED = "The media account has no"


class _Call:
    """The part of a gRPC context that Application uses."""

    def __init__(self, *metadata):
        self._metadata = metadata

    def invocation_metadata(self):
        return self._metadata

    def set_trailing_metadata(self, metadata):
        """What a refusal tells the game; the table does not record it."""

    def abort(self, code, details):
        from idoly_local.rpc import RpcCode, RpcFailure
        raise RpcFailure(RpcCode(code), details)


def probe(app) -> dict[str, tuple[str, str]]:
    """Map every answered route to (module, refusal or an empty string)."""
    from idoly_local.rpc import RpcFailure
    owners = []

    def watch(component):
        handle, name = component.handle, type(component).__module__.rpartition(".")[2]

        def watched(*args, **options):
            try:
                reply = handle(*args, **options)
            except BaseException:
                owners.append(name)
                raise
            if reply is not None:
                owners.append(name)
            return reply

        component.handle = watched

    # Asked by the tutorial messages first; whoever answers inside is the owner.
    watch(app.tutorial_messages.messages)
    for component in vars(app).values():
        if hasattr(component, "handle") and component is not app.features:
            watch(component)
    for feature in app.features.context.features:
        watch(feature)
    token, _profile = app.state.login(app.profile)
    answers = {}
    for number, path in enumerate(sorted(app.schema.methods), 1):
        owners.clear()
        refusal = ""
        try:
            app.handle(path, b"", _Call(("x-auth-token", token), ("x-app-request-id", str(number))))
        except RpcFailure as failure:
            refusal = failure.details
        if not refusal.startswith(("No local handler", "Unsupported local RPC method")):
            answers[path] = (owners[0] if owners else "application", refusal)
    return answers


def applications(schema, master_dir, directory):
    """Yield (name, Application) for the cases that the table describes."""
    from idoly_local.application import Application
    from idoly_local.catalog import FixtureStore
    from idoly_local.gameplay import seed_starter_profile
    from idoly_local.media_runtime import prepare_media_profile
    from idoly_local.state import State

    served = schema.response_type("/api.Master/Get")()
    served.masterTag.version = "served"

    def build(name, **options):
        state = State(directory / (name + ".db"))
        if options.get("media_mode"):
            options["photo_scene_access"] = prepare_media_profile(state, schema, "probe", master_dir)
        else:
            seed_starter_profile(state, schema, "probe", master_dir)
        return name, Application(schema, state, FixtureStore(directory / "fixtures", schema), "probe",
                                 served.SerializeToString(), master_dir, **options)

    yield build("ordinary")
    yield build("live", experimental_main_live=True, live_engine=object())
    name, app = build("dream")
    # A capture that exists but cannot be read shows who owns the Dream routes.
    app.dream.capture_catalog_path = directory / "dream-private-catalog.json"
    app.dream.capture_catalog_path.write_text("{}")
    yield name, app
    yield build("media", media_mode=True, experimental_main_live=True, live_engine=object())


def status(path, method, answers) -> tuple[str, str]:
    """Return default_status and module; ``answers`` maps an account to its probe."""
    if method.client_streaming or method.server_streaming:
        return "unsupported_streaming", ""
    for account, unavailable in (("live", "default_off_experiment"), ("dream", "needs_private_capture"),
                                 ("media", "media_account_only")):
        if path in answers["ordinary"] or path not in answers.get(account, {}):
            continue
        return unavailable, "" if account == "media" else answers[account][path][0]
    if path not in answers["ordinary"]:
        return "unsupported_by_default", ""
    module, refusal = answers["ordinary"][path]
    if path in NEVER_SUCCEEDS:
        return "recognized_but_unavailable", module
    return next((name for text, name in REFUSALS.items() if text in refusal), "restricted_local_handler"), module


def read(path=TABLE) -> dict[str, dict[str, str]]:
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return {row["rpc_path"]: row for row in csv.DictReader(stream)}


def rebuild(schema, answers, saved) -> list[dict[str, str]]:
    """Derive every column but scope_limit, which is kept from ``saved``."""
    rows = []
    for path, method in sorted(schema.methods.items()):
        state, module = status(path, method, answers)
        media, refusal = answers["media"].get(path, ("", ""))
        if MEDIA_CLOSED in refusal or path in NEVER_SUCCEEDS:
            media = ""
        scope = (saved.get(path) or {}).get("scope_limit") or ""
        if state == "unsupported_by_default":
            scope = UNSUPPORTED
        elif scope == UNSUPPORTED:
            scope = ""
        rows.append(dict(zip(COLUMNS, (path, method.input_type.full_name, method.output_type.full_name,
                                       state, module, media, scope))))
    return rows


def render(rows) -> str:
    stream = io.StringIO()
    writer = csv.DictWriter(stream, COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def current(master_dir, descriptor=DESCRIPTOR) -> list[dict[str, str]]:
    from idoly_local.schema import Schema
    schema = Schema.from_descriptor_set(descriptor)
    with tempfile.TemporaryDirectory(prefix="idoly-rpc-coverage-") as directory:
        answers = {name: probe(app) for name, app in applications(schema, Path(master_dir), Path(directory))}
    return rebuild(schema, answers, read())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--master-dir", type=Path, required=True, help="installed master-json directory")
    parser.add_argument("--descriptor-set", type=Path, default=DESCRIPTOR)
    parser.add_argument("--check", action="store_true", help="only compare; exit 1 on a difference")
    args = parser.parse_args(argv)
    rows = current(args.master_dir, args.descriptor_set)
    missing = [row["rpc_path"] for row in rows if not row["scope_limit"]]
    if missing:
        print("Write scope_limit for: " + ", ".join(missing), file=sys.stderr)
    text = render(rows)
    changed = text != TABLE.read_text(encoding="utf-8")
    if changed and not args.check:
        TABLE.write_text(text, encoding="utf-8")
    for name, count in Counter(row["default_status"] for row in rows).most_common():
        print(f"{count:4} {name}")
    print("changed" if changed else "unchanged")
    return 1 if missing or changed and args.check else 0


if __name__ == "__main__":
    raise SystemExit(main())
