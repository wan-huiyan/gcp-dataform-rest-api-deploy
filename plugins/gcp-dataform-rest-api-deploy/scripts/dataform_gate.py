#!/usr/bin/env python3
"""Check every release config before and after a Dataform change. Standard library only.

  snapshot  compile every release config in a repository and save the result
  compare   say which release configs a change broke
  call      one Dataform API call that fails on any error (use it instead of bare curl)
  wait      poll a workflow invocation until it ends

Exit codes: 0 ok, 1 something is broken or failed, 2 could not check.
Exit 2 is never a pass.

REPO and WORKSPACE are full resource names, not URLs:
  projects/P/locations/L/repositories/R
  projects/P/locations/L/repositories/R/workspaces/W

The token is read from DATAFORM_TOKEN, or from `gcloud auth print-access-token`.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

API = "https://dataform.googleapis.com/v1beta1"
OK, BROKEN, CANNOT_CHECK = 0, 1, 2


class ApiError(Exception):
    """The call did not give an answer we can trust."""


# ---------- reading responses ----------

def parse_response(status: int, body: str, expect: str = "ok") -> dict:
    """Return the response as a dict, or raise ApiError.

    expect="ok":          any JSON object without an "error" key. `{}` is success.
    expect="name":        the object must also carry a resource name.
    expect="compilation": a compilation result name is required. The caller then
                          reads compilationErrors.
    """
    text = body.strip()
    data = None
    if text:
        try:
            data = json.loads(text)
        except ValueError:
            data = None
    if isinstance(data, dict) and "error" in data:
        err = data["error"] if isinstance(data["error"], dict) else {"message": data["error"]}
        raise ApiError(f"HTTP {status} {err.get('status', '')}: {err.get('message', '')}".strip())
    if not 200 <= status < 300:
        raise ApiError(f"HTTP {status}: {text[:200] or 'empty body'}")
    if not text:
        raise ApiError(f"HTTP {status} with an empty body")
    if not isinstance(data, dict):
        raise ApiError(f"HTTP {status} but the body is not a JSON object: {text[:200]}")
    if expect in ("name", "compilation") and not data.get("name"):
        what = "compilation result name" if expect == "compilation" else "resource name"
        raise ApiError(f"HTTP {status} but the response has no {what}: {text[:200]}")
    return data


# ---------- HTTP ----------

def _base_and_token() -> tuple[str, str]:
    override = os.environ.get("DATAFORM_API_BASE")
    if override:
        # Test hook. Local only, so a real token can never be sent elsewhere.
        if not override.startswith("http://127.0.0.1:"):
            raise ApiError("DATAFORM_API_BASE may only point at http://127.0.0.1:<port>")
        return override.rstrip("/"), "test-token"
    token = os.environ.get("DATAFORM_TOKEN")
    if not token:
        try:
            token = subprocess.run(
                ["gcloud", "auth", "print-access-token"],
                check=True, capture_output=True, text=True, timeout=60,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError) as exc:
            raise ApiError(f"no access token (set DATAFORM_TOKEN or log in with gcloud): {exc}")
    return API, token


def request(method: str, path: str, data: dict | None = None, expect: str = "ok") -> dict:
    base, token = _base_and_token()
    req = urllib.request.Request(
        f"{base}/{path.lstrip('/')}",
        method=method,
        data=None if data is None else json.dumps(data).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            status, body = resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        status, body = exc.code, exc.read().decode("utf-8", "replace")
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise ApiError(f"request failed: {exc}")
    return parse_response(status, body, expect)


# ---------- snapshot ----------

def list_release_configs(repo: str) -> list[dict]:
    configs: list[dict] = []
    token = ""
    while True:
        query = {"pageSize": "100"}
        if token:
            query["pageToken"] = token
        page = request("GET", f"{repo}/releaseConfigs?{urllib.parse.urlencode(query)}")
        if page.get("unreachable"):
            raise ApiError(f"some locations were unreachable: {page['unreachable']}")
        configs += page.get("releaseConfigs", [])
        token = page.get("nextPageToken", "")
        if not token:
            break
    if not configs:
        # Checking nothing must not look like a pass.
        raise ApiError("no release configs found. Check the repository name and your access")
    return configs


def compile_one(repo: str, config: dict, workspace: str | None) -> dict:
    """Compile one release config, or the workspace with that config's settings."""
    if workspace:
        body: dict = {"workspace": workspace}
        if config.get("codeCompilationConfig"):
            body["codeCompilationConfig"] = config["codeCompilationConfig"]
    else:
        body = {"releaseConfig": config["name"]}
    try:
        result = request("POST", f"{repo}/compilationResults", body, expect="compilation")
    except ApiError as exc:
        return {"status": "cannot_check", "errors": [str(exc)]}
    # The file is part of the error: the same message in a second file is a new error.
    errors = [": ".join(filter(None, (e.get("path"), e.get("message", "(no message)"))))
              for e in result.get("compilationErrors", [])]
    return {
        "status": "compile_error" if errors else "pass",
        "errors": errors,
        "compilationResult": result["name"],
        "commit": result.get("resolvedGitCommitSha"),
    }


def snapshot(repo: str, workspace: str | None) -> dict:
    results = {}
    for config in list_release_configs(repo):
        results[config["name"].split("/")[-1]] = compile_one(repo, config, workspace)
    return {"repo": repo, "workspace": workspace, "releaseConfigs": results}


def exit_code_for_snapshot(snap: dict) -> int:
    statuses = {r["status"] for r in snap["releaseConfigs"].values()}
    if "compile_error" in statuses:
        return BROKEN
    return CANNOT_CHECK if "cannot_check" in statuses else OK


def print_snapshot(snap: dict) -> None:
    label = {"pass": "PASS", "compile_error": "FAIL", "cannot_check": "CANNOT CHECK"}
    for name, result in sorted(snap["releaseConfigs"].items()):
        print(f"{label[result['status']]:<13}{name}")
        for message in result["errors"][:5]:
            print(f"             {message[:200]}")


# ---------- compare ----------

def compare(before: dict, after: dict) -> tuple[int, list[str]]:
    """Blame only what the change did. Return (exit code, report lines)."""
    if before.get("repo") != after.get("repo"):
        return CANNOT_CHECK, [f"CANNOT CHECK  snapshots are of different repositories: "
                              f"{before.get('repo')} and {after.get('repo')}"]
    old, new = before.get("releaseConfigs", {}), after.get("releaseConfigs", {})
    if not old or not new:
        return CANNOT_CHECK, ["CANNOT CHECK  a snapshot holds no release configs"]
    lines, broke, unknown = [], False, False
    for name in sorted(set(old) | set(new)):
        was, now = old.get(name), new.get(name)
        if now is None:
            unknown = True
            lines.append(f"CANNOT CHECK  {name}: in the first snapshot, not in the second")
            continue
        if now["status"] == "cannot_check" or (was and was["status"] == "cannot_check"):
            unknown = True
            why = now if now["status"] == "cannot_check" else was
            lines.append(f"CANNOT CHECK  {name}: {'; '.join(why['errors'])[:300]}")
            continue
        if now["status"] == "pass":
            fixed = was and was["status"] == "compile_error"
            lines.append(f"{'FIXED' if fixed else 'OK':<14}{name}")
            continue
        added = list((Counter(now["errors"]) - Counter(was["errors"] if was else [])).elements())
        if added:
            broke = True
            lines.append(f"BROKEN        {name}: {len(added)} new compile error(s)")
            lines += [f"              {e[:200]}" for e in added[:5]]
        else:
            lines.append(f"ALREADY BROKEN {name}: same errors before the change")
    return (BROKEN if broke else CANNOT_CHECK if unknown else OK), lines


# ---------- wait ----------

def wait(invocation: str, timeout: float, interval: float) -> tuple[int, str]:
    deadline = time.monotonic() + timeout
    failures = 0
    while True:
        try:
            state = request("GET", invocation, expect="name").get("state", "")
            failures = 0
        except ApiError as exc:
            failures += 1
            if failures >= 3:
                return CANNOT_CHECK, f"CANNOT CHECK  three polls failed in a row: {exc}"
            state = ""
        if state == "SUCCEEDED":
            return OK, "SUCCEEDED"
        if state in ("FAILED", "CANCELLED"):
            return BROKEN, state
        if time.monotonic() >= deadline:
            return CANNOT_CHECK, f"CANNOT CHECK  still {state or 'unknown'} after {timeout:.0f}s"
        time.sleep(interval)


# ---------- command line ----------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("snapshot", help="compile every release config and save the result")
    p.add_argument("--repo", required=True)
    p.add_argument("--workspace", help="compile this workspace with each release config's settings (before you push)")
    p.add_argument("--out", required=True)

    p = sub.add_parser("compare", help="say which release configs the change broke")
    p.add_argument("before")
    p.add_argument("after")

    p = sub.add_parser("call", help="one API call that fails on any error")
    p.add_argument("method", choices=["GET", "POST", "PATCH", "DELETE"])
    p.add_argument("path", help="resource path after /v1beta1/")
    p.add_argument("--data", help="JSON body, or @file")
    p.add_argument("--expect", choices=["ok", "name", "compilation"], default="ok")

    p = sub.add_parser("wait", help="poll a workflow invocation until it ends")
    p.add_argument("invocation")
    p.add_argument("--timeout", type=float, default=1800)
    p.add_argument("--interval", type=float, default=15)

    args = parser.parse_args(argv)

    try:
        if args.command == "snapshot":
            # A result left from an earlier run must not stand in for this one.
            if os.path.exists(args.out):
                os.remove(args.out)
            snap = snapshot(args.repo, args.workspace)
            with open(args.out, "w") as fh:
                json.dump(snap, fh, indent=2)
            print_snapshot(snap)
            return exit_code_for_snapshot(snap)
        if args.command == "compare":
            with open(args.before) as fh:
                before = json.load(fh)
            with open(args.after) as fh:
                after = json.load(fh)
            code, lines = compare(before, after)
            print("\n".join(lines))
            print({OK: "RESULT: no release config was broken by this change",
                   BROKEN: "RESULT: this change broke at least one release config",
                   CANNOT_CHECK: "RESULT: could not check. Do not treat this as a pass"}[code])
            return code
        if args.command == "call":
            data = None
            if args.data:
                raw = args.data
                if raw.startswith("@"):
                    with open(raw[1:]) as fh:
                        raw = fh.read()
                data = json.loads(raw)
            result = request(args.method, args.path, data, expect=args.expect)
            print(json.dumps(result, indent=2))
            if args.expect == "compilation" and result.get("compilationErrors"):
                print(f"FAILED: {len(result['compilationErrors'])} compile error(s)", file=sys.stderr)
                return BROKEN
            return OK
        code, message = wait(args.invocation, args.timeout, args.interval)
        print(message)
        return code
    except ApiError as exc:
        print(f"CANNOT CHECK  {exc}", file=sys.stderr)
        return CANNOT_CHECK
    except (OSError, ValueError) as exc:
        print(f"CANNOT CHECK  {exc}", file=sys.stderr)
        return CANNOT_CHECK
    except (AttributeError, KeyError, TypeError) as exc:
        # A snapshot file or a response of the wrong shape. Exit 1 would mean "broken".
        print(f"CANNOT CHECK  unexpected data: {exc!r}", file=sys.stderr)
        return CANNOT_CHECK


if __name__ == "__main__":
    sys.exit(main())
