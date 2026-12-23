# Claude skills for game modding

Four skills for Claude Code, taken from daily work on native game plugins on Linux.

| Skill | Use |
|---|---|
| `agent-briefs` | brief subagents, review and merge their work |
| `windows-mod-build-on-linux` | build plugin DLLs with MSVC under Wine and prove which commit they come from |
| `verified-game-addresses` | hooks and offsets that check themselves or stay off |
| `deck-install-and-logs` | install on a Steam Deck over SSH, fetch logs |

Install: copy or link a folder from `skills/` into `~/.claude/skills/`.

Two of them contain shell scripts. Read those before you run them.
