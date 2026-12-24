#!/usr/bin/env python3
"""A made-up repository with two release configs, served by a local stand-in.

No Google Cloud account is used and nothing is compiled. The stand-in is scripted:
`weekly` fails once the new file is in the code it is asked to compile, and in the
last part it answers every compile request with HTTP 403. The gate is run as in
SKILL.md.

    python3 examples/demo.py
"""
import base64
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "plugins/gcp-dataform-rest-api-deploy/scripts/dataform_gate.py"
FIXTURES = ROOT / "tests/fixtures"
REPO = "projects/example-project/locations/us-central1/repositories/example-repo"
WS = f"{REPO}/workspaces/my-change"
NEW_FILE = "definitions/orders_summary.sqlx"

WRITE = {"path": NEW_FILE, "contents": base64.b64encode(b"SELECT 1").decode()}
COMMIT = {"author": {"name": "Demo", "emailAddress": "demo@example.com"},
          "commitMessage": "feat: add model", "paths": [NEW_FILE]}
PUSH = {"remoteBranch": "main"}


class Repository:
    def __init__(self, deny_compile=False):
        self.deny_compile = deny_compile
        self.workspace, self.committed, self.main = set(), set(), set()
        self.pushes = 0


repository = Repository()


class StandIn(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, text, status=200):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self):
        self.reply(json.dumps({"releaseConfigs": [
            {"name": f"{REPO}/releaseConfigs/daily"},
            {"name": f"{REPO}/releaseConfigs/weekly", "codeCompilationConfig": {"tablePrefix": "wk"}},
        ]}))

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        action = self.path.rsplit(":", 1)[-1]
        if action == "writeFile":
            repository.workspace.add(body["path"])
        elif action == "commit":
            repository.committed |= repository.workspace
        elif action == "push":
            repository.main |= repository.committed
            repository.pushes += 1
        elif repository.deny_compile:
            return self.reply((FIXTURES / "http_403_permission_denied.json").read_text(), 403)
        else:
            files = repository.main | (repository.workspace if "workspace" in body else set())
            weekly = (body.get("releaseConfig", "").endswith("/weekly")
                      or body.get("codeCompilationConfig", {}).get("tablePrefix") == "wk")
            broken = weekly and NEW_FILE in files
            return self.reply((FIXTURES / ("compile_error.json" if broken else "compile_success.json")).read_text())
        self.reply("{}")


def main():
    global repository
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StandIn)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    env = {**os.environ, "DATAFORM_API_BASE": base}

    def plain(action, body):
        request = urllib.request.Request(f"{base}/{WS}:{action}", data=json.dumps(body).encode(), method="POST")
        with urllib.request.urlopen(request) as response:
            print(f"POST workspaces/my-change:{action} -> {response.status} {response.read().decode()}", flush=True)

    with tempfile.TemporaryDirectory() as tmp:
        def gate(label, *args):
            print(f"$ dataform_gate.py {label}", flush=True)
            code = subprocess.run([sys.executable, str(GATE), *args], env=env, cwd=tmp,
                                  stderr=subprocess.STDOUT).returncode
            print(f"(exit {code})\n", flush=True)
            return code

        def look(name):
            return gate(f"snapshot --out {name}", "snapshot", "--repo", REPO, "--out", name)

        def checked_deploy():
            """SKILL.md steps 1 to 4: commit and push only if every step before them exits 0."""
            if look("before.json") == 2:
                print("The check could not run, so nothing is written, committed or pushed.")
                return
            plain("writeFile", WRITE)
            print()
            gate("snapshot --workspace WS --out pre.json", "snapshot", "--repo", REPO,
                 "--workspace", WS, "--out", "pre.json")
            if gate("compare before.json pre.json", "compare", "before.json", "pre.json") != 0:
                print("compare did not exit 0, so nothing is committed or pushed.")
                return
            plain("commit", COMMIT)
            plain("push", PUSH)

        print("== 1. Plain deploy: write, commit, push, no check\n", flush=True)
        for action, body in (("writeFile", WRITE), ("commit", COMMIT), ("push", PUSH)):
            plain(action, body)
        print("\nEvery call succeeded. Compiling the release configs afterwards:\n")
        look("now.json")

        print("== 2. The same change, with the check\n", flush=True)
        repository = Repository()
        checked_deploy()
        print(f"Pushes the stand-in received: {repository.pushes}\n")
        look("after.json")

        print("== 3. The caller may not compile: every compile request gets HTTP 403\n", flush=True)
        repository = Repository(deny_compile=True)
        old = "import json,sys;print(len(json.load(sys.stdin).get('compilationErrors',[])))"
        saved = (FIXTURES / "http_403_permission_denied.json").read_text()
        count = subprocess.run([sys.executable, "-c", old], input=saved, capture_output=True,
                               text=True).stdout.strip()
        print("The check this repository shipped before 1.5.0, given that response:")
        print(f"  compile errors counted: {count}  -> it printed PASSED\n")
        checked_deploy()
        print(f"Pushes the stand-in received: {repository.pushes}")
    server.shutdown()


if __name__ == "__main__":
    main()
