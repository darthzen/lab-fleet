---
name: writing-a-spec
description: Write a locked specification: decisions fixed in a numbered file and cited by id, a doc-kit check as the definition of done, undecided items in one section with a proposed answer each, and an independent review worked through group by group.
---

Use this for any document that must be locked before implementation starts:
a spec, a contract, an RFC that strangers will read.

## Fixed decisions, numbered and cited

All fixed decisions live in one file, `DECISIONS.md`, one per line, each
with a stable id:

```
- **D1 Scope.** A standalone ticket store...
- **D2 Deliverable.** A locked spec only...
```

- ids are permanent: D1 stays D1 even if D2 is revised
- the spec body cites them by id: "the store does not dispatch (D1)"
- the gate fails if a decision id is never cited, so citations are
  enforced, not hoped for

## doc-kit check as the definition of done

Done means the gate passes, not "it reads well". The gate lives in
`doc-kit/` (build.sh, check.sh, test.sh) and is driven by a
`doc-kit.config` in the document's repo:

```
doc_root=spec
build_out=PLAN.md
sections=
## 1. Purpose and Non-Goals
## 2. Data Model
decisions=D1 D2 D3
review_ids=A1 B2
```

- `doc_root`: the directory with one file per section
- `build_out`: the assembled document
- `sections=`: the required headings, in order, one per line until the
  next key
- `decisions`: the ids that must each be cited at least once
- `review_ids`: tags from the review pass that must be gone (see below)

The gate checks, in order: every required heading exactly once and in
order; every section has a body; every decision id is cited; no review tag
remains; no TBD or TODO remains; code fences balanced; every `N.M`
cross-reference resolves to an existing heading; the document matches what
build.sh produces.

Run it from the repo:

```
tools/build-spec.sh        # assemble PLAN.md from spec/
tools/check-spec.sh        # the gate; exits 0 only when complete
tools/test-check-spec.sh   # the gate's own test suite
```

## Starting a new document

doc-kit lives in `~/src/doc-kit` (build.sh, check.sh, test.sh). To put the
gate on a new document:

```
mkdir -p <new-repo>/tools/doc-kit
cp ~/src/doc-kit/build.sh ~/src/doc-kit/check.sh ~/src/doc-kit/test.sh \
   <new-repo>/tools/doc-kit/
```

Then add the three wrappers in `tools/` of the new repo, each a one-line
forwarder to the bundled copy (clockwork's `tools/build-spec.sh` is the
model):

```
#!/usr/bin/env bash
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec "$ROOT/tools/doc-kit/build.sh" "$ROOT" "${1:-$ROOT/PLAN.md}"
```

with `check.sh`/`test.sh` in place of `build.sh` in the other two. Finally
write a `doc-kit.config` at the root of the document's repo:

```
doc_root=spec
build_out=PLAN.md
sections=
## 1. Purpose and Non-Goals
decisions=D1 D2
review_ids=A1 A2
```

One line per key; `sections=` takes one heading per line until the next
key. Add a section file per heading under `spec/`, in filename order.

The test file builds a broken copy for each failure class, asserts the
gate fails on each, then passes on the real document.

## Undecided items: one section, a proposed answer each

Everything still open goes in a single final section, named after what it
is — "Open Decisions" for a public project, "Needs Sign-Off" when one
person must answer. Each item gets:

- the question, stated so an outsider can answer it
- a proposed answer, stated first, then one or two sentences of cost

The proposed answer gives the reader something concrete to agree with or
strike, and it keeps the section short.

## Independent review, group by group

Before lock, a second reader works the document group by group, one group
of sections at a time (data, behavior, interface, operations), with its
decision ids. Each finding gets a stable tag (A1, B2, ...); the author
answers it in the section file and removes it. `review_ids` in the config
makes the gate fail while any tag remains, so a finished review is
machine-checked; the tags are gone from the product at the end.

## Stop after two

If the same step fails twice — the same command, the same check, the same
edit — do not try a third variation. Report what you ran, what it printed,
and what you think is wrong.
There is no "one more thing"; the report is the next action.
