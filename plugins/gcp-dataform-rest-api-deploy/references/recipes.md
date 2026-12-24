# Recipes

Set `GATE`, `REPO` and `WS` as in SKILL.md. Save the old file before any rename or
delete, so that you can put it back.

Run each block **as a script**, not line by line. `set -euo pipefail` stops it at
the first failed step, so a failed write can never be followed by a delete and a
push. `[ $? -eq 1 ]` lets a snapshot with already broken configs carry on.

## Back up a file from `main`

```bash
set -euo pipefail
SHA=$(python3 "$GATE" call POST "$REPO/compilationResults" --expect compilation \
  --data "{\"releaseConfig\": \"$REPO/releaseConfigs/CONFIG\"}" \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['resolvedGitCommitSha'])")
python3 "$GATE" call GET "${REPO}:readFile?commitSha=$SHA&path=definitions/old.sqlx" \
  | python3 -c "import json,sys,base64; sys.stdout.buffer.write(base64.b64decode(json.load(sys.stdin)['contents']))" \
  > old.sqlx.bak
```

## Add a release config for new files

For a new model version with its own release config. First take `before.json`, then
write, check and push the new files as in SKILL.md, steps 1 to 4. Then create the
config, which reads Dataform's own `main`:

```bash
set -euo pipefail
python3 "$GATE" call POST "$REPO/releaseConfigs?releaseConfigId=NEW_CONFIG" --expect name \
  --data '{"gitCommitish": "main", "codeCompilationConfig": {}}'
python3 "$GATE" snapshot --repo "$REPO" --out after.json || [ $? -eq 1 ]
python3 "$GATE" compare before.json after.json
```

`compare` covers the old configs and the new one: it was not in `before.json`, so
every compile error it has counts as new. If it fails, remove the new config and
roll back the files, as below.

## Atomic rename (same target name)

Writing the new file, pushing, then removing the old one leaves `main` broken in
between. Do both in one commit:

```bash
set -euo pipefail
python3 "$GATE" snapshot --repo "$REPO" --out before.json || [ $? -eq 1 ]

ENCODED=$(base64 < definitions/new.sqlx | tr -d '\n')
python3 "$GATE" call POST "${WS}:writeFile" \
  --data "{\"path\": \"definitions/new.sqlx\", \"contents\": \"$ENCODED\"}"
python3 "$GATE" call POST "${WS}:removeFile" --data '{"path": "definitions/old.sqlx"}'

python3 "$GATE" snapshot --repo "$REPO" --workspace "$WS" --out pre.json || [ $? -eq 1 ]
python3 "$GATE" compare before.json pre.json      # stops here if the change breaks a config
python3 "$GATE" call POST "${WS}:commit" --data '{
  "author": {"name": "NAME", "emailAddress": "EMAIL"},
  "commitMessage": "atomic: rename old to new",
  "paths": ["definitions/new.sqlx", "definitions/old.sqlx"]}'
python3 "$GATE" call POST "${WS}:push" --data '{"remoteBranch": "main"}'

python3 "$GATE" snapshot --repo "$REPO" --out after.json || [ $? -eq 1 ]
python3 "$GATE" compare before.json after.json
```

## Roll back a push that broke a release config

`main` is broken until this is done. In a fresh workspace, pull `main`, write the
saved file back, remove the new one, commit both paths and push. Then run
`snapshot` and `compare` against `before.json` again.

```bash
set -euo pipefail
RB="$REPO/workspaces/rollback-1"
python3 "$GATE" call POST "$REPO/workspaces?workspaceId=rollback-1" --data '{}' --expect name
python3 "$GATE" call POST "${RB}:pull" \
  --data '{"remoteBranch": "main", "author": {"name": "NAME", "emailAddress": "EMAIL"}}'
ENCODED=$(base64 < old.sqlx.bak | tr -d '\n')
python3 "$GATE" call POST "${RB}:writeFile" \
  --data "{\"path\": \"definitions/old.sqlx\", \"contents\": \"$ENCODED\"}"
python3 "$GATE" call POST "${RB}:removeFile" --data '{"path": "definitions/new.sqlx"}'
python3 "$GATE" call POST "${RB}:commit" --data '{
  "author": {"name": "NAME", "emailAddress": "EMAIL"},
  "commitMessage": "rollback: restore old",
  "paths": ["definitions/old.sqlx", "definitions/new.sqlx"]}'
python3 "$GATE" call POST "${RB}:push" --data '{"remoteBranch": "main"}'
```

## Fixing a drift-check issue between GitHub and Dataform

A scheduled job reports files that differ, at a given Dataform commit. You sync
them, then a second run shows a new "Dataform is ahead" file that was not listed.
Your `:pull` took the latest `main`, which may include edits made in the console
after the report.

Read the surprise file at the commit named in the report:

```bash
python3 "$GATE" call GET "${REPO}:readFile?commitSha=SHA_FROM_REPORT&path=definitions/SURPRISE.sqlx"
```

| Result | Meaning |
|---|---|
| 404 | the file arrived after the report. Your sync did not cause it |
| exists, differs from now | changed after the report, or the drift job is wrong: check its rules |
| exists, same as now | it was already there when the job ran: check why the job did not list it |

Keep it out of the current commit. Close the original issue for the listed files and
open a new one for the extra file, with the commit and the command above.
