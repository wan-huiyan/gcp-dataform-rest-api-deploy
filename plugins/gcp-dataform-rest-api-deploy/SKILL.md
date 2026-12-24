---
name: gcp-dataform-rest-api-deploy
description: |
  Check that a Dataform change has not broken any release config, before and after,
  and deploy .sqlx files through the Dataform REST API without the CLI. Use when:
  adding, renaming or editing .sqlx files in a repository that several production
  release configs compile; deploying Dataform SQL from CI/CD, scripts or Cloud
  Workflows; triggering compilations and invocations; renaming a .sqlx file whose
  target name stays the same; hitting "Only a commitish value of main is allowed";
  needing exact target names (for example a `_loader` suffix) for includedTargets;
  resolving a drift-check issue between GitHub and Dataform. Works beside Google's
  Dataform MCP server: let it write and push, and run the check around it.
author: Claude Code
version: 1.5.1
date: 2026-12-24
---

# Check every release config before and after a Dataform change

## Why

Every release config compiles the files in the repository with its own settings.
One new or renamed `.sqlx` file can stop a release config that you were not
working on. You usually find out at its next scheduled run.

Google's [Dataform remote MCP server](https://docs.cloud.google.com/dataform/docs/use-dataform-mcp)
can already write, commit, push, compile and invoke. Use it, or the REST calls in
[references/rest-lifecycle.md](references/rest-lifecycle.md). This skill adds the
check around the change.

## The check

`scripts/dataform_gate.py` sits next to this file. It needs Python 3 and either
`gcloud` (logged in) or `DATAFORM_TOKEN`.

```bash
GATE="<folder of this SKILL.md>/scripts/dataform_gate.py"
REPO="projects/PROJECT/locations/REGION/repositories/REPO"   # resource path, not a URL
WS="$REPO/workspaces/my-change"
```

**1. Before you touch anything**, record how each release config compiles now:

```bash
python3 "$GATE" snapshot --repo "$REPO" --out before.json
```

Exit 1 means some configs are already broken. Note it and carry on. Exit 2 means
the check could not run: stop.

**2. Make the change in a workspace** that has just pulled `main` (MCP server, or
`call` as in the REST reference). Do not push yet.

**3. Before you push**, compile the workspace once with each release config's
settings, and compare:

```bash
python3 "$GATE" snapshot --repo "$REPO" --workspace "$WS" --out pre.json
python3 "$GATE" compare before.json pre.json
```

Do not push unless `compare` exits 0.

**4. Commit and push**, checking both responses:

```bash
python3 "$GATE" call POST "${WS}:commit" --data '{
  "author": {"name": "NAME", "emailAddress": "EMAIL"},
  "commitMessage": "feat: add model",
  "paths": ["definitions/my_model.sqlx"]}' &&
python3 "$GATE" call POST "${WS}:push" --data '{"remoteBranch": "main"}'
```

**5. After you push**, compile every release config again and compare:

```bash
python3 "$GATE" snapshot --repo "$REPO" --out after.json
python3 "$GATE" compare before.json after.json
```

| Exit | Meaning | Do |
|---|---|---|
| 0 | no release config was broken by the change | carry on |
| 1 | the change broke at least one | before push: fix. After push: roll back, see [references/recipes.md](references/recipes.md) |
| 2 | could not check | treat as not checked. Never as a pass |

**Limit of step 3.** A workspace compile reads the workspace files. A release
config pinned to a tag, a commit or another branch is not the same code, so only
step 5 tells you about it.

## Never read a response with a default

A 401 or 403 error body has no `compilationErrors` field, so counting that field
with an empty default gives 0 and a failed call looks like a clean compile. Use `call`, `snapshot` and `wait`:
they stop on any error response, an empty body, or a compile response with no
result name.

## Rules that bite

1. `:writeFile`, `:commit`, `:push`, `:pull` are part of the URL path. In a shell, write `${WS}:commit` with braces: without them zsh, the default Mac shell, drops letters.
2. `writeFile` needs `contents` in base64.
3. `commit` takes `paths`, not `fileOperations`. `commit` and `pull` need an `author`.
4. Success for `writeFile`, `commit`, `push` is `{}`. A zero-byte body is not.
5. `workspace` and `releaseConfig` in a compile request are resource paths, not `https://` URLs.
6. Some repositories only compile `main`. A workspace compile still works there.
7. `includedTargets` needs the exact target `name`, which may differ from the filename. So does `dependencies`.
8. Two files with the same target name break every compile. Add the new one and remove the old one in one commit.
9. Dataform has its own git. Merging on GitHub does not update it.
10. A `:pull` returns the latest `main`, which may hold work newer than the drift report you are fixing.

Full detail and symptoms: [references/gotchas.md](references/gotchas.md).
New release config, atomic rename, rollback and drift-check recipes: [references/recipes.md](references/recipes.md).
