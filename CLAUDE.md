# ThorDex: rules for working in this repo

## Plans and thinking stay off GitHub

The ThorDex repo on GitHub is public. Jace doesn't want it to give away his plans or how he thinks about them.

- **Never commit** plans, idea lists, research, notes on other apps, to-do lists or reviews of guesses. That
  includes files like `PLAN.md`, `THOR-IDEAS.md`, `GUIDE-GAPS-PLAN.md` and `FILTERS.md`.
- **Keep them local:** list each such file in `.git/info/exclude`, which git never pushes. Don't list them in
  `.gitignore`: that file is public, and its names alone give hints.
- **Commit messages** say what changed in the app, the guides or the site. No "Plan:" commits, and no reasons
  that reveal what's coming next.
- **Already on GitHub is fine.** Files that were committed before (2026-12-07) can stay in the history. Just stop
  tracking them, so they get buried under newer commits.
- **When unsure** whether a new file counts, ask Jace before committing it.

## Back up the local-only files

Git treats ignored files as disposable: switching to a branch that tracks one overwrites it, and switching back
deletes it. `tools/backup_local.sh` (local, not committed) copies every untracked file from each worktree to
Jace's iCloud Drive, keeping old versions. Git hooks run it before every commit, merge commit and rebase.

- **Run `tools/backup_local.sh` yourself** before `git checkout`, `git switch`, `git pull`, or a merge that may
  fast-forward. No hook runs before those.
- If it fails, stop and tell Jace before going on.

This file holds rules only, never plans, so it can be committed.
