# Check every release config before and after a Dataform change

[![GitHub release](https://img.shields.io/github/v/release/wan-huiyan/gcp-dataform-rest-api-deploy)](https://github.com/wan-huiyan/gcp-dataform-rest-api-deploy/releases) [![Claude Code](https://img.shields.io/badge/Claude_Code-skill-orange)](https://claude.com/claude-code) [![license](https://img.shields.io/github/license/wan-huiyan/gcp-dataform-rest-api-deploy)](LICENSE)

For teams where several production release configs share one Dataform repository.
One new or renamed `.sqlx` file can stop a release config you were not working on.
This Claude Code skill compiles every release config before and after your change
and says which ones you broke.

It works beside Google's own tools. The
[Dataform remote MCP server](https://docs.cloud.google.com/dataform/docs/use-dataform-mcp)
can write, commit, push, compile and invoke; run this check around it.

## The check

A made-up repository with release configs `daily` and `weekly`, served by a local
stand-in (`python3 examples/demo.py`, full output in
[examples/demo-output.txt](examples/demo-output.txt)):

```text
$ dataform_gate.py compare before.json pre.json
OK            daily
BROKEN        weekly: 1 new compile error(s)
              definitions/orders_summary.sqlx: Duplicate action name detected: orders_summary
RESULT: this change broke at least one release config
```

A failed call is never a pass. An error response, an empty body or a compile
response with no result name exits 2, "could not check". Versions before 1.5.0 of
this skill counted zero errors in an HTTP 401 body and printed PASSED.

**Tested** on saved responses against a local stand-in (`npm test`). The HTTP 401
response is a real one; the others are written from Google's public API
description. It has **not** been run against a live Dataform repository.

## Install

```bash
/plugin marketplace add wan-huiyan/gcp-dataform-rest-api-deploy
/plugin install gcp-dataform-rest-api-deploy@wan-huiyan-gcp-dataform-rest-api-deploy
```

Or copy the skill folder:

```bash
git clone --depth 1 https://github.com/wan-huiyan/gcp-dataform-rest-api-deploy.git /tmp/gcp-dataform-rest-api-deploy
mkdir -p ~/.claude/skills && cp -R /tmp/gcp-dataform-rest-api-deploy/plugins/gcp-dataform-rest-api-deploy ~/.claude/skills/gcp-dataform-rest-api-deploy
```

For Cursor, copy the same folder to `~/.cursor/skills/gcp-dataform-rest-api-deploy`.

## Use

Ask Claude:

```
Add this .sqlx model to Dataform and check that no release config breaks.
```

Or run the script in CI:

```bash
GATE=plugins/gcp-dataform-rest-api-deploy/scripts/dataform_gate.py
REPO=projects/PROJECT/locations/REGION/repositories/REPO
python3 $GATE snapshot --repo $REPO --out before.json                 # before the change
python3 $GATE snapshot --repo $REPO --workspace $REPO/workspaces/WS --out pre.json
python3 $GATE compare before.json pre.json                            # before you push
python3 $GATE snapshot --repo $REPO --out after.json
python3 $GATE compare before.json after.json                          # after you push
```

Exit 0 means nothing broke, 1 means something did, 2 means it could not check.

## What else is in the skill

| File | Holds |
|---|---|
| [SKILL.md](plugins/gcp-dataform-rest-api-deploy/SKILL.md) | the check, step by step |
| [references/rest-lifecycle.md](plugins/gcp-dataform-rest-api-deploy/references/rest-lifecycle.md) | write, commit, push, compile, invoke, wait through the REST API |
| [references/gotchas.md](plugins/gcp-dataform-rest-api-deploy/references/gotchas.md) | 16 traps with their symptoms |
| [references/recipes.md](plugins/gcp-dataform-rest-api-deploy/references/recipes.md) | atomic rename, rollback, drift-check follow-up |

## Limits

- Uses the `v1beta1` API.
- The before-you-push check compiles the workspace files. A release config pinned to
  a tag, commit or other branch is only checked after the push.
- A clean compile is not correct data. Query the tables after a run.
- Python 3 and either `gcloud` or a token in `DATAFORM_TOKEN`.

History: [CHANGELOG.md](CHANGELOG.md). Licence: [MIT](LICENSE).
