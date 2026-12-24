# Gotchas, with symptoms

### 1. Colon actions are part of the path
`:writeFile`, `:commit`, `:push`, `:pull`, `:query` follow the resource name.
URL-encoding the colon, or dropping it, gives 404.

### 2. `writeFile` contents are base64
Raw text is rejected.

### 3. `commit` takes `paths`
`"Unknown name fileOperations"` means the wrong field. `author` is required, and
it is required on `pull` too.

### 4. `{}` is success
`writeFile`, `commit` and `push` return `{}`. A zero-byte body or an `error` object
is a failure.

### 5. Dataform has its own region
It is often not the Cloud Run region. Check the repository settings.

### 6. No `gcloud dataform`
In the stock Cloud SDK, `gcloud dataform ...` fails with `Invalid choice: 'dataform'`,
also under `alpha` and `beta`. Use the REST API or the MCP server.

### 7. Shell brace trap
In zsh, the default Mac shell, a colon straight after an unbraced variable can start
a modifier, and letters vanish from `:commit`, `:writeFile`, `:readFile`,
`:removeFile`, `:query` and `:queryDirectoryContents`. With `CR` unbraced, the query
goes to `.../compilationResults/<id>uery` (404). `:pull` and `:push` happen to
survive. Always write braces: `${CR}:query`, `${WS}:commit`.

### 8. The method is `:pull`, not `:pullGitCommits`
`:pullGitCommits` returns 404. Body: `{remoteBranch, author}`.

### 9. Dataform's git is not GitHub
`gitCommitish: main` in a release config means Dataform's own `main`. Merging on
GitHub changes nothing until the files are written, committed and pushed through a
workspace. Check `resolvedGitCommitSha` on a fresh compile.

### 10. "Only a commitish value of 'main' is allowed"
Some repositories reject compiling any other branch, both through a release config
and through `gitCommitish` directly (HTTP 400). Compile the workspace instead: it
reads the workspace files and involves no git ref. You can still push to other
branches, which is useful as a snapshot to roll back to:

```bash
python3 "$GATE" call POST "${WS}:push" --data '{"remoteBranch": "dev/my-change"}'
```

### 11. Resource paths, not URLs
Passing `https://...` in the `workspace` or `releaseConfig` field gives
`400 INVALID_ARGUMENT ... does not match projects/...`.

### 12. `queryDirectoryContents` is GET
POST returns 404.

```bash
python3 "$GATE" call GET "${WS}:queryDirectoryContents?path=definitions"
```

### 13. Target names
`includedTargets` needs the exact `name`. `type: operations` files often declare a
name with a suffix such as `_loader`; tables and views usually do not. A wrong name
gives `Requested target does not exist in compilation result`. List the real names
with `:query` on the compilation result.

### 14. Two files, one target name
If `v1_daily_scores.sqlx` and `v2_daily_scores.sqlx` both declare
`name: "daily_scores"` and both sit on `main`, every release config fails with a
duplicate-target error. See the atomic rename in [recipes.md](recipes.md).

### 15. `dependencies` uses `name:`, not the filename

```sqlx
// definitions/v2_daily_scores.sqlx
config { name: "daily_scores", type: "table" }
```

`dependencies: ["v2_daily_scores"]` fails with
`Missing dependency detected: ... which does not exist`. Use `["daily_scores"]`.

```bash
grep -rln 'name: *"daily_scores"' definitions/
```

Some projects keep filename and target name aligned and some do not. Check before
you write the list.

### 16. A release config may override settings
Its `codeCompilationConfig` (table prefix, schema suffix, variables) can surface a
clash that a plain compile misses. This is why the check compiles with each
config's own settings.
