/**
 * The gate script, run against a local stand-in for the Dataform API that serves saved responses.
 */
import { describe, it, before, after } from "node:test";
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { createServer } from "node:http";
import { existsSync, readFileSync, readdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SKILL_DIR = join(ROOT, "plugins", "gcp-dataform-rest-api-deploy");
const GATE = join(SKILL_DIR, "scripts", "dataform_gate.py");
const fixture = (name) => readFileSync(join(ROOT, "tests", "fixtures", name), "utf8");
const REPO = "projects/example-project/locations/us-central1/repositories/example-repo";
const WS = `${REPO}/workspaces/dev`;

let server;
let base;
let route = () => [404, "{}"];
const seen = [];

before(async () => {
  server = createServer((req, res) => {
    let body = "";
    req.on("data", (chunk) => (body += chunk));
    req.on("end", () => {
      const url = req.url.slice(1);
      const json = body ? JSON.parse(body) : null;
      seen.push({ method: req.method, url, body: json });
      const [status, text] = route(req.method, url, json);
      res.writeHead(status, { "Content-Type": "application/json" });
      res.end(text);
    });
  });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  base = `http://127.0.0.1:${server.address().port}`;
});
after(() => server.close());

function gate(...args) {
  return new Promise((done) => {
    const child = spawn("python3", [GATE, ...args], {
      env: { ...process.env, DATAFORM_API_BASE: base },
    });
    let out = "";
    child.stdout.on("data", (c) => (out += c));
    child.stderr.on("data", (c) => (out += c));
    child.on("close", (code) => done({ code, out }));
  });
}

const compile = () =>
  gate("call", "POST", `${REPO}/compilationResults`, "--data", "{}", "--expect", "compilation");

describe("one checked call, on saved responses", () => {
  it("passes a successful compile", async () => {
    route = () => [200, fixture("compile_success.json")];
    assert.equal((await compile()).code, 0);
  });

  it("fails a compile with errors", async () => {
    route = () => [200, fixture("compile_error.json")];
    assert.equal((await compile()).code, 1);
  });

  it("does not pass an HTTP error", async () => {
    route = () => [401, fixture("http_401_unauthenticated.json")];
    const { code, out } = await compile();
    assert.equal(code, 2);
    assert.match(out, /CANNOT CHECK.*401/);
  });

  it("does not pass an empty body", async () => {
    route = () => [200, fixture("empty_body.txt")];
    assert.equal((await compile()).code, 2);
  });

  it("does not pass a compile response with no result name", async () => {
    route = () => [200, "{}"];
    assert.equal((await compile()).code, 2);
  });

  it("does not pass an error object sent with status 200", async () => {
    route = () => [200, fixture("http_401_unauthenticated.json")];
    assert.equal((await compile()).code, 2);
  });

  it("does not pass an HTML error page", async () => {
    route = () => [502, "<html>Bad gateway</html>"];
    assert.equal((await compile()).code, 2);
  });

  for (const action of ["commit", "push", "writeFile", "pull", "removeFile"]) {
    it(`checks :${action}: {} passes; an error or an empty body does not`, async () => {
      const call = () => gate("call", "POST", `${WS}:${action}`, "--data", "{}");
      route = () => [200, fixture("commit_success.json")];
      assert.equal((await call()).code, 0);
      route = () => [403, '{"error":{"code":403,"status":"PERMISSION_DENIED","message":"no"}}'];
      assert.equal((await call()).code, 2);
      route = () => [200, ""];
      assert.equal((await call()).code, 2);
    });
  }

  it("the old one-line count treated the saved 401 as zero errors", () => {
    const old = "import json,sys;print(len(json.load(sys.stdin).get('compilationErrors',[])))";
    const run = spawnSync("python3", ["-c", old], {
      input: fixture("http_401_unauthenticated.json"),
      encoding: "utf8",
    });
    assert.equal(run.stdout.trim(), "0");
  });
});

/** A repository with release configs `daily` and `weekly`. `broken` decides which compiles fail. */
function repoRoute(broken, { pages = false } = {}) {
  const rc = (id, extra = {}) => ({ name: `${REPO}/releaseConfigs/${id}`, gitCommitish: "main", ...extra });
  return (method, url, body) => {
    if (url.startsWith(`${REPO}/releaseConfigs`)) {
      const daily = rc("daily");
      const weekly = rc("weekly", { codeCompilationConfig: { tablePrefix: "wk" } });
      if (!pages) return [200, JSON.stringify({ releaseConfigs: [daily, weekly] })];
      return url.includes("pageToken=next")
        ? [200, JSON.stringify({ releaseConfigs: [weekly] })]
        : [200, JSON.stringify({ releaseConfigs: [daily], nextPageToken: "next" })];
    }
    const target = body.releaseConfig
      ? body.releaseConfig.split("/").pop()
      : body.codeCompilationConfig?.tablePrefix === "wk"
        ? "weekly"
        : "daily";
    const where = body.workspace ? "workspace" : "main";
    return broken(target, where)
      ? [200, fixture("compile_error.json")]
      : [200, fixture("compile_success.json")];
  };
}

describe("every release config, before and after", () => {
  const dir = mkdtempSync(join(tmpdir(), "gate-"));
  const file = (name) => join(dir, name);
  const snap = (name, ...more) => gate("snapshot", "--repo", REPO, "--out", file(name), ...more);

  it("catches a new file that breaks a second release config, before the push", async () => {
    route = repoRoute((target, where) => target === "weekly" && where === "workspace");
    assert.equal((await snap("before.json")).code, 0);
    assert.equal((await snap("pre.json", "--workspace", WS)).code, 1);
    const { code, out } = await gate("compare", file("before.json"), file("pre.json"));
    assert.equal(code, 1);
    assert.match(out, /BROKEN\s+weekly/);
    assert.match(out, /OK\s+daily/);
  });

  it("compiles the workspace with each release config's own settings", () => {
    const sent = seen.filter((r) => r.body?.workspace).map((r) => r.body.codeCompilationConfig);
    assert.ok(sent.some((c) => c?.tablePrefix === "wk"));
  });

  it("does not blame the change for a config that was already broken", async () => {
    route = repoRoute((target) => target === "weekly");
    assert.equal((await snap("b2.json")).code, 1);
    await snap("a2.json");
    const { code, out } = await gate("compare", file("b2.json"), file("a2.json"));
    assert.equal(code, 0);
    assert.match(out, /ALREADY BROKEN weekly/);
  });

  it("sees a known message that appears in one more file", async () => {
    const errors = (...paths) =>
      JSON.stringify({ name: "x", compilationErrors: paths.map((path) => ({ path, message: "Missing dependency: a" })) });
    const only = (text) => (m, url) =>
      url.includes("releaseConfigs?") ? [200, JSON.stringify({ releaseConfigs: [{ name: "r/daily" }] })] : [200, text];
    route = only(errors("definitions/old.sqlx"));
    await snap("b6.json");
    route = only(errors("definitions/old.sqlx", "definitions/new.sqlx"));
    await snap("a6.json");
    const { code, out } = await gate("compare", file("b6.json"), file("a6.json"));
    assert.equal(code, 1, out);
    assert.match(out, /1 new compile error[\s\S]*new\.sqlx/);
  });

  it("cannot check a snapshot file of the wrong shape", async () => {
    for (const text of ["[]", "null", '{"releaseConfigs": {"daily": {}}}', "", "{"]) {
      writeFileSync(file("odd.json"), text);
      const { code, out } = await gate("compare", file("odd.json"), file("odd.json"));
      assert.equal(code, 2, `${text}: ${out}`);
      assert.doesNotMatch(out, /Traceback/);
    }
  });

  it("says cannot check, not pass, when the second look fails", async () => {
    route = repoRoute(() => false);
    await snap("b3.json");
    const listing = repoRoute(() => false);
    route = (m, url, body) => (url.includes("releaseConfigs?") ? listing(m, url, body) : [403, '{"error":{"message":"no"}}']);
    assert.equal((await snap("a3.json")).code, 2);
    assert.equal((await gate("compare", file("b3.json"), file("a3.json"))).code, 2);
  });

  it("leaves no old result behind when a snapshot cannot run", async () => {
    route = repoRoute(() => false);
    await snap("b5.json");
    await snap("a5.json");
    route = () => [401, fixture("http_401_unauthenticated.json")];
    assert.equal((await snap("a5.json")).code, 2);
    assert.equal(existsSync(file("a5.json")), false);
    assert.equal((await gate("compare", file("b5.json"), file("a5.json"))).code, 2);
  });

  it("says cannot check when a release config has disappeared", async () => {
    route = repoRoute(() => false);
    await snap("b4.json");
    const shrunk = JSON.parse(readFileSync(file("b4.json"), "utf8"));
    delete shrunk.releaseConfigs.weekly;
    writeFileSync(file("a4.json"), JSON.stringify(shrunk));
    assert.equal((await gate("compare", file("b4.json"), file("a4.json"))).code, 2);
  });

  it("reads every page of release configs", async () => {
    route = repoRoute(() => false, { pages: true });
    const { out } = await snap("p.json");
    assert.match(out, /daily/);
    assert.match(out, /weekly/);
  });

  it("does not pass when there is nothing to check", async () => {
    route = () => [200, "{}"];
    const { code, out } = await snap("none.json");
    assert.equal(code, 2);
    assert.match(out, /no release configs/);
  });
});

describe("waiting for an invocation", () => {
  const wait = () => gate("wait", `${REPO}/workflowInvocations/1`, "--interval", "0", "--timeout", "5");
  const state = (s) => () => [200, JSON.stringify({ name: "x", state: s })];

  it("ends on each final state", async () => {
    for (const [s, code] of [["SUCCEEDED", 0], ["FAILED", 1], ["CANCELLED", 1]]) {
      route = state(s);
      assert.equal((await wait()).code, code, s);
    }
  });

  it("gives up after repeated errors instead of looping", async () => {
    route = () => [403, '{"error":{"message":"no"}}'];
    assert.equal((await wait()).code, 2);
  });
});

describe("the documents use the checked calls", () => {
  const docs = [
    join(ROOT, "README.md"),
    join(SKILL_DIR, "SKILL.md"),
    ...readdirSync(join(SKILL_DIR, "references")).map((f) => join(SKILL_DIR, "references", f)),
  ];

  it("no page parses a response with a default that reads an error as success", () => {
    for (const path of docs) {
      const text = readFileSync(path, "utf8");
      assert.doesNotMatch(text, /get\('compilationErrors',\s*\[\]\)/, path);
      assert.doesNotMatch(text, /get\('state',\s*'RUNNING'\)/, path);
      assert.doesNotMatch(text, /curl[^\n]*-X (POST|DELETE)/, path);
    }
  });

  it("every recipe that writes stops at the first failed step", () => {
    const text = readFileSync(join(SKILL_DIR, "references", "recipes.md"), "utf8");
    const blocks = [...text.matchAll(/```bash\n([\s\S]*?)```/g)].map((m) => m[1]);
    const writing = blocks.filter((b) => /call POST/.test(b));
    assert.ok(writing.length >= 3);
    for (const block of writing) assert.match(block, /^set -euo pipefail\n/, block);
  });

  it("version is the same everywhere", () => {
    const read = (p) => JSON.parse(readFileSync(join(ROOT, p), "utf8"));
    const version = read("package.json").version;
    assert.equal(read("plugins/gcp-dataform-rest-api-deploy/.claude-plugin/plugin.json").version, version);
    assert.equal(read(".claude-plugin/marketplace.json").plugins[0].version, version);
    assert.match(readFileSync(join(SKILL_DIR, "SKILL.md"), "utf8"), new RegExp(`version: ${version.replaceAll(".", "\\.")}`));
  });
});
