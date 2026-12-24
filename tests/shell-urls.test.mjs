/**
 * The documented commands, run through real shells.
 *
 * zsh, the default Mac shell, reads a colon right after an unbraced variable as a
 * modifier: "$WS" followed by ":commit" loses letters. So every variable that is
 * followed by a colon needs braces. A missing shell fails these tests.
 */
import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync, readdirSync } from "node:fs";
import { join, dirname, relative } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SKILL_DIR = join(ROOT, "plugins", "gcp-dataform-rest-api-deploy");
const DOCS = [
  join(ROOT, "README.md"),
  join(SKILL_DIR, "SKILL.md"),
  ...readdirSync(join(SKILL_DIR, "references"))
    .filter((f) => f.endsWith(".md"))
    .map((f) => join(SKILL_DIR, "references", f)),
];
const UNBRACED = /\$[A-Za-z_][A-Za-z0-9_]*:/;
const SHELLS = [
  ["zsh", ["-f", "-c"]],
  ["bash", ["--norc", "--noprofile", "-c"]],
];

/** Every quoted URL given to `dataform_gate.py call` in a fenced block. */
function documentedUrls() {
  const found = [];
  for (const file of DOCS) {
    for (const [, block] of readFileSync(file, "utf8").matchAll(/```bash\n([\s\S]*?)```/g)) {
      for (const [, url] of block.matchAll(/\bcall (?:GET|POST) "([^"]*)"/g)) {
        found.push({ file: relative(ROOT, file), url });
      }
    }
  }
  return found;
}

/** What the URL should be: each variable replaced by its value, nothing else touched. */
const value = (name) => `projects/p/locations/r/repositories/${name.toLowerCase()}.x/y`;
const names = (url) => [...url.matchAll(/\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?/g)].map((m) => m[1]);
const expected = (url) => url.replace(/\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?/g, (_, n) => value(n));

function build(shell, flags, url) {
  const setup = [...new Set(names(url))].map((n) => `${n}='${value(n)}'`).join("\n");
  const run = spawnSync(shell, [...flags, `${setup}\nprintf '%s' "${url}"`], { encoding: "utf8" });
  assert.ok(!run.error, `could not check: ${shell} did not start (${run.error?.message})`);
  assert.equal(run.status, 0, `${shell}: ${url}: ${run.stderr}`);
  return run.stdout;
}

describe("Documented URLs survive the shell", () => {
  it("has no variable followed by a colon without braces", () => {
    const bad = [];
    for (const file of DOCS) {
      readFileSync(file, "utf8").split("\n").forEach((line, i) => {
        if (UNBRACED.test(line)) bad.push(`${relative(ROOT, file)}:${i + 1}: ${line.trim()}`);
      });
    }
    assert.deepEqual(bad, []);
  });

  it("finds the URL of every documented call", () => {
    const calls = DOCS.flatMap((f) => readFileSync(f, "utf8").match(/\bcall (?:GET|POST) /g) ?? []);
    assert.ok(calls.length > 0, "read no documented call");
    assert.equal(documentedUrls().length, calls.length);
  });

  for (const [shell, flags] of SHELLS) {
    it(`builds every documented URL unchanged in ${shell}`, () => {
      const urls = documentedUrls();
      assert.ok(urls.length > 0, "read no documented URL");
      const wrong = urls
        .map((u) => ({ ...u, built: build(shell, flags, u.url), want: expected(u.url) }))
        .filter((u) => u.built !== u.want)
        .map((u) => `${u.file}: ${u.url} became ${u.built}`);
      assert.deepEqual(wrong, []);
    });
  }

  it("would catch the fault: zsh drops letters without braces", () => {
    assert.equal(build("zsh", ["-f", "-c"], "$WS:commit"), `${value("WS")}ommit`);
  });
});
