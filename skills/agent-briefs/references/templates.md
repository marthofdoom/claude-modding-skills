# Brief templates

Fill in the angle brackets and drop lines that don't apply.

## Coding

```
<One sentence: what to build and what it is for.>

Worktree <path>, branch `<branch>`, from <base> <SHA>. Work only there. Files you own: <list>.

Read in narrow windows: <file: section>, <log: HANDOFF>.

Settled: <decisions, with the owner's words>. Ruled out: <causes>.

Parts, one commit each:
1. <part, with the behaviour wanted and the edge cases>

Not yours: <neighbours>. If you need one of them, stop and report.

Gate on the final SHA: <build and tests>. Each new rule also has to catch a planted fault, noted in your log. <Merge gate: local build or CI.>

Working rules: <common rules>.

Report in at most <N> words: final SHA and gates, what changed and why, deviations from this brief, what you could not verify, your 1 to 5 least certain spots as file:line.
```

## Review

```
Review of <what> for <purpose>. Worktree <path>, SHA <SHA>, diff `<base>..<SHA>`. Read-only: no edits, commits or merges.

What was asked: <the brief in short>. Worst outcome to look for first: <crash, lost save, wasted test session>.

Answer:
1. <specific question on a spot the author named>
2. Does anything go beyond what was asked?

Full findings go to <log path>. Report in at most <N> words: MERGE or FIX FIRST, findings by severity with file:line, the concrete failure and the smallest fix, and what you ran, only read, or could not verify.
```

## Diagnosis

```
<What was expected, what happened, on which build (hash).>
Evidence: <log paths, time ranges>. Limits on method: <what this log cannot prove>.
Find the cause from the evidence. Say how sure you are, and what single observation would settle it. No code changes.
```

## Common rules

```
- Temporary files: <folder>, never the shared temp folder.
- No find, grep or other search rooted at / or a mount root. Named project folders only, with a timeout.
- Never invent a symbol, path or number: check it in the source, or write NOT FOUND.
- Do what the brief asks and nothing else. No refactors, renames or cleanups on the side.
- Log to <path> after each step: what is verified, decisions and why, what remains. End it with a HANDOFF.
- Commit and push your own branch at sensible checkpoints. No merge, tag, release or force-push, no bare `git stash`.
- Spawn no agents. Long runs as <background method>. This machine is shared: at most <N> parallel processes, <N> GB memory, <CPU limit>.
- Public output may carry <what is allowed>, never <game assets, private names, paths>.
```
