#!/usr/bin/env python3
"""A made-up repository with two release configs, served by a local stand-in.

No Google Cloud account is used. The stand-in says `weekly` stops compiling once
the workspace holds the new file, and the gate is run exactly as in SKILL.md.

    python3 examples/demo.py
"""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "plugins/gcp-dataform-rest-api-deploy/scripts/dataform_gate.py"
FIXTURES = ROOT / "tests/fixtures"
REPO = "projects/example-project/locations/us-central1/repositories/example-repo"


class StandIn(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, text):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self):
        self.reply(json.dumps({"releaseConfigs": [
            {"name": f"{REPO}/releaseConfigs/daily"},
            {"name": f"{REPO}/releaseConfigs/weekly", "codeCompilationConfig": {"tablePrefix": "wk"}},
        ]}))

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        breaks = "workspace" in body and body.get("codeCompilationConfig", {}).get("tablePrefix") == "wk"
        self.reply((FIXTURES / ("compile_error.json" if breaks else "compile_success.json")).read_text())


def main():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StandIn)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = {**os.environ, "DATAFORM_API_BASE": f"http://127.0.0.1:{server.server_port}"}

    with tempfile.TemporaryDirectory() as tmp:
        def gate(label, *args):
            print(f"$ dataform_gate.py {label}", flush=True)
            code = subprocess.run([sys.executable, str(GATE), *args], env=env, cwd=tmp).returncode
            print(f"(exit {code})\n", flush=True)

        gate("snapshot --out before.json", "snapshot", "--repo", REPO, "--out", "before.json")
        gate("snapshot --workspace WS --out pre.json", "snapshot", "--repo", REPO,
             "--workspace", f"{REPO}/workspaces/my-change", "--out", "pre.json")
        gate("compare before.json pre.json", "compare", "before.json", "pre.json")
    server.shutdown()

    old = "import json,sys;print(len(json.load(sys.stdin).get('compilationErrors',[])))"
    saved = (FIXTURES / "http_401_unauthenticated.json").read_text()
    count = subprocess.run([sys.executable, "-c", old], input=saved, capture_output=True, text=True).stdout.strip()
    print("The check this repository shipped before 1.5.0, given a saved HTTP 401 response:")
    print(f"  compile errors counted: {count}  -> it printed PASSED")


if __name__ == "__main__":
    main()
