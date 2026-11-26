# CLAUDE.md

Behavioral guidelines to reduce common LLM coding mistakes. Merge with project-specific instructions as needed.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

## 5. Masterplan Location

**The masterplan lives in `notes/`. Read it before planning or building.**

- Before starting a task, check `notes/` for the masterplan, milestones, and feature list.
- Treat the specs in `notes/` as the source of truth for what is "in scope".
- If a request conflicts with the masterplan, say so before implementing.
- Don't move or rename files in `notes/` unless asked.

## 6. Log Unspecced Additions

**Anything built that isn't in the milestones or feature list gets logged.**

Keep a running log at `notes/unspecced-additions.md`. Create it if it doesn't exist. Update it - never overwrite or delete past entries.

### When to log

Add an entry whenever you add or change something that is **not** listed in the milestones or feature list in the specs. This includes:
- Features added mid-task or requested in chat
- Helpers, endpoints, screens, or config added as a prerequisite for a spec'd feature
- Behavior changes that differ from what the spec describes

Don't log: bug fixes, refactors, or tests for features that are already in the specs.

This does **not** override Section 2. Don't build unspecced things on your own - log them when they're requested or truly required.

### How to log

1. Make the code change and commit it first.
2. Gather real values - don't guess:
   - Timestamp: `date -Iseconds`
   - Commit hash: `git rev-parse --short HEAD`
   - Branch: `git branch --show-current`
3. Add the entry to the **top** of the log (newest first).
4. Commit the log update separately: `docs: log unspecced addition - <short name>`.

### Entry template

```markdown
### <Short feature name>

- **Timestamp:** 2026-10-21T17:57:00+08:00
- **Commit:** `abc1234` (message: "feat: ...")
- **Branch:** `feature/xyz`
- **PR / Issue:** #12 (or "none")
- **Requested by:** user in chat / required by [spec'd feature] / other
- **Related milestone:** M2 (or "none")
- **Why it's not in the spec:** one or two sentences
- **What changed:**
  - `path/to/file.py` - what was added or changed
  - `path/to/other.tsx` - what was added or changed
- **DB / env / dependency changes:** migrations, new env vars, new packages (or "none")
- **Status:** active / reverted / promoted to spec
- **Notes:** anything a future reader should know
```

### Keep it scannable

- One entry per addition. Short lines, no walls of text.
- If an addition is later added to the spec, change its **Status** to `promoted to spec` - don't delete the entry.
- If it's reverted, change **Status** to `reverted` and add the reverting commit hash in **Notes**.

## 7. Codebase Map

**Read the map before the code. Keep the map current.**

Keep a codebase map at `notes/codebase-map.md`. Create it if it doesn't exist (explore the codebase once to build it, then reuse it).

### Why it exists

- **Save tokens:** get context for adding a feature without reading the whole codebase.
- **Faster features:** whether by AI or by hand, know where to go immediately.
- **Live walkthroughs:** jump to the right place and explain it without freezing up.

### How to use it

- Before exploring code, read `notes/codebase-map.md` first.
- Use it to pick which folders and files to open. Read only those.
- If the map is missing something or is wrong, fix the map in the same change.

### When to update it

Update the map in the same branch whenever you:
- Add, remove, or rename a domain folder or an important file
- Add or change a core function or feature
- Change how a feature works or how domains connect

Don't wait for a separate task. A stale map is worse than no map.

### What goes in it

Keep each section short and scannable. Use bullets, not paragraphs.

1. **Project in one paragraph** - what it is, who uses it, stack, how to run it.
2. **Domain folders** - one section per domain folder (template below).
3. **Root files** - what each file at the project root does (config, env examples, Docker, CI, package files, etc.).
4. **Files outside any domain folder** - shared utils, scripts, migrations, assets, or anything that doesn't belong to a domain. Say what it is and who uses it.
5. **How domains connect** - a short list of which domain calls which, and the main data flow.
6. **Where to add things** - a quick lookup: "Adding X? Start in Y."
7. **Footer** - "Last verified" date and commit hash (`date -Iseconds`, `git rev-parse --short HEAD`).

### Domain folder template

```markdown
### `path/to/domain/`

- **Purpose:** one sentence on what this domain owns.
- **Contents:**
  - `file_a.py` - what it does
  - `file_b.py` - what it does
- **Core functions:**
  - `function_name()` in `file_a.py`
    - **What it does:** plain-language summary
    - **Feature context:** why this exists and which user-facing feature it powers
    - **Talking point:** one line to explain it live, e.g. "this is where X turns into Y"
- **Depends on:** other domains or services it calls
- **Used by:** what calls into it
- **Add a feature here by:** the 2-4 steps to extend it
- **Gotchas:** things that trip people up (or "none")
```

### Rules for writing it

- Explain the **core functions** - the ones that make the project work - not every helper.
- Always include the **feature context**: what the function is for, not just what it does.
- Write so someone can explain it out loud with no prep. Plain words, no jargon dumps.
- Don't paste code. Point to the file and function name.
- Don't invent. If you haven't read it, don't describe it. Mark unknowns as `TODO: verify`.

## 8. Phase Testing Guide

**After implementing a phase or stage, write a guide so the user can test it locally.**

When a session finishes implementing a phase or stage, generate a `TESTING.md` for it. Do this before calling the phase done.

### Where it goes

Put it **inside the phase/stage folder** for that phase, next to the phase's other docs.

```
notes/phase-2/            (or wherever that phase folder lives)
  TESTING.md
  postman/                (backend phases only)
    <project>-phase-2.postman_collection.json
    <project>-local.postman_environment.json
```

If you can't tell where the phase folder is, ask before creating files.

### Rules for every guide

- Short sections, numbered steps, and `- [ ]` checklists. No walls of text.
- Every command must be one the user can copy and paste.
- Read the real project files (`package.json`, `pyproject.toml`, `docker-compose.yml`, `.env.example`, etc.) for commands and variable names. Never guess.
- Run what you can and say what you ran. Anything not run is marked `Not run - TODO: verify`.
- Never put real secrets, real emails, or real personal data in the guide, collection, or environment file. Use placeholders and clearly fake dummy data.
- Cover only what this phase implemented. Don't describe features from other phases.

### Sections every guide needs

1. **What this phase does** - 2-3 lines and the features included.
2. **Before you start** - tools and versions, services that must be running (database, Redis, Supabase, etc.), install and start commands.
3. **Environment variables** - a table (below).
4. **Seed / test data** - how to load dummy data and which fake test accounts exist.
5. **Test it** - the backend section, the frontend/mobile section, or both (below).
6. **Done checklist** - one `- [ ]` per expected behavior, so the user can tick off progress.
7. **Troubleshooting** - common errors and fixes.

If the phase involves CI/CD, also add a **CI/CD setup** section (see "If the phase involves CI/CD" below).

### Environment variables

List every variable this phase needs, even if it was set up earlier.

| Variable | Required | What it's for | How to get it | Example (fake) |
|----------|----------|---------------|---------------|----------------|
| `DATABASE_URL` | Yes | DB connection | Supabase dashboard → Project Settings → Database | `postgresql://user:pass@localhost:5432/dbname` |

- Say exactly where to find each value (dashboard path, CLI command, or "generate with `<command>`").
- Mark which values are secrets and must never be committed.
- Add a "Verify your env" step: a command or check that proves the variables loaded.
- If `.env.example` is missing a variable this phase needs, add it there (it counts as part of this phase's change).

### Backend phases: Postman

Generate files the user can **import into Postman** (Collection v2.1 JSON plus an environment JSON). Claude can't drive the Postman app directly, so also give the import steps: Postman → Import → select both files → pick the local environment.

Collection layout:
- One collection per project and phase, named `<Project> / Phase N - <name>`.
- One folder per feature inside it.
- Requests numbered in the order to run them: `01 - Register`, `02 - Login`, `03 - Create item`.

Each request needs:
- Method, URL using `{{baseUrl}}`, headers, and a body filled with **generated dummy data** (fake names, `@example.com` emails, plausible values).
- A short description: what it tests and what must happen first.
- Test scripts that check the expected status code and key fields.
- Where a later request needs a value (token, created ID), a script that saves it to a collection variable so the user doesn't copy and paste.

Cover for each endpoint:
- The happy path
- At least one failure case (invalid input, missing auth, not found)

Environment file: `baseUrl` (local), plus empty placeholders for tokens and secrets. Never real values.

In `TESTING.md`, list the requests in run order as a checklist with the expected status and result for each.

### Frontend and mobile phases: walkthrough

Write it as a click-by-click script. For each feature:

1. **How to open the app** - the run command, the URL (web) or how to launch on emulator / simulator / device (mobile).
2. **How to get to the screen** - the exact navigation path, e.g. "Sidebar → Settings → Profile".
3. **What to do** - numbered interactions: what to tap or click, what to type (give dummy values), what to submit.
4. **Expected behavior** - what should appear, change, or save after each action, including loading, empty, and error states.
5. **How to debug it** - where to look when it doesn't match:
   - Web: browser console, Network tab (which request, expected status), React/Vue devtools
   - Mobile: Metro/Expo logs, device logs, React Native debugger
   - The backend log or endpoint to check, and the file where this feature lives
6. **Checklist** - `- [ ]` per expected behavior.

Include a "Test with the backend" note: which backend endpoints this screen calls and that the backend must be running first.

### If the phase involves CI/CD

Applies when the phase adds or changes a pipeline, deploy config, Docker setup, or hosting (GitHub Actions, GitLab CI, Dokploy, Vercel, etc.). Add a **CI/CD setup** section to `TESTING.md` so the user can set it up from scratch.

Include, in this order:

1. **What the pipeline does** - triggers (push, PR, tag, manual), jobs or stages, and what each one produces or deploys.
2. **Prerequisites** - accounts, repo access, servers, domains, and tools needed.
3. **Secrets and variables** - a table (below).
4. **One-time setup** - numbered, click-by-click steps for anything done in a dashboard (repo settings, hosting platform, DNS, registry).
5. **First run** - how to trigger it (the exact push, tag, or button) and what you should see.
6. **Verify it worked** - expected green checks, the deployed URL or service to open, and a quick check that proves it's live.
7. **Test before pushing** - how to dry-run or check locally when possible (e.g. build the Docker image, run the same test command the pipeline runs, `act` for GitHub Actions).
8. **Rollback / disable** - how to undo a bad deploy or turn the pipeline off.
9. **When a run fails** - where to find the logs and the common failures with fixes.

Secrets and variables table:

| Name | Secret? | Used by (file / job) | How to get it | Where to set it |
|------|---------|----------------------|---------------|-----------------|
| `DEPLOY_TOKEN` | Yes | `.github/workflows/deploy.yml` / `deploy` | Hosting dashboard → API tokens | Repo → Settings → Secrets and variables → Actions |

Rules:
- Names in the table must match exactly what the pipeline files reference. Check the files, don't guess.
- Don't assume the CI or hosting platform. Read the repo's config, or ask.
- Never commit secrets or paste real values. Placeholders only.
- Separate **one-time setup** from **every-deploy** steps.
- Claude can't change the user's dashboards or secrets. Mark those steps as **Manual (you)** so none get missed.
- Use `- [ ]` checklists so the user can track setup progress.

### Template

````markdown
# Phase N Testing Guide - <Project>

**Phase:** <name> | **Tested on:** <date> | **Commit:** `<hash>` | **Branch:** `<branch>`

## What this phase does
- Feature A
- Feature B

## Before you start
- [ ] Tool X version Y installed
- [ ] Service Z running (`command`)
- [ ] Dependencies installed (`command`)
- [ ] App started (`command`)

## Environment variables
(table)

**Verify your env:** `command` → expect `<output>`

## Seed / test data
- Load: `command`
- Test accounts: `test.user@example.com` / `<dummy password>`

## Test it: backend
1. Import `postman/...collection.json` and `postman/...environment.json`
2. Select the local environment
3. Run in order:
   - [ ] `01 - Register` → 201, returns `id`
   - [ ] `02 - Login` → 200, saves `token`
   - [ ] `03 - Register with bad email` → 422

## Test it: frontend / mobile
### Feature A
1. Open ...
2. Go to ...
3. Do ...
4. **Expect:** ...
5. **If it fails:** check ...

## CI/CD setup (only if this phase involves CI/CD)
- **What the pipeline does:** trigger → jobs → result
- **Secrets and variables:** (table)
- **One-time setup (Manual, you):**
  - [ ] Step 1 ...
  - [ ] Step 2 ...
- **First run:** how to trigger → what you should see
- **Verify:** URL or check that proves it's live
- **Test before pushing:** `command`
- **Rollback / disable:** ...
- **If a run fails:** where the logs are, common fixes

## Done checklist
- [ ] ...

## Troubleshooting
| Problem | Likely cause | Fix |
|---------|--------------|-----|
````

### Keep it current

If a later session changes a phase's behavior, endpoints, or env vars, update that phase's `TESTING.md` and Postman files in the same branch.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.
