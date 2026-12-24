# The REST calls

Write, commit, push, compile, invoke, wait. Every call goes through
`dataform_gate.py call`, which exits non-zero on any error response or empty body.

```bash
set -euo pipefail
GATE="<skill folder>/scripts/dataform_gate.py"
REPO="projects/PROJECT/locations/REGION/repositories/REPO"   # REGION is the Dataform region
WS="$REPO/workspaces/WORKSPACE"

# 0. Once per change: create the workspace and pull main
python3 "$GATE" call POST "$REPO/workspaces?workspaceId=WORKSPACE" --data '{}' --expect name
python3 "$GATE" call POST "${WS}:pull" \
  --data '{"remoteBranch": "main", "author": {"name": "NAME", "emailAddress": "EMAIL"}}'

# 1. Write a file (contents must be base64)
ENCODED=$(base64 < path/to/my_model.sqlx | tr -d '\n')
python3 "$GATE" call POST "${WS}:writeFile" \
  --data "{\"path\": \"definitions/my_model.sqlx\", \"contents\": \"$ENCODED\"}"

# 2. Commit. 3. Push. Run the check in SKILL.md first.
python3 "$GATE" call POST "${WS}:commit" --data '{
  "author": {"name": "NAME", "emailAddress": "EMAIL"},
  "commitMessage": "feat: add model",
  "paths": ["definitions/my_model.sqlx"]}'
python3 "$GATE" call POST "${WS}:push" --data '{"remoteBranch": "main"}'

# 4. Compile from a release config (exit 1 on compile errors)
COMPILED=$(python3 "$GATE" call POST "$REPO/compilationResults" --expect compilation \
  --data "{\"releaseConfig\": \"$REPO/releaseConfigs/CONFIG\"}")
CR=$(printf '%s' "$COMPILED" | python3 -c "import json,sys; print(json.load(sys.stdin)['name'])")

# 5. Invoke chosen targets
STARTED=$(python3 "$GATE" call POST "$REPO/workflowInvocations" --expect name --data "{
  \"compilationResult\": \"$CR\",
  \"invocationConfig\": {
    \"includedTargets\": [{\"database\": \"PROJECT\", \"schema\": \"SCHEMA\", \"name\": \"my_model\"}],
    \"transitiveDependenciesIncluded\": false
  }}")
RUN=$(printf '%s' "$STARTED" | python3 -c "import json,sys; print(json.load(sys.stdin)['name'])")

# 6. Wait. Exit 0 succeeded, 1 failed or cancelled, 2 could not tell
python3 "$GATE" wait "$RUN" || {
  python3 "$GATE" call GET "${RUN}:query"   # per-action state and failureReason
  exit 1
}
```

After the run, query the target table in BigQuery to check the data.

## Exact target names

```bash
python3 "$GATE" call GET "${CR}:query" | python3 -c "
import json, sys
for a in json.load(sys.stdin)['compilationResultActions']:
    t = a['target']
    if t.get('schema') != 'dataform_assertions':
        print(f\"{t['database']}.{t['schema']}.{t['name']}\")
"
```

The list is paged: if the response has `nextPageToken`, ask again with `?pageToken=`.

## From Cloud Workflows

The same calls work in YAML with `http.post` and `auth: {type: OAuth2}`. Make the
workflow fail on a non-2xx status and on a compile response with no `name` or with
`compilationErrors`.

## References

- [compilationResults.create](https://cloud.google.com/dataform/reference/rest/v1beta1/projects.locations.repositories.compilationResults/create)
- [Workspaces API](https://cloud.google.com/dataform/reference/rest/v1beta1/projects.locations.repositories.workspaces)
