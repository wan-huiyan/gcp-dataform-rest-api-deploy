/**
 * The demo the README quotes: its committed output, and what it claims.
 */
import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");

describe("the demo against a local stand-in", () => {
  const run = spawnSync("python3", [join(ROOT, "examples", "demo.py")], { encoding: "utf8" });
  const [plain, checked, denied] = run.stdout.split(/^== \d\. /m).slice(1);

  it("prints what examples/demo-output.txt holds", () => {
    assert.equal(run.status, 0, run.stderr);
    assert.equal(run.stdout, readFileSync(join(ROOT, "examples", "demo-output.txt"), "utf8"));
  });

  it("shows the plain deploy succeeding and breaking the second release config", () => {
    for (const call of ["writeFile", "commit", "push"]) assert.match(plain, new RegExp(`:${call} -> 200`));
    assert.match(plain, /PASS {9}daily\nFAIL {9}weekly/);
  });

  it("shows the check stopping the same change before the push", () => {
    assert.match(checked, /BROKEN {8}weekly/);
    assert.doesNotMatch(checked, /:(commit|push) ->/);
    assert.match(checked, /Pushes the stand-in received: 0/);
  });

  it("shows a 403 as could-not-check, with nothing pushed", () => {
    assert.match(denied, /CANNOT CHECK weekly\n +HTTP 403 PERMISSION_DENIED/);
    assert.match(denied, /\(exit 2\)/);
    assert.doesNotMatch(denied, /:(writeFile|commit|push) ->/);
    assert.match(denied, /Pushes the stand-in received: 0/);
  });
});
