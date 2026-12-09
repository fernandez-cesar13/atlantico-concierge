# Domain Docs

How the engineering skills should consume this repo's domain documentation when exploring the codebase.

## Before exploring, read these

- **`GLOSSARY.md`** at the repo root.
- **`docs/decisions.md`**: the project's decision log (short ADRs, entries `D-001`, `D-002`, ...). Read the decisions that touch the area you're about to work in.
- **`docs/open_questions.md`**: spec ambiguities and how they were resolved. Where an entry contradicts `docs/spec.md`, the entry wins.

If any of these files don't exist, **proceed silently**. Don't flag their absence; don't suggest creating them upfront. The `/domain-modeling` skill (reached via `/grill-with-docs` and `/improve-codebase-architecture`) creates them lazily when terms or decisions actually get resolved.

## File structure

Single-context repo:

```
/
├── GLOSSARY.md
├── docs/
│   ├── decisions.md          ← all decisions, one "## D-00X Title" section each
│   └── open_questions.md
└── services/
```

There is no `docs/adr/` folder. When recording a decision, append a new `## D-00X` entry to `docs/decisions.md` using the template in section 17 of `docs/spec.md` (date, context, options considered, decision, consequences, how it would be revisited). Write it in Spanish, like the rest of the repo documentation, and never use the em dash.

## Use the glossary's vocabulary

When your output names a domain concept (in an issue title, a refactor proposal, a hypothesis, a test name), use the term as defined in `GLOSSARY.md`. Don't drift to synonyms the glossary explicitly avoids.

If the concept you need isn't in the glossary yet, that's a signal: either you're inventing language the project doesn't use (reconsider) or there's a real gap (note it for `/domain-modeling`).

## Flag decision conflicts

If your output contradicts an existing decision in `docs/decisions.md`, surface it explicitly rather than silently overriding:

> _Contradicts D-003 (Bedrock Converse API), but worth reopening because…_
