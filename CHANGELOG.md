# Changelog

## 1.5.1 (2026-12-24)
- Fixed: in zsh, the default Mac shell, the documented commit, writeFile, readFile,
  removeFile, query and rollback commands built wrong URLs, because an unbraced
  variable before a colon lost letters. Every such variable now has braces.
- A test runs each documented URL through zsh and bash.

## 1.5.0 (2026-12-23)
- Fixed: the gates counted `compilationErrors` only, so an API error printed PASSED.
- New `scripts/dataform_gate.py`: snapshot every release config, compare before and
  after, checked calls for write, pull, commit and push, and a wait that ends.
- The workspace check now compiles with each release config's own settings.
- Fixed: `:pull` examples sent no `author`, which the API requires.
- Fixed: the poll loop read an error as RUNNING and never ended.
- A failed `snapshot` leaves no earlier result behind for `compare` to read.
- `compare` counts the file as part of an error, so a known message in a new file is new.
- Rename and rollback recipes stop at the first failed step.
- The release-config step moved to `references/recipes.md`, using the new checked calls.
- Retitled around the check. SKILL.md is shorter; detail moved to `references/`.
- Fixed the clone install, which left SKILL.md nested.

## 1.4.0 (2026-05-11)
- Drift-check sync: `:pull` returns the latest `main`, not the report's snapshot.

## 1.3.0 (2026-05-10)
- `dependencies` takes the target `name`, not the filename.

## 1.2.0 (2026-04-27)
- Atomic rename when two files would share a target name.

## 1.1.0 (2026-04-09)
- Compile gates before and after a push; workspace compile for main-only repositories.

## 1.0.0 (2026-03-23)
- First release: the write to poll lifecycle and six gotchas.
