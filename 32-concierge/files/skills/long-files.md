---
name: long-files
description: Write a long file from the sandbox without losing it at the output limit: one file per section, a build script, small tool calls, a commit per section, and a clean resume.
---

Use this whenever one file must grow past a few hundred lines: a spec, a
guide, a changelog, any document built up over many turns.

## Why one big call loses the file

A single tool call that writes the whole file in one heredoc can hit the
output limit mid-call. The file is left half-written, and if the call was a
JSON tool call, the truncated arguments poison the conversation state.
Sections are the fix: each section is small enough to survive, and a build
script reassembles them, so a loss costs one section, not the document.

## Layout

- one file per top-level section, `spec/00-header.md`, `spec/01-...md`, ...
- a build script concatenates them in filename order into the real document
- a `doc-kit.config` in the repo drives build, check and test (see
  writing-a-spec.md for the format)

## The 60-line rule

At most about 60 lines of file content per tool call, roughly one section
or a chunk of one. Bigger calls are where the output limit bites.

## Check without printing

Never `cat` a section back to verify it. Use:

- `wc -l spec/*.md` — sizes changed as expected
- `grep -n '<pattern>' spec/` — the line you expect is there
- `sed -n 'START,ENDp' file` — the specific lines, not the whole file

Printing a whole file back risks the same truncation that made you split
the file in the first place.

## Commit per section

`git add spec/NN-*.md && git commit` after each section. The commit message
is the section name. A loss then costs the uncommitted section, and
`git log --oneline` shows exactly where the work stopped.

## Resume after a handoff

1. `git log --oneline` — the last commit names the last finished section
2. `ls spec/` — the next number is the next section
3. `sed -n` the tail of the last file to re-find the voice and style
4. continue from there

## The mistake to avoid

Never append new sections to a headings-only outline in the same file. The
outline already holds the headings, so the finished document gets every
heading twice, or the outline's headings end up orphaned above the real
sections. Build the section files from the start.

## Stop after two

If the same step fails twice — the same command, the same check, the same
edit — do not try a third variation. Report what you ran, what it printed,
and what you think is wrong.
There is no "one more thing"; the report is the next action.
