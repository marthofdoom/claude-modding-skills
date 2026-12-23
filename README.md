# Claude skills for game modding

Six skills for Claude Code, taken from daily work on native game plugins on Linux.

| Skill | Use |
|---|---|
| `agent-briefs` | brief subagents, review and merge their work |
| `windows-mod-build-on-linux` | build plugin DLLs with MSVC under Wine and prove which commit they come from |
| `verified-game-addresses` | hooks and offsets that check themselves or stay off |
| `deck-install-and-logs` | install on a Steam Deck over SSH, fetch logs |
| `game-data` | read records, strings, archives and meshes of an installed Starfield (Starfield only) |
| `navmesh` | read navmeshes of Skyrim SE and Starfield: what is walkable and connected, distances, doors, pictures |

Install: copy or link a folder from `skills/` into `~/.claude/skills/`.

`game-data` needs Python 3 with `numpy`, plus `lz4` and `texture2ddecoder` for some archives and textures.
`navmesh` needs only Python 3.

Four of them contain scripts (shell or Python). Read those before you run them.
