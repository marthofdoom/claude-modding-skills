---
name: agent-briefs
description: Write the brief for a subagent, dispatch it, review its result and merge it, without losing rules, scope or work on the way. Use this whenever you are about to spawn a coding, planning, research or review agent, hand a fix round to someone, resume work after an agent died or hit a limit, or decide whether an agent's branch may be merged, even if the user only says "have an agent do it" or "get that reviewed".
---

# Agent briefs and reviews

An agent knows only what the brief says, and you see only what its report says. Most failures come from those two gaps: a rule nobody wrote down, or a claim nobody checked.

## Before dispatching

- Do small things yourself. A few greps or a ten-line edit cost less than a handoff.
- Verify the facts the brief rests on (SHA, file, symbol). An agent builds on a wrong premise with full confidence.
- One complete brief per agent, one agent per working tree. Respect the project's limit on agents running at once; reviewers count.
- Check what is already running, so two agents never edit the same files.
- Pick model and effort from the project's own rules. Without any: the strongest model for design, risky code and all reviews, a cheaper one for work with an exact spec.

## The brief

Use the matching template in `references/templates.md`. Every brief answers:

1. **Goal and why.** The purpose lets the agent decide cases you did not foresee.
2. **Where.** Worktree, branch, base SHA, and which files it owns.
3. **What to read,** as file and section, in narrow windows. Point at documents, don't retype them.
4. **What is settled.** Decisions and causes already ruled out, with the owner's words where they matter.
5. **Not yours.** Name the tempting neighbours. If the work seems to need one of them: stop and report.
6. **The gate.** Which checks must pass on the final SHA, and that a new check has to catch a planted fault.
7. **Working rules.** Temp folder, search limits, disk log, commit and push rules, no nested agents. Ask yourself two things the agent can't know: what else runs on this machine (give numbers for memory, processor and parallel processes), and what must never reach public output (game assets, private names, paths).
8. **The report.** Word limit, final SHA, what ran and what was only read, deviations, and the 1 to 5 least certain spots as file:line.

Mark your own guesses as guesses. An agent given a theory tends to confirm it, so for a diagnosis hand over the evidence and leave the theory out.

## While it runs

- Don't redo its work and don't poll. Never report a result you have not received.
- Message it only for a correction or an answer it needs now, such as a new decision by the owner. Say what it replaces.

## When it reports

A report is a claim. Before merging:

1. Read the file list of the diff (`git diff --name-status main...branch`, with three dots: two dots also list everything main gained since) for what you did **not** expect: new files, deletions, moves, files outside the brief. Unexplained means stop.
2. Read the diff itself, starting with the spots the agent named.
3. Confirm that the checks ran on the exact final SHA.
4. Get an independent review from a fresh agent. Give it the code, the brief and specific questions, not your conclusion.

Scale the review to the shape of the change:

| Change | Review |
|---|---|
| Hooks, binary interfaces, save formats, threading, large moves | full adversarial review until nothing serious is left |
| Logic inside an existing mechanism | one focused pass |
| Comments, docs, strings | prove mechanically that no code changed |

Severity: SEV-1 crash or data loss, SEV-2 wrong behaviour users meet, SEV-3 wrong in a real but limited case, SEV-4 and SEV-5 minor. A round with nothing above SEV-3 ends the cycle. Write the rest to the backlog word for word with the SHA. Findings about save data, threading or binary interfaces, or ones the next test would hit, are fixed at once whatever their grade.

## Fix rounds and dead agents

Start a fresh agent for a fix round. Resuming a finished one pays for its whole history again. Point the new one at the branch, the SHA, the findings file and the HANDOFF at the end of the previous log.

If an agent died, read its log and `git status` in its worktree first, commit usable work, then hand over what remains. If a broken tool or a wrong premise caused the failure, say which of the old notes no longer count. Look inside a folder before removing it.

## Telling the user

Say what changed for them, what is proven and what is only read from code. "Tests pass" is not "works in the game".
