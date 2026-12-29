"""Play further requests on a redroid guest that stays switched on (QA only).

Most of a game check is preparation: building the app, booting the guest and
letting the game download its data. A run with bench=keep plays its own case
and then waits for requests from later runs of the same workflow on the work
branch: bench=feed builds a new app first, bench=again plays another case with
the app that is already there. The app is installed over the old one, so the
downloads stay. Such a pass finds faults quickly; it never replaces the check
of a release, which starts from an empty guest.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

BRANCH = "ccr-135ccacf-oukoym"
REQUEST = re.compile(r"redroid-bench-request-\d{1,20}")
HEX40 = re.compile(r"[0-9a-f]{40}")
CASTS = {
    "original": [],
    "guests": ["--guest-cast", "own"],
    "mods-look-only": ["--guest-cast", "mods", "--look-only"],
    "beside-look-only": ["--guest-cast", "beside", "--look-only"],
    "panorama": ["--guest-cast", "panorama", "--render-scale", "0.25"],
    "panorama-look-only": ["--guest-cast", "panorama", "--look-only", "--render-scale", "0.25"],
    "panorama-dolly": ["--guest-cast", "panorama", "--render-scale", "0.25", "--panorama-camera", "Dolly"],
    "panorama-stage": ["--guest-cast", "panorama", "--render-scale", "0.25", "--panorama-camera", "Stage"],
}
# A whole song takes more than an hour on the software GPU; faults show in the first pictures.
CASTS.update({name + "-start": [*CASTS[name], "--start-only"] for name in ("panorama", "panorama-dolly", "panorama-stage")})
CASTS.update({f"panorama-{name.lower()}-start": [*CASTS["panorama"], "--panorama-camera", name, "--start-only"]
              for name in ("Drone", "Oshi")})
CASTS["panorama-queue"] = [*CASTS["panorama-stage-start"], "--queue-first"]
CASTS["panorama-cancel"] = [*CASTS["panorama-start"], "--cancel-started"]


def need(condition, code):
    if not condition:
        raise SystemExit(code)


def next_request(artifacts, seen, repository):
    """The oldest request of this workflow's own branch, never of a fork, that this guest has not read.

    The numbers of artifacts do not follow the time, so only their dates order them.
    """
    found = [a for a in artifacts if REQUEST.fullmatch(a.get("name", "")) and not a.get("expired")
             and a["id"] not in seen and a["workflow_run"].get("head_branch") == BRANCH
             and a["workflow_run"].get("repository_id") == a["workflow_run"].get("head_repository_id") == repository]
    return min(found, key=lambda a: (a["created_at"], a["id"]), default=None)


def checked(request, head_sha):
    need(type(request) is dict and request.get("sha") == head_sha and HEX40.fullmatch(head_sha), "bench_request_source_differs")
    # The guest may wait with an older script than the request's own, which knows its cases and plays them.
    need(re.fullmatch(r"[a-z][a-z-]{0,63}", str(request.get("cast"))), "bench_request_cast_invalid")
    label = request.get("song_label")
    need(type(label) is str and 1 <= len(label) <= 128 and not any(ord(c) < 32 for c in label), "bench_request_song_invalid")
    need(re.fullmatch(r"\d{0,20}", request.get("guest", "")), "bench_request_guest_invalid")
    need(request.get("input") is None or type(request["input"]) is int and request["input"] > 0, "bench_request_input_invalid")
    return request


def options(cast, descriptor_set):
    chosen = CASTS[cast]
    return ["--viewing-mode", "--no-orientation-wait", "--render-scale", "0.5", *chosen,
            *(["--descriptor-set", str(descriptor_set)] if chosen else [])]


def api(path, target=None):
    command = ["gh", "api", path]
    if target is None:
        return json.loads(subprocess.check_output(command))
    with open(target, "wb") as stream:
        subprocess.run(command, stdout=stream, check=True)


def unpack(archive, directory):
    if directory.exists():  # Read by a former version of this script.
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    with zipfile.ZipFile(archive) as pack:
        for member in pack.infolist():
            need(re.fullmatch(r"[A-Za-z0-9._-]{1,128}", member.filename) and member.filename not in (".", ".."), "bench_member_name_invalid")
            pack.extract(member, directory)
    archive.unlink()


def wait(arguments):
    """Wait for a request; leave its files in the work directory and its values in GITHUB_OUTPUT."""
    work, repo = arguments.work, os.environ["GITHUB_REPOSITORY"]
    work.mkdir(parents=True, exist_ok=True)
    state = work / "state.json"
    listing = lambda: api(f"repos/{repo}/actions/artifacts?per_page=100")["artifacts"]
    seen = json.loads(state.read_text()) if state.is_file() else {"input": str(arguments.input), "done": False}
    if "since" not in seen:
        seen.update(since=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), read=[])
    deadline, found = time.monotonic() + arguments.minutes * 60, None
    while not seen["done"] and found is None and time.monotonic() < deadline:
        try:
            found = next_request(listing(), seen["read"], int(os.environ["GITHUB_REPOSITORY_ID"]))
        except (subprocess.CalledProcessError, ValueError, KeyError) as error:
            print("listing failed:", type(error).__name__)
        if found is None:
            time.sleep(15)
            continue
        seen["read"].append(found["id"])
        state.write_text(json.dumps(seen))
        folder = work / f"request-{found['id']}"
        api(f"repos/{repo}/actions/artifacts/{found['id']}/zip", work / "request.zip")
        unpack(work / "request.zip", folder)
        request = checked(json.loads((folder / "request.json").read_text()), found["workflow_run"]["head_sha"])
        guest = request.get("guest") or ""
        # What nobody is named in was meant for a guest that was ready at that time.
        if guest != os.environ["GITHUB_RUN_ID"] if guest else found["created_at"] < seen["since"]:
            found = None
    if found is None:
        seen["done"] = True
        state.write_text(json.dumps(seen))
        return {"play": "no"}
    if request["input"] is not None:
        packed = api(f"repos/{repo}/actions/artifacts/{request['input']}")
        need(packed["workflow_run"]["id"] == found["workflow_run"]["id"], "bench_request_input_differs")
        api(f"repos/{repo}/actions/artifacts/{request['input']}/zip", work / "input.zip")
        unpack(work / "input.zip", folder / "input")
        seen["input"], seen["app"] = str(folder / "input"), request["sha"]
        state.write_text(json.dumps(seen))
    return {"play": "yes", "sha": request["sha"], "cast": request["cast"], "song": request["song_label"], "input": seen["input"]}


def play(arguments):
    evidence = arguments.input / "current-unified-observer.apk.evidence.json"
    return subprocess.run([sys.executable, "-B", "tools/run_actual_mv_export_qa.py", "--guest", "redroid",
                           "--serial", os.environ["REDROID_SERIAL"], "--apk", str(arguments.input / "current-unified-observer.apk"),
                           "--qa-evidence", str(evidence), *options(arguments.cast, arguments.descriptor_set), "--keep-data",
                           "--source-commit", json.loads(evidence.read_text())["qa_ui"]["source_commit"],
                           "--output-directory", str(arguments.output), "--song-label", arguments.song,
                           "--fps", "30", "--width", "256", "--height", "144",
                           "--startup-timeout", "3600", "--export-timeout", "14400"]).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    waiting = commands.add_parser("wait")
    waiting.add_argument("--work", type=Path, required=True)
    waiting.add_argument("--input", type=Path, required=True)
    waiting.add_argument("--minutes", type=int, default=75)
    playing = commands.add_parser("play")
    playing.add_argument("--input", type=Path, required=True)
    playing.add_argument("--cast", choices=tuple(CASTS), required=True)
    playing.add_argument("--song", required=True)
    playing.add_argument("--descriptor-set", type=Path, required=True)
    playing.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    if arguments.command == "play":
        raise SystemExit(play(arguments))
    result = wait(arguments)
    print(json.dumps(result, ensure_ascii=False))
    with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
        for key, value in result.items():
            stream.write(f"{key}={value}\n")


if __name__ == "__main__":
    main()
