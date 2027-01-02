# Changelog

All notable changes to FarShell (formerly voice-terminal) are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

> Entries for 2.6.0 and earlier are written in Korean; 2.7.0 and later are in English.

---

## [Unreleased]

### Added

- Each session decides how it receives agent messages from sessions it has no relation with (with `VT_AUTHZ_ENFORCE=msg`): 「공유 및 권한」 → 「메시지 받기」 offers auto (default), accept, hold and refuse. Auto accepts when the receiving agent asks for permissions and so does the sender, and holds otherwise (also while the receiver's mode is not known yet, e.g. right after a server restart). Held messages are kept by the server and shown in the approval window with a preview; 「전달」 delivers them once, 「이 상대는 이 세션 동안 바로 받기」 also lets this pair through until either session ends, 「버리기」 drops them. Senders no longer have to resend after approval, and a toast confirms the decision. Message permissions now also appear in 「공유 및 권한」. New API `GET`/`PUT /api/authz/inbound`.

- Restart agents together: the agent settings window has "Restart all agents on <host>". It lists that Mac's Claude and Codex sessions (with the reason when one cannot be restarted), lets you untick any, and schedules the same safe restart as the single-session button for each — wait until the session is idle with an empty prompt (up to 60 minutes in a batch), exit normally and resume the same conversation, at most 3 restarting at once. Waiting restarts can be cancelled together and failed ones retried. For another Mac, the whole list is one approval in that Mac's FarShell. After a settings change that needs a restart, the window offers it.

- Resume an ended conversation with a chosen account (Claude: the conversation is copied into that account's folder, the original is kept) and/or with permission checks skipped (bypass). New items in the ended-conversation menu: "Resume with an account…", "Resume with bypass", and both; bypass asks for confirmation first. Human browser sessions only.

- Settings → Voice and notifications → Notifications → "Push notification rules": turn the waiting-for-approval, task-done and access-request pushes on or off and choose when each is skipped — while you are viewing that session (default), never, or while any screen is connected (the old behavior). Task-done and access-request pushes now follow the same "viewing that session" rule as waiting-for-approval by default, so a hidden tab no longer blocks them.

### Changed

- `fsh status` is reorganized: anything that needs attention comes first with the command that fixes it, then Server, Remote access, Security and Local. States are words with color (no color in pipes, with `TERM=dumb` or `NO_COLOR`), columns line up in Korean and English, and a tunnel that lost Cloudflare is listed at the top with the reason. Scripts that matched the old lines (such as `Voice Daemon: ✓`) need updating.
- `fsh hooks`, `fsh doctor` and the hook status API now warn when `~/.codex/config.toml` holds FarShell hooks outside the FarShell-managed block (left by an older install or a hand copy). Codex runs both copies, so every Codex event reached FarShell twice while the hook check still said everything was fine. `fsh hooks dedupe` now removes those copies as well (backup first; the managed block, other hooks and settings stay).
- Phone session tiles: tapping a finished, not-yet-seen session now marks it seen and opens it at once, like the desktop list (it used to take two taps — the first one only cleared the mark).
- The agent access request window no longer closes when you click outside it, so a stray click cannot hide pending requests until the next one arrives. The X button, Esc and 「나중에」 (Later) still close it.
- Repository marks: 41 icons (was 17) and 12 colors (was 6). The new colors (orange, lime, teal, indigo, pink) mix two of the theme's terminal colors so they follow every skin; gray uses the secondary text color. Saved marks are unchanged.
- The time on a session row now counts the whole turn: while working it runs from the moment you sent the prompt (it no longer restarts at every tool), and when done it shows how long the turn took, from prompt to finish, and stays put. Waiting rows still show how long they have waited. The hover card on the collapsed rail adds how long ago the turn finished ("took 12 min · done 3 min ago"). The server records the turn end as `turn_end_at` next to the existing `prompt_at`.
- Repositories with running sessions stand out: the session count on the repository head (desktop rail and phone) is now a green "running" badge with a dot. Repositories without sessions look the same as before.
- Worktrees are part of their repository, not places of their own. The session catalog no longer records a workspace row per linked worktree (sessions and conversations there sit on the main checkout), and the rows older versions piled up — one per worktree ever seen, never cleaned — are folded into the main checkout and removed on the next discovery pass. Conversations, sessions and their history are kept.
- Repository management sheet: one card per repository with its worktrees as indented rows inside it (no more 「세션 없음」 cards per worktree). Worktrees made outside FarShell fold into an 「외부 워크트리 N개」 (external worktrees) toggle, and registrations whose folder is gone are no longer listed — a 「폴더 없는 워크트리 N개 정리」 button runs `git worktree prune` (`POST /api/worktrees/prune`).
- The same push notification rules now also cover delegation pushes (child session created, all reports in, child stopped without reporting), queue-blocked pushes and the ntfy/Telegram task-done notices (the agent stop hook's ntfy forward and the output-idle notice). These three keep their old behavior by default (always sent); the `fsh run` done ntfy follows the ntfy/Telegram rule too (no server or an older server still sends). The tmux client-attach notice and test sends stay outside the rules.

### Fixed

- Opening a brand-new session catalog from several places at once could occasionally fail with 503 `store_unavailable` ("database is locked"). The first switch to WAL mode now happens under the same lock as creating the catalog.
- A public tunnel that could not be re-created after a network outage is now retried until it connects. If the first restart failed, or `cloudflared` had exited, the tunnel watchdog saw nothing to do and the tunnel stayed down until someone ran `fsh tunnel restart`. The watchdog now also starts when the very first tunnel start fails (e.g. no network right after boot), retries soon after the network returns, never re-opens a tunnel for a server started with a narrower `--network`, and publishes a new address again if the URL hook could not. `fsh tunnel restart` returns a failure exit code when it fails.
- `fsh tunnel restart` and `fsh stop` no longer count another project's `cloudflared tunnel run <name>` as FarShell's own tunnel.
- Codex's own worktrees (`~/.codex/worktrees/...`) now appear beneath their repository in the session list, like Claude Code worktrees. Only the Git location is read, and only when the worktree is registered with a repository you already allow; file browsing there and Codex credentials stay blocked.
- A web terminal opened while the server was starting another command could inherit that command's internal pipe and keep the server waiting until the terminal closed (macOS). Terminal processes now start with only their own input and output.
- The session catalog no longer answers 503 `unsafe_store` when one of SQLite's temporary files is deleted at the moment it is checked.
- Codex session state and sub-agents no longer disappear for up to an hour in the middle of a conversation. Codex can send its session-end hook and then continue the same conversation; FarShell treated everything after it as late events of a finished session. A new prompt, tool call, approval request or sub-agent start received after the end now brings the conversation back with its pane and sub-agents, even when several Codex sessions share a folder.
- Codex sessions that share a folder now each show their own state and sub-agents. FarShell matches the conversation name Codex puts in the terminal title with the saved name of the conversation, so it also follows `/new` and `/resume` in the same pane and reconnects after a server restart. A brand-new conversation can stay blank for a few seconds until Codex names it, and conversations with the same name still fall back to the folder rule.

- A queued agent message that is stopped before typing because the receiver's message policy holds or refuses it now shows a readable reason in the prompt queue instead of the raw code `inbound_hold` / `inbound_refuse`.
- `fsh hooks install` / `fsh sync` no longer delete Codex hook trust records. Codex can store them inside the FarShell-managed block of `~/.codex/config.toml`, and reinstalling rewrote that part, dropping the trust of every hook (including non-FarShell ones) so Codex treated them as unreviewed. `fsh hooks uninstall` keeps them too.
- Terminal text could turn into scrambled glyph fragments when many sessions were open (worse on a machine with many sessions). Sessions that are not on screen now release their WebGL renderer and take it back when shown again, so the number of GPU contexts follows the visible panes instead of the session count; web-font loads and file-window repaints also clear the glyph cache once per burst and only for visible terminals. The initial-payload cap is 301 KiB (was 300 KiB).

- Session sidebar: internal subagent rows under a session now line up with the repository branch graph. Their branch is drawn on the same line as the session (main checkout or worktree branch), and the trunk and branch lines no longer break across the subagent rows or between a session and its first subagent.

- Notifications that leave the machine or show on the lock screen no longer carry terminal or user text. The task-done notice (output watching via ntfy/Telegram; agent stop hook and `fsh run` via ntfy only) used to include the last terminal lines, the agent's last reply or the job's output — which could reveal the shell prompt's user and host name, paths and commands; it now says only "Task done" (or "No response or failed" / "Timed out" for `fsh run`). The delegation child-created push and the queue-blocked pushes no longer include the first 60 characters of the instruction or item, and the browser's OS notification for a quiet terminal no longer shows its output (the in-app toast still does).

- Agent messages: a message another Mac sends twice with the same id (a retry) is no longer queued twice — the first result is returned. `send_message` accepts an optional `request_id` so a call repeated after a timeout sends once. Messages whose sender the server could not verify (the default, without `VT_AUTHZ_ENFORCE=msg`) are now labelled «Unverified» for the receiving agent, on the prompt-queue item and in `fsh msg log`.
- "Waiting for approval" Web Push now goes out whenever a session enters waiting — hook-detected prompts (permission, AskUserQuestion, plan approval, Codex questions) included and with no browser open — once per prompt, kept by the push service for 10 minutes (high urgency, one per session so repeats replace). It is skipped only while a screen is visibly focused on that session with input in the last 3 minutes; a hidden tab no longer blocks it. Approval-button tokens no longer restart at 1 after a server restart.
- Terminal: one slow or half-open connection no longer freezes live output for other connections to the same terminal (e.g. a phone's stale socket after returning to the foreground). Only that connection is closed and reconnects with the replay; terminal sends, pings and closes now have deadlines.
- Open remote terminals (`/ws/remote/*`) and host-switch relay sockets (`/ws/hosts/*/relay/*`) now close when this Mac's login session expires or the device is revoked, like local terminals already did. Before, they stayed open until the browser left.
- Worktrees: a damaged `~/.vt/worktrees.json` no longer breaks the worktree list (rail, delete, open) with a server error; creating a worktree from a linked worktree (or delegating from one) now uses the main repository, so the new worktree shows up and its port band can be removed; the `node_modules` link FarShell made no longer counts as an uncommitted change (deleting a worktree is no longer refused for it, and the rail and session location no longer show one extra changed file); `git worktree add` gets 90 seconds instead of 10, and a failed or timed-out add no longer leaves a half-made folder, registration or new branch behind.
- One-time tickets (`fsh mobile` QR, exposed-port session entry) are issued and consumed under a file lock, so a ticket issued at the same moment is no longer lost and one ticket can no longer be used twice by concurrent requests.
- Server watchdog launchd agent: run at normal priority instead of `Background` (a restarted server inherited the low priority and answered slowly), pass a fixed Homebrew-aware `PATH` so `fsh restart` finds `cloudflared`, and use the on-disk spelling of the script path. Re-run `fsh watchdog agent install` to refresh an existing agent.
- Agent turn checkpoints: with a split index, staged edits and staged new files are no longer missing from a snapshot (the file list is now taken against the temporary index); a `turn-end` that waited behind another job keeps its own turn number and «trusted start» verdict instead of taking the next turn's; old checkpoint refs of deleted worktrees and of repositories switched off are now removed by the usual age rules (a sweep 5 minutes after start, every 6 hours and right after switching a repository on or off), instead of staying forever.

---

## [2.15.3] — 2026-12-10

### Changed

- Align English labels, command examples and the in-app guide with the current UI; update Korean and English help paths together, including voice, permission and conversation archive navigation.

- Organize shortcut, permission and history settings by task; add shortcut filtering, correct save-mode and security guidance, distinguish unused agents from hook failures, and repair settings search destinations.

- Group voice and notification settings into five purpose-based pages, make the phone microphone visibility setting searchable, and simplify the recording popup with expandable model details.

### Fixed
- **macOS network statistics avoid hostname lookups.** Numeric `netstat` output keeps address resolution from consuming the bounded collection deadline and hiding network rates.
- **Resumed conversations leave the ended list immediately.** The list and its count now check open runtime bindings as well as agent hooks, so a conversation no longer stays under Ended while duplicate launch protection says it is already running. Its history is kept, it returns when the runtime ends, and a failed or unconfirmed launch stays in the ended list.
- **On the phone, holding the terminal a little too long no longer starts text selection.** Selection (word highlight, handles and the Copy bar) used to start after 0.5 s, and a tap that moves the cursor also had to end within 0.5 s, so a slightly long tap turned into a selection. Selection now starts after 1 s, any touch released before that (without moving more than 8 px) is passed to the app as a tap, and Android phones vibrate briefly when selection starts.
- **Claude worktrees show the correct session location when nested inside another worktree.** Git metadata access verifies the shared Git directory and registration backlinks, including nested Claude worktrees, while private-file browsing remains blocked. A location lookup failure now shows pending information for that location instead of another folder's branch.
- **Reconnecting restores the whole recent output again.** The saved output was sent one tiny piece per message, so a busy session could need thousands of messages and the oldest part was dropped to fit the send queue. It is now sent as at most four 64 KB messages.
- **A tunnel that lost Cloudflare is restarted again.** The tunnel watchdog looked for reconnect-failure wording that current cloudflared (2026.x) no longer prints, so it never fired: on 2026-12-03 the public address of two Macs was dead for hours (`Unauthorized: Tunnel not found`) while `fsh status` still showed the tunnel as running. The watchdog now reads cloudflared's own connection count (`/ready` on its local metrics address, taken from the main tunnel's log) and restarts the tunnel when it stays at 0 for 5 minutes (`VT_TUNNEL_WATCHDOG_NOT_READY_SEC`), or at once when Cloudflare reports an anonymous tunnel as deleted. It does not restart while the Mac cannot reach Cloudflare (a restart then would only throw the old address away), it never restarts a named tunnel that no longer exists in the account, and repeated restarts back off from 2 to 30 minutes. The old wording check remains only for when the metrics address is unknown. It also still called the old `bin/vt` (removed on 2026-09-10), so even a detected failure could not restart anything; it now calls `bin/fsh`. Its restart timeout went from 60 to 240 seconds, so it no longer cuts off `fsh tunnel restart` while that waits for the new address before handing publishing to the background.
- **`fsh status` shows whether the tunnel is actually connected.** A new `Link:` line under Cloudflare says connected / disconnected (for N minutes), and why an automatic restart is being held.

---

## [2.15.2] — 2026-11-27

### Fixed
- **Ended conversations and the conversation history show titles again.** Almost every conversation read 「제목 없음」 (Untitled): Claude Code writes its automatic title as `aiTitle`, which was never read; conversations collected before titles existed were never re-read; and a Codex conversation's title could be the `# AGENTS.md instructions` text Codex inserts. Titles are read from the right keys now, a name you gave with /rename is never replaced by a later automatic title, and the server fills older conversations once in the background (Claude from FarShell's archived copy, Codex from the first prompt you typed). A conversation that still has no title shows its last prompt, dimmed.
- **The server spends less CPU while you watch your sessions.**
  - Agent detection reads one process list per check (`ps` once) instead of starting `pgrep` and `ps` for every pane, child and grandchild. Measured on a 4-session Mac: 0.137 s → 0.046 s per check, same results.
  - System stats read total memory once and the GPU (`ioreg`) every 15 s instead of on every HUD refresh.
  - Output watching, the auto-responder and approval-prompt detection read a session's output once, no matter how many screens show it. Before, two screens on one session fed the same output twice, which also repeated lines in the idle-notification summary.
  - The conversation search index closes its database connections; they used to pile up (16 → 46 open handles) until garbage collection ran.

---

## [2.15.1] — 2026-11-26

### Added
- **Each repository can have its own icon and color.** The folder icon at the head of a repository in the session list was the same for every repository. Right-click the head (on the phone, long-press it) or use the mark button in Session list settings › Repositories to pick one of 17 icons and 6 colors (or reset). The choice is saved on that Mac (`rail.repoMarks` in the workspace settings), so every device viewing that Mac shows the same marks and picks up changes without a reload. Only names from the fixed list are stored; unknown values fall back to the folder.
- **The usage panel opens the account settings.** A gear button in its header goes to Settings › Agent accounts (profiles and the default account for new sessions).
- **The usage panel shows the default accounts** (the global `~/.claude` and `~/.codex` that no FarShell profile owns), also with `VT_USAGE_PROVIDER=native`.
  - Codex reads `~/.codex` as before. When a Codex profile is proven to be the same account (by the account id Codex returns), only the profile card is shown, tagged «same as default account».
  - Claude never reads the system Keychain. The «default account · Claude» card has a «Turn on collection» button that wraps the global `statusLine` with `bin/fsh-statusline --profile system`; your own command still runs unchanged, and «Turn off collection» puts it back. It asks for your password again, writes only that key and keeps a `settings.json.vtbak` copy. Values appear after a Claude session on the default account replies once.
  - Profiles keep following your own statusLine command, never the `system` wrapper, so a profile's limits are never recorded as the default account's.
  - New routes: `GET`/`POST /api/usage/system-claude`.

---

## [2.15.0] — 2026-11-25

### Fixed
- **The internal-agent count shows only live agents.** The session row's chip counted finished subagents too (`내부 4개` above 「끝난 서브에이전트 2」). The chip now counts working agents and idle ones heard from recently, and hides when every agent has finished; the collapsed strip's hover card reads 「내부 에이전트 2개 · 끝남 2」 (or 「끝난 내부 에이전트 2개」).
- **The customization manager no longer hangs for minutes when `codex plugin list` fails.** The list asked Codex for its plugins once per repository, and a failed or timed-out call was retried each time (30 s × 25). A failure is now remembered for 20 s while one list is being built; a normal call outside a list still retries at once.
- **A terminal left open no longer collects stray text like `2026;0$y` in its prompt.** On every reconnect the server replays the session's saved output, and the saved copy still held one-shot terminal queries (device attributes, mode reports such as `CSI ? 2026 $ p`, version and colour queries). The browser terminal answered each of them again and the answers were typed into the session. The saved copy now drops queries, clipboard writes (OSC 52) and bells before it is stored (`server/replay_filter.py`); live output is unchanged, so programs still get their answers once. The replay marker the page used to skip old clipboard writes (`scrollback_end`) is gone with it.

### Changed
- **The customization manager lists each skill, plugin and MCP server once.** The same skill used to show up once per repository (25 repositories × ~90 skills ≈ 2,600 rows). Now it is one row that says «on in 2 of 3»; expand it to see and switch each repository separately, or use «Turn all on / off» (only the repositories whose state differs are changed, and the review dialog lists every one; more than 64 are reviewed in several parts). The server still sends one row per repository, so ids, notes and presets are unchanged.

---

## [2.14.0] — 2026-11-25

### Added
- The file viewer can now read `/tmp` (outside `VT_BROWSE_ROOTS`), read-only: only files and folders owned by the server user, readable by other users (files `o+r`, folders `o+rx`), regular files/folders only. `0600` secrets, other users' files, sockets, symlinks leaving `/tmp`, and tool state folders (`vt-pids`, `vt-uploads`, `claude-*`, `tmux-*`, `pytest-of-*`) stay closed; the usual deny list and hidden-folder rules still apply. No folder registration needed. Set `VT_BROWSE_TMP=0` to turn it off.

### Changed
- The account a session was created with is no longer shown as a badge on the desktop session rows; it is in the row's ⋯ menu info (and the folded strip's hover card).

- **A session that needs your answer stays in its repository.** The attention section at the top of the session list now shows it *in addition to* its repository group instead of moving it out; before, the last session of a repository asking a question made that repository look empty and jump or vanish until you answered. The rename field opens in one place only (the top copy while the session is waiting), and ordering by drag works in the repository group only. The collapsed 48px strip and the phone tiles are unchanged.

- **A collapsed repository now shows how many of its sessions are alive and how many are waiting for you** (`3 · 1`; the tooltip spells it out). Expanded groups keep the plain count.

- **Responses are gzip-compressed now.** The server sent everything uncompressed (the first screen's CSS/JS alone is about 1.2 MB). Text responses of 1 KB or more are compressed — the app's CSS/JS about 4–7× smaller, the 5-second session list 48 KB → 8 KB. Credential and pairing paths, binary downloads, ranges and WebSocket traffic are left as they were.

- **The session and repository lists are only re-sent when they change.** The 5-second poll re-downloaded the same ~58 KB list every time. The server now tags each answer with a content hash and replies `304` (no body) when nothing changed; the page keeps the last answer in memory. The responses stay `no-store` — nothing is written to the browser cache.

- **Only the newest daily catalog backup is kept (was seven).** Each backup is a full copy of the session-record database (about 0.9 GB on a large store), so a week of them used about 6 GB of mostly identical data. The conversation text and the CLI's own files are not part of this rotation. The cost: a damaged database can only be rolled back to the last night's copy, not to an older one.

- **Conversation copies are stored compressed (about half the size).** New chunks of the conversation archive are zstd-compressed on disk (`chunks/<digest>.z`); their names, the manifests, replication and export/restore are unchanged, and every read is still checked against the chunk's sha256. Chunks stored earlier are converted with `fsh archive-compress` (`preview` measures, `apply` converts with a re-check of every chunk before its raw file is removed, `expand` converts back — run it before going back to an older FarShell). Nothing is converted automatically.

- **`fsh archive-compact preview` shows what trimming the stored conversations would save.** Read only: it measures, per rule (duplicated tool-result copies, base64 images, huge tool output), how much smaller the archived conversations would be and what would disappear, grouped by how long a conversation has been idle. Nothing is trimmed.

- **`fsh archive-replicas` removes what other Macs replicated to this one.** After turning replication off (settings › 대화 보관), `preview` shows and `apply` removes the received conversations, the raw chunks only they use and their search index, so each Mac keeps only its own conversations. It refuses while replication is still on, takes the daily catalog backup first, never touches this Mac's own conversations (a chunk shared with one is kept) and puts back any chunk a capture started to use during the grace wait.

- **A repository with no sessions no longer shows an expand/collapse arrow, and a collapsed repository opens by itself when a new session starts in it.**

- **Settings sections load their first data together and draw once** (a loading state is shown, waiting at most 1.5 s), instead of each section fetching and redrawing on its own.

- **Dependencies:** `softprops/action-gh-release` 3.0.4 (pinned to the verified commit), `vite` 8.3.8, `vite-plugin-solid` 2.11.17, `tailwindcss` / `@tailwindcss/vite` 4.3.5, `marked` 18.2.1, `dompurify` 3.4.18. `solid-js` 2 and `jsdom` 31 (major versions) are not taken.

### Fixed
- Links in the terminal that an app wraps by itself (e.g. a long URL or path that Claude Code breaks at the screen width and indents on the next line) are now recognized as one link. Before, only the cut-off first line was linked and opened a truncated address. A line is joined only when the upper line ends within 2 columns of the right edge on URL/path characters and the next line, after its indent, continues with URL/path characters.

- **The same repository no longer turns into two after a restart.** A project was keyed by its path *and the disk device number*, which macOS renumbers between boots, so a repository came back as a new, unregistered project (and showed up under 「저장소 밖」) while its registration stayed on the old row. A project is now its real path alone, the database refuses a second row for a path, and a one-time upgrade (format 4, copy kept as `catalog.sqlite3.v3.bak`) merges the rows already split. A git repository you only opened in a shell is now listed under its own name (dimmed) instead of 「저장소 밖」.

- **Security: an agent could pose as another agent by sending `X-Forwarded-For: testclient` straight to the local server.** uvicorn now starts with `--no-proxy-headers`, and the reported-pid path used by the test client is only open when a test switch is on (never in the running server). Needs a same-user local process holding the machine token.

- A session could get a needless `-1` on its alias: create/resume operations left «running» since October held the aliases of ended sessions forever. Only operations started in the last 10 minutes hold an alias now.

- The «Ended N» label in the session list no longer splits into two lines (`Ended` / `14`) in a narrow list; the «last …» time on its right shrinks first.

- A row in the attention section can no longer be dragged — there was nowhere to drop it, so dragging did nothing.

---

## [2.13.1] — 2026-11-18

### Changed
- Messages and delegations from another Mac show that session's alias (the sending Mac includes it; an older Mac still shows the ID). The reply address stays the ID, and a received alias is cleaned (printable characters, 64 characters, no brackets) before it reaches a header. `fsh handoff desktop` shows the alias too.

---

## [2.13.0] — 2026-11-18

### Added
- **Phone mic button switch.** Settings › Voice › «Show mic button on phone» (per device, on by default) hides the floating mic button and the focus-mode key bar mic key. Recording still works from Settings.
- A session's row menu (and the folded strip's hover card) now shows the account it was created with, under the location lines.

### Changed
- **Sessions have an ID and an alias.** A new session's tmux name is a random ID (`s-` + 8 hex) that is not shown to people; everything people see and type is the session's **alias** — rail, palette, cards, toasts, kill confirmation, voice and queue targets, share and approval dialogs, notifications, delegation and message headers, the TUI, terminal window titles (`@fsh_alias`) and `fsh attach|voice-target|mobile --session|ssh|msg send|pair start --session`, `vt queue add` (alias or ID; an exact ID wins). Renaming changes only the alias (Korean allowed, 1–128 characters); aliases are unique among live sessions on a host (`409 alias_taken` for a person's rename, `name-1`, `name-2` for automatic ones), and a revived session whose alias was taken meanwhile gets `<repository>-N`. Stored keys (queue target, voice lock, message `to`, layout) keep the ID. The row menu shows one copyable «ID» line. Existing sessions and `dev` keep their names as IDs; on first start, overlapping aliases of live sessions are numbered once (previous values saved in `~/.vt/session-catalog/alias-migration-*.json`). New `GET /api/tmux/resolve`.
- **A session with a running CLI stays in the repository the CLI was launched in.** When the agent `cd`s elsewhere inside the CLI, the session no longer jumps between repository groups; moves into a worktree of the same repository are followed. Branch and change counts still follow the agent's current folder.
- The System panel's network card shows download and upload on two separate lines instead of one.

### Fixed
- «Kill» on another Mac's session from the web did nothing: it stopped with a script error right after the confirmation.
- Re-sending a session create with the same `operation_id` returns the first result instead of a name conflict.
- Manage MCP & skills: the session view's context line shows the account name and project folder instead of full paths (paths on hover), and the session picker re-reads the list on every load and clears a selection whose session has ended.
- The focus-mode key bar's mic key was taller than the other keys on a phone (the menu-item 44px minimum applied to it).

---

## [2.12.4] — 2026-11-17

### Added
- **A log for notifications, errors and requests.** A toast used to vanish after a few seconds and an error toast kept only `e.message`; now everything that reaches you is also recorded — every toast, failed requests (method, path, status, time, the server's error code), script errors, stale chunks after a deploy, CSP violations, and lost connections. Open it from the palette («Log»), the **Details** button on an error card, the status-bar message, or the status-bar **Errors N** chip that appears while you have unseen errors; on a phone from Settings › Tools › Log. «This screen» shows this tab's whole log and survives a reload; «All screens» shows the errors and warnings the server keeps from every device (`~/.vt/client-log/`, 7 days or 20 MB, a logged-in person only). Rows unfold to the stack and request; **Copy for an issue** builds ready-to-paste text. Tokens, cookies and passwords are masked in the browser and again on the server. New `POST/GET/DELETE /api/client-log`.

### Changed
- Clicking the status-bar message opens the log instead of dismissing it.
- The safe-mode strip at the top is gone where a status bar exists (the chip says it); on narrow screens it stays as a thin neutral strip instead of a red one.
- `console.error` calls across the app (about 25 files) now also land in the log, and error toasts that catch an exception carry its stack and request.
- **The information at the top of a row menu is clearer.** It now uses the same layout and data as the folded strip's hover card: a state chip, then aligned icon · value · right-hand lines — the folder once, shortened with `~` (the full path on hover; it used to repeat the project name above the absolute path), the branch with its +N −N and worktree tag, internal agents and delegated sessions, background shells with their elapsed time and the command on a muted line under the description, other screens and sharing. Empty lines are left out, long lists collapse to "N more", and the text can still be selected and copied. The old separate summary code is gone.

---

## [2.12.3] — 2026-11-16

### Added
- **Sort the session list your way, the same on every device.** Repositories chain up to three criteria — with sessions first, waiting first, name, registration or recent activity (default: with sessions first, then name) — and "Outside a repository" sits right below the repositories with live sessions. Sessions can be ordered by creation, name, recent activity or by hand: drag within a branch, or "Move up/down" in the row menu (long-press on a phone). The order is saved on the Mac, so every browser and phone viewing it sees the same list.
- **Tidy ended conversations.** The ⋯ menu on a repository's "Ended N" line archives its ended conversations — all, or only those older than N days (default 7, set in settings › Cleanup, where you can also tidy every repository at once). Running conversations are skipped, nothing is deleted, and the notice afterwards has Undo (`POST /api/session-catalog/conversations/archive-ended` · `…/unarchive`).
- The status, location, branch and background-shell lines at the top of a row menu, and the folded strip's hover card, can now be selected and copied.

### Fixed
- **A session that kept failing to open with 409 opens again.** If this browser screen already had a web session for that tmux session that was attached without its runtime (an older restore or an attach by name only), opening it from the list answered `409 runtime_changed` until the server restarted — reloading did not help. The existing web session is now bound to the runtime instead, and one left over from an older runtime of the same name is replaced.

### Changed
- **The session list is denser.** A folded repository takes one 28 px line (was 47 px), the repository head is the same height folded or open, and session rows, worktree branches and the gaps between repositories lose their spare padding (about 13% shorter for an open repository).

---

## [2.12.2] — 2026-11-16

### Added
- **Agent checkpoints section in the source-control tab.** Between the change list and the commit history: turn checkpoints on for the repository with one button (off by default), see each Claude Code / Codex turn (when, files changed, `+N −M`, tags such as `HEAD moved` or `Some left out`), open a turn to read its changed files and each file's diff. Read-only; restore comes later. It re-reads itself when a checkpoint is recorded.

### Fixed
- **Clicking a session in the list opens it again.** A session not yet open in this browser (made in a Mac terminal, on another device, or closed earlier) failed with "Could not open session (400)" until the page was reloaded, because the list sent its catalog id without the runtime id the attach request requires (since 2.12.0). The session list now carries the runtime id, and a catalog id is only sent together with it.

---

## [2.12.1] — 2026-11-16

### Added
- **Agent turn checkpoints (API only, off by default).** When you switch a repository on (`PUT /api/checkpoints/settings`, browser login only), FarShell records the work folder's state in hidden refs inside that repository's `.git` at the start and end of each Claude Code / Codex turn, so a later screen can show what a turn changed. Your branch, HEAD, index and files are never changed; names the viewer refuses (`.env`, `*.pem`, …), untracked files over 2 MB and nested repositories are left out; a repository's linked worktrees share one switch; the switch is kept on this Mac only. `VT_CHECKPOINTS=0` turns it off server-wide. Reading: `GET /api/checkpoints`, `GET /api/checkpoints/diff`. The dock screen and restore come later. Details: `docs/ref/worktree.md`.

### Changed
- **A repository is now where you start a CLI.** Starting Claude Code or Codex in a folder makes it a repository (the git top-level inside git), and it stays in the session list even with no sessions; just `cd`-ing does not create one. Existing conversations are placed into repositories in the background after the upgrade (each Mac from its own records; repositories idle for 90 days start hidden). Running sessions follow where they are now: the CLI's repository while a CLI runs, otherwise the shell's folder after 10 seconds there; anything outside a listed repository is under "Outside a repository".
- **"Ended N" lists the conversations that ended in that repository**, 20 at a time, each with an always-visible Resume that reopens it in its folder. The archive and auto-archive work on conversations too (a conversation you unarchive is not re-archived right away).
- Settings › session list › "Repository" lists the repositories where a CLI ran, with a show checkbox and Remove (records stay); "View" adds the sort order (repositories by registration, name or recent activity; sessions by creation, name or recent activity; optional waiting first — creation order by default). The New session menu's recent repositories are the listed ones, and its search also finds repositories where no CLI has run yet.
- The session catalog format is upgraded to version 3 on first start (a copy of the version 2 store is kept next to it).
- **Sockets reconnect faster and no longer in lockstep.** The terminal, `/ws-agent`, `/ws-workspace`, `/ws-fs-watch` and `/ws-notify` retry with jittered backoff (half to full of the old delay, still capped at 30 s), connect immediately when the screen comes back (visible again, bfcache restore, `online`) instead of waiting out the backoff timer, and give up a connection that has not opened within 10 s. A socket that is already open is left alone; `/ws-voice` gets the jitter only. Shared code: `frontend/js/core/ws-retry.js`.
- **A dead socket that still looks open is found when you come back.** After the screen has been hidden for 10 s or more (or the network returns) the browser sends a tiny `probe` over each open socket and replaces it if no answer or other frame arrives within 2.5-3 s, instead of waiting for the 45 s silence watchdog. Servers answer `probe` with `probe_ack` on the terminal, `/ws-agent`, `/ws-workspace`, `/ws-fs-watch` and `/ws-notify` (a remote pane's proxy answers for itself); a browser only probes sockets whose server has acked, so an older server is left as it was. See `API.md` «Liveness probe».
- Sessions under "Outside a repository" are grouped by their current folder (`~/…`), so you can see where each one runs; the phone tile shows the folder under the name.

### Fixed
- **The status bar no longer swaps chips in and out as live values change.** CPU, GPU, RAM and NET values now sit in fixed-width slots, and a network rate is at most four characters per direction (999.6K rounds up to 1M, not 1000K), so on a narrow window the chips that are folded away stay the same until the window itself is resized.

---

## [2.12.0] — 2026-11-13

### Security
- **Agent tool input no longer leaves the server.** The hook's raw `tool_input` (a Write's whole file content, an Edit's strings, a Bash command that may carry a token) used to go out with every `/api/agent/status` response, `/ws-agent` message and peer relay, though nothing read it. It is kept server-side; clients get a short `summary` instead (a file path relative to the working folder, or the program name of a Bash command).
- **Session names are checked wherever a session is created or renamed.** `POST /api/tmux/create` used a requested name as is unless an account was chosen, and tmux expands `#(...)` in that value as a shell command; the route is also callable with the machine token. One rule now applies to every create and rename (letters, digits, `_`, `-`; not starting with `-`; up to 64 characters). Lookups by name use tmux exact matching (`=name`), so `app` no longer matches `app-1`.

### Added
- **Background shells.** For Claude Code sessions, the rail cell and phone tile show how many background shells are running (`>_ 2`), and the row menu summary lists running and ended shells with the last check time; command lines stay on this Mac. The list comes from the `background_tasks` Claude Code sends at the end of each turn, so an ended shell shows up at the next turn end.
- **Running sessions carry the last instruction you typed** (this Mac's screens only), skipping delegation tasks, results and agent messages. Delegation branches say when a report arrived and whether the parent has picked it up; delegations closed over a day ago leave the branch.
- **Session list API: newest first, search and repository filter.** `GET /api/session-catalog` can page by most recent activity (`order=activity`, `cursor`), search the visible name, tmux name, conversation title, branch and last prompt (`q`), and filter by repository (`project`). Rows now carry the CLI, conversation title and count, the branch when the run ended, the last prompt a person typed (this Mac only), and the visible name with whether a person chose it. The old id order still works.
- **A visible session name that can change at any time.** While nobody has named a session, its visible name follows its tmux name and, when Claude Code or Codex starts in it, becomes that folder's repository name (Settings: `auto_name`, on by default); the tmux name itself never changes. A name a person gives stays until they switch it back to automatic.
- **「Mark as ended」 for a run whose state could not be read for over 10 minutes**, so it can be resumed or archived; tmux is not touched, and the run is revived if it turns out to be alive.

### Changed
- A split-screen group can be renamed again, from the row menu's "Rename group" on the rail and the phone's long-press sheet (the group header that used to hold it was removed with the branch graph).
- The menu summary line and the hover card no longer say "Idle" (the rows stopped saying it earlier); screen readers still hear the state.
- The rail view filter for sessions made outside FarShell is now called "Sessions started in a terminal" instead of "Created directly (CLI/tmux)".
- **The phone session list is repository-grouped two-column tiles.** Each repository has a head (name, main branch, count, a "+" to start a session there) and tiles with the state ring, name, what is happening now (or the change count), the worktree branch and, for a delegated child, its parent and whether its report was read. Waiting tiles have an amber border. "Ended N" opens that repository's ended sessions (always-visible Resume), and the archive is the same as on the desktop. The in-list answer buttons, the sort switch and the delegation lanes are gone; the long-press menu is a proper dialog (focus, Escape) and no longer has Move up/down.
- A repository that is not registered in the repository list now shows its main branch on the rail and phone repository head, taken from a session working in the main worktree. A long main branch on the phone head is shortened with an ellipsis instead of pushing the head off screen.
- Sub-agents of the same kind are numbered among the rows on screen only, and an idle sub-agent reads "Waiting" instead of "Idle" (Codex children idle between turns); stale idle ones are hidden. Menus and hover cards no longer say "Created directly" — only sessions from another Mac say where they came from.
- **New session menu picks the repository first** and shows the name each choice would get (repository search, recent repositories and their worktrees, home folder, plain terminal, a one-off account). Each repository head in the list has a "+" that opens a session there.
- **The archive has search and repository chips** (name, conversation, branch, last instruction and folder path), groups results by repository and pages past the first 200; every item has an Unarchive button.
- **The list settings sheet has tabs: Repositories · View · Cleanup.** Cleanup holds auto-archive and the two session settings that had no screen yet — name a session after its repository when a CLI starts, and end a resumed session with its CLI — and asks for your password again when changed. It is hidden while viewing another Mac.
- **Collection, limits, backup and replication of conversation archives moved to Settings › Conversation archive**, each with a plain explanation of what it does; the conversation history window now only searches and reads.
- **The desktop session list is a repository branch graph.** Sessions are grouped under the repository they started in (with its main branch), sessions in another worktree of that repository hang on a worktree branch, delegated sub-sessions hang under their parent with 「Report in」 when the parent has not read the report yet, and each repository ends with 「Ended N」. Each cell shows the visible name, elapsed time and an always-visible ⋯ menu, and a second line only when there is something to say (waiting kind, the tool at work, an unseen completion or your last instruction) — no more 「Idle」, 「Created here」 or repeated branch/location text. Ended sessions keep an always-visible Resume button; clicking one lists its linked conversations and says where and under which name it will reopen. Removed: the Group by repository toggle, name/manual sorting and drag reordering, Recently ended, renaming ended sessions and the in-list answer buttons.
- **「Not seen yet」 is shared by all your devices and counts completions only.** Looking at a finished session on the phone clears the mark on the Mac too; a completion that arrives while another device is acknowledging the previous one stays marked. Working/waiting changes no longer get the mark — their state already says so.
- **The session catalog format is upgraded to version 2 on first start.** A copy of the old store is kept next to it (`catalog.sqlite3.v1.bak`), and old backups are upgraded when restored. Running an older FarShell afterwards disables session records and the conversation archive until the newer version runs again or the copy is put back (see `docs/ref/dev.md`). Sessions that ended under their first automatic name (`server`) now show the name they last had in tmux.
- Auto-archive counts from a session's last activity instead of its last run's end; a session that never started is archived a day after it was created; the first pass runs five minutes after the server starts.
- Conversation titles are refreshed as the transcript grows (Claude writes its title later in the file; Codex conversations take their first prompt).
- Agent status sent to another Mac through the relay goes through one filter (`agent_status.remote_view`), and `/ws-agent` sends to local and relayed sockets separately, so fields meant for this Mac only can be kept off the relay.
- Instruction files are split by location: the shared guide is the root `AGENTS.md`, a developer's own working rules live in the git-ignored `.claude/AGENTS.md` (Claude Code reads both when no `CLAUDE.md` exists). `guard_personal.py` refuses to commit `.claude/AGENTS.md` or a root `CLAUDE.md`, and `check_docs.py` fails if a `CLAUDE.md` or `.claude/CLAUDE.md` reappears, because any of them stops Claude Code from reading `AGENTS.md`.
- `AGENTS.md` is brought up to date: the build-output contract names `core.js` and the lazy chunks and states the 300 KiB initial-payload cap, the area index lists `keyboard-input.md` and `session-ui.md` (a new check fails when a `docs/ref` document is missing from it), the validation list matches CI, and isolated test servers must also set `VT_STATE_DIR` and `VT_UPDATE_CHECK=0` so the background update check cannot touch the real state directory. `docs/ref/dev.md` documents that e2e tests must not run under a `.claude` path.
- The repository has one agent instruction file, `AGENTS.md` (project overview, document map, area index, validation, contracts, branches). `CLAUDE.md` is gone: Claude Code reads `AGENTS.md` itself, so keeping a second file only invited drift. `scripts/check_docs.py` now checks `AGENTS.md` for the endpoint-table and index-size rules it used to apply to `CLAUDE.md`.

### Fixed
- A delegated session whose parent is itself a delegated session (a grandchild) is listed again under the top session on the rail and phone; before, it was not drawn anywhere. A broken lineage loop no longer hides its sessions.
- The "Another account, this time only" line in the New session menu now appears as soon as the account list arrives; before, it showed only the next time the menu was opened.
- A long main branch in a rail repository head is shortened with an ellipsis (full name in the tooltip) instead of pushing the count and buttons aside.
- On the rail, a selected or waiting session cell raises its secondary text one step on the tint (muted to sub, sub to text, and the amber waiting text to text) so it keeps 4.5:1 contrast, as the old rows did.
- **Claude Code's own worktrees (`.claude/worktrees/<name>`) show up** in the session location and the repository list, and the catalog places their sessions under the repository. Files inside stay closed to the browser.
- **A session's repository is no longer lost to a passing Git error** — the first placement is retried, and a session first seen outside a repository moves once into the repository it later works in. Session rows now carry that place (`home`) and the visible name.
- The session row no longer flips between the CLI's and the terminal's location when Git is briefly busy; same-named repositories are told apart only by the ones on screen.
- The worktree list and the session row count changes the same way (untracked files included) and show ahead/behind from the same call.
- Worktree membership: an untagged session in a worktree is listed even when another session there is tagged; a background pane no longer tags its session; a worktree nested in the main checkout keeps its own sessions.
- **Resume works after a reboot.** The server started at login did not have `~/.local/bin` on its PATH, so resuming said the CLI could not be found. The CLI that ran a conversation is now recorded (from the process itself, not from what its hook says) and resume uses it, then that CLI's PATH, the server's PATH and the usual install folders, skipping any file another user could swap. The server also gets the usual install folders at the end of its PATH, and `fsh doctor` shows which Claude Code and Codex it will use.
- **A resumed session ends when its CLI ends**, instead of leaving an empty shell; a CLI that fails to start keeps its error on screen. Settings: `resume_ends_session`. A conversation recorded under a managed account resumes with that account.
- Sending a queued prompt to a chosen session, the voice target lock and starting an agent in a worktree could not find the session's pane (an Unreleased regression from exact name matching).
- **New sessions are named after their repository.** Every way a session is created (the new-session button, a snippet, opening a worktree or an agent in one, resuming a conversation, a paired Mac, a delegated child) now uses one rule: the start folder's repository name (a linked worktree's own folder name inside one), the folder name outside a repository, `home` for the home folder, then `-2`, `-3` when taken. A new session used to be called `server` (the server's own folder), a worktree session `wt-<repo>-<branch>`, a resumed one `fsh-<32 hex>`. Opening a worktree no longer reuses an unrelated session that merely had the expected name.
- Renaming a session inside tmux (`prefix $`, `tmux rename-session`) no longer closes its browser terminal; the web session follows the new name.
- Items that are delivered later now find their session by its own key instead of its name, so a renamed session still gets them and a new session that reuses an ended session's name does not: prompt-queue items, the voice target lock (`fsh voice-target`), and the link between a running agent and its conversation record (which could stay unlinked after a reboot when two records had the same name). Restoring a saved layout no longer fills a pane with another Mac's session of the same name.
- After a reboot, sessions that had been running no longer stay 「state unknown」 until a new tmux server starts. A missing tmux socket now counts as "no server", the same rule the delegation ledger uses, so they are recorded as ended at once and can be resumed or archived.
- One odd tmux reading no longer marks every session 「state unknown」: a pane kept after its process exited is a normal row, a session appearing between the two tmux listings is read again once, and a runtime seen again after it ended is skipped for that session only instead of undoing the whole update (which also paused conversation collection and auto-archive).
- A new prompt clears the previous turn's tool, so a session no longer shows 「Working · Bash」 from the last turn; a subagent's approval request no longer replaces the main agent's tool in the session row.

---

## [2.11.0] — 2026-11-11

### Added
- **`FarShell.app` now has an icon** (`macos/AppIcon.icns`, the `>_` mark on a rounded square, drawn from `frontend/icon-512.png`'s colors and proportions by `scripts/gen_app_icon.py`). It shows in permission prompts, System Settings > Privacy, Activity Monitor and Finder. The icon is part of the app's source hash, so the app is rebuilt once on the next start and macOS asks for permissions once more; a missing icon file just builds the app without one.
- **「Clear cache」 button in Settings › About (정보 및 진단)** under a new 「App files」 (앱 파일) group, so a phone — which has no FarShell menu — can clear stale app files too. It runs the same `app.clear-cache` action as the menu and the palette (confirm, unregister service workers, delete Cache Storage, re-request the app assets, reload; settings and login stay), is a 44px target on a phone, and is found by Settings search (cache / update / clear / 캐시 / 앱 파일 / 새로고침). It lives in the lazy settings chunk, so the initial payload does not grow.
- **Usage per account from official sources** (hotswap H2). A managed Claude profile's `statusLine` is now written by the settings sync as the global statusLine wrapped by `bin/fsh-statusline` (the same command, run unchanged; the wrapper alone when there is none), which keeps the last `rate_limits` of that profile's sessions (0600, atomic) — the only usage source for a long-lived-token profile. A managed Codex profile is read through a short `codex app-server` (`account/rateLimits/read`) when no Codex process uses its `CODEX_HOME`, at most every 5 minutes. The picker rows, the HUD chip tooltip and the usage panel show value, reset, source (`statusline` / `app-server` / `oauth-usage` / `codex-usage`) and age; an official-client window wins over the provider endpoint window by window, and windows past their reset are dropped. The global `~/.claude/settings.json` is never written, and a statusLine a profile chose itself is left alone. `VT_USAGE_APPSERVER=0` turns the Codex source off.
- **Pick an account for a new session** (hotswap H1). The `+` menu, the command palette and `POST /api/tmux/create` take an optional `profile` (a registered profile, `default` or `none`): the new tmux session — and only that one — gets the profile's `CLAUDE_CONFIG_DIR` / `CODEX_HOME` and `FSH_PROFILE_ID`, and the variables that would override the chosen account (`ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`, base URL and custom headers; Codex `OPENAI_*`) are truly unset in it, including ones inherited from tmux's global environment. A long-lived-token profile gets its token through a one-use 0600 tmux config file, never a command line or log. A profile that is missing, archived, not signed in or has an unreadable folder or an expired token is **refused with a reason** — the session is never silently created on the default `~/.claude`. Running sessions are never touched; there is no automatic switching, token copying or `clauth switch`. `POST /api/agent-profiles/default` (human session, no password re-check) changes the per-tool default for new sessions, `read/picker` lists accounts with auth state and the last cached usage (no secrets or paths), the session list carries the creation-time account as a rail/Fleet badge, and the profile panel reminds people to register their own accounts only.
- **Delegated child sessions inherit the parent's account** (hotswap H3). A sub-session an agent spawns on this Mac now runs under the parent session's account, through the same injection as a new session (one-use 0600 tmux config file, the chosen tool's overriding variables unset, `@fsh_profile` badge and `injected_sessions` record); only the profile for the child agent's tool is used, a parent without an account behaves as before, and a managed `profile-<hex>` parent hands its profile on. The parent's account comes from the server's records, never from the tmux option an agent could rewrite. An agent still cannot choose an account — `POST /api/delegations` rejects `profile`/`profiles`/`profile_id`/`account` with 400 `profile_not_allowed`. If the parent's account cannot be used now the delegation is refused with 409 `parent_profile_unavailable` (`account.code`) instead of falling back to the default account; the response, the ledger item and the `deleg.spawn` audit line carry the account reason only, never a secret. Children on or from another Mac do not inherit.
- **Info & diagnostics shows the hook state at a glance**: a one-line summary with the last check time, quiet grey checks for registered hooks and amber rows only for problems (a phone expands only the problem rows), and a copy button for the `fsh hooks install` command when something is wrong.
- **Update check.** The server checks the git remote every 24 hours for a newer signed release (read-only `git fetch`, no tokens or user data sent) and shows it in `fsh status`/`fsh doctor`, the FarShell menu (「Update available」) and Settings › Update (업데이트); `fsh update status`. `VT_UPDATE_CHECK=0` or the setting turns it off with no network requests.
- **Automatic updates, off by default** (`fsh update auto on|off|status` or Settings › Update). Applies only signature-verified `stable` release tags, never on the dev channel, devmode, with local changes, across a major version or without a pinned key; runs in the chosen hour (default 04:00) while idle (no terminal input for 15 minutes, no working or waiting agent), at most 3 attempts per version, postponed for up to 7 days. A detached process applies it under a single-run lock with rollback on failure, then the server restarts (tmux sessions are kept) and open screens are told first.
- **Hook auto-check.** The server now verifies that the agent hooks are still registered — at start, every 10 minutes and when `~/.claude/settings.json`, `~/.codex/config.toml` or `hooks.json` changes. A problem shows as a 「Hook check needed」 chip in the status bar and in Settings › About (정보); `fsh doctor` shows the last check time. Read-only: the server never edits agent settings. Web Push is opt-in (`VT_HOOK_HEALTH_PUSH=1`); `VT_HOOK_HEALTH=0` turns it off. `GET /api/hooks/status` is served from the checker's cache and gains `health`, `checkedAt` and `monitor`; the `/ws-workspace` socket gains a content-free `hooks_health` event.
- **Hover card on the collapsed session strip.** Hovering or focusing a cell shows state and elapsed time, tool, directory and branch (worktree, diff), internal agents with `#N` names, delegated child sessions and parent, other screens, share and origin. It never makes a request, follows WCAG 1.4.13 (hoverable, dismissable with Esc, persistent) and does not appear on touch.
- `check_docs.py` reports English documents that still contain Korean prose (reference only).
- **API-endpoint profiles can be injected into a new session and a delegated child** (hotswap follow-up). A profile with a `.farshell-provider.json` (endpoint, key/auth token, headers, model names) is now selectable in the account picker (`auth_kind: "api"`, no usage numbers) and gets exactly the environment the managed launch builds from that file (`agent_profile_runtime.provider_environment`, one computation) plus `CLAUDE_CONFIG_DIR`, in that session only. Values travel through the same one-use 0600 tmux config file as a long-lived token (never argv/`ps`/logs/responses/records) and are quoted for tmux's config syntax (spaces, quotes, `;`, `$(...)`, `#{...}`, newlines safe; other control characters refuse the profile). Variables the profile sets are overwritten, every other Claude authentication variable and the model overrides it does not set are unset. A delegated child of an API-endpoint parent runs on the same environment. `unsupported_auth` now means only a malformed setup file, a Codex profile with an API file, or API + long-lived token together.

### Changed
- **Command palette `:` now says what it searches.** `:` lists only the actions that have a key binding (the 14 keymap actions), so commands without one (Sign out, Clear cache, Update settings) never appeared there; the prefix hint now reads `: shortcuts` and an empty `:` result says to search without the `:` for commands without a shortcut. Behaviour is unchanged.
- **Smaller bundle: the build now runs the minifier's compressor** (`compress`, names still kept, no side-effect-dropping options). The initial payload (`app.js` + `core.js`) goes from 305,789 B to 293,932 B (-11.9 KB; gzip -1.6 KB) and every lazy chunk shrinks too; the 300 KiB cap is unchanged, headroom 1.4 KB -> 13.3 KB.
- **clauth retirement check no longer blocks on the "never copy credentials" rule.** clauth is retired, so `credentials-not-copied` and `mcp-credentials-not-migrated` are gone from blockers, warnings and resolved warnings (old receipts that still list them are filtered). `clauth_stopped` is now computed (no clauth launchd job and no clauth daemon process; the `clauth mcp` plugin client is ignored) instead of a fixed `false`, and the note text says clauth is retired. Other items (`configuration-coverage-incomplete`, `conversation-resume-not-verified`, `skill-coverage-incomplete`, ...) are unchanged, as are the secret-handling rules of settings sync and session profiles.
- The snippet editor's 「This project only」 toggle is a switch like the ones in Settings instead of the old ON | OFF pill.
- **Settings window tidied into one control set.** On/off pills become switches and choices of three or fewer short options become segmented controls (`role="switch"` / `role="radiogroup"`, 44px touch targets, shared state tokens); 40px panel head, 28px section heads, rows and buttons across Voice & notifications (음성 및 알림), Permissions (권한), Info & diagnostics (정보 및 진단) and Agents (에이전트); the detection table columns are renamed "Detection method" and "Accuracy"; browse roots are their own section of the repository visibility sheet. All settings, keys and APIs are unchanged.
- **Korean UI copy cleanup** (English text unchanged). English terms in Korean strings now follow the glossary: the Korean word with the English term in parentheses at first mention only (「폴더 점유(lease)」, 「권한 범위(scope)」), Korean afterwards; 「pane」 is 「페인」 and the internal word 「레일」 is 「세션 목록」. Internal numbers such as 「ADR-27」 no longer appear on screen. Confirm and prompt dialogs name their action (「삭제」「종료」「적용」「저장」…) instead of a bare 「확인」, and 「지우기/삭제」 are no longer mixed for one action. The rules (buttons, removal words, tone, periods) are in `docs/ref/i18n.md`.
- **One interaction-state token set.** Hover, press, selected, selected-hover and waiting-hover are now `--color-state-*` tokens (an ink overlay at 6 / 11 / 13 / 18 / 14 %, per-skin ink for notepad and warp) instead of the old `--menu-hover` (alpha .04~.10 per skin) plus `--color-bg-3` hover. There is one focus ring (`--focus-ring-*`, 2px accent, offset +2 or an inset list for clipped containers; it was −2/+1/+2/0), and every hover rule now has a press (`:active`) state. Hover no longer disappears on selected or "needs you" session rows, selected segments or pressed toggles. Transitions are `--dur-fast` (120ms) colour/opacity only — the activity bar included — and are off under `prefers-reduced-motion`. `check_contrast.py` and `tokens-contrast.test.js` now check all of it on the 9 skins.
- **One menu spec.** The FarShell menu, the row/`+`/host menus, the file-tree row menu, dropdown lists and the port sheet share one look: raised surface, 8px radius, 28px items (44px on a phone), 13px text, 14px icons, shortcut column, separators and section labels. The row menu, `+` menu and catalog menus gained icons; a dangerous item gets a separator above it.
- **Tooltips** keep inside the sidebar or dock they belong to (flipping or clamping at the panel edge), stack the sub-line under the title at the same x, and use the raised surface with a visible border and shadow.
- Removed the old `--menu-hover`, `--crust`, `--wrad` and `--trad` aliases (all consumers migrated to `--color-state-hover`, `--color-scrim`/`--color-bg-2` and `--radius-*`).
- Collapsed strip cells no longer carry the shared `data-tip` tooltip (the hover card replaces it) and now have an accessible name.
- Public documents (`docs/ref`, `DESIGN.md`, English help) are English; UI names are written `English name (한국어 이름)` (rule in `docs/ref/i18n.md`). Text read by AI agents (MCP tool descriptions and agent-facing errors) stays Korean in every language.
- The Claude Code hook set grows from 12 to 13 events with `PostToolUseFailure`; run `fsh hooks install` or `fsh sync` (also done by `fsh update`) to register it — until then `fsh hooks status` lists it as missing.

### Fixed
- **Palette search matches decomposed (NFD) Hangul.** `fuzzyMatch` compares both sides in NFC, so a query typed as separate jamo no longer returns 0 results. English, digits, symbols and empty queries behave as before.
- **Creating a session with a chosen Claude profile no longer re-adds FarShell hooks a person removed from that profile.** The automatic settings sync (`statusline_only`) used the full hook installer whenever the global statusLine changed; it now only rewrites the script path of FarShell hooks already present (`claude_hooks.refresh_installed`), so a moved checkout keeps them working but nothing is added, removed or touched in other people's hooks, MCP definitions or `.claude.json`. The explicit `fsh profile sync-settings` and the managed launch still install the full set.
- **Long-pressing a session row no longer leaves a text selection (blue handles) on the bottom tab label.** Chrome's long-press word selection picks the closest selectable text when the touched element (the sheet's backdrop) is not text; the sheet itself was already `user-select:none`, so it skipped to the 「Settings」 tab label. The session sheet's backdrop is now `user-select:none` too (terminal text and inputs stay selectable).
- **`POST /api/tmux/create` with `profile` returned 500 for a non-numeric `cols`/`rows`.** It now validates integers 1..1000 and answers `400 invalid_dimensions` (and `400 invalid_name` for a name outside `[A-Za-z0-9_-]{1,80}`). A profile folder that disappears mid-launch (also for a delegated child) is the fixed refusal `profile_unavailable` instead of an exception text that could quote a path. The 500-row cap on `injected_sessions` no longer drops the record of a session that is still alive (a delegation from a long-lived parent was refused as `parent_profile_unverified`).
- **CI flake: `test_default_route_needs_a_human_session_and_has_no_elevation`** compared guard functions with `is`, which fails when another test re-imports `auth` in the same worker; it now compares module and qualified name (the human-session-only and no-elevation checks are unchanged).
- **Phone: the session long-press sheet's Cancel was hidden behind the bottom tab bar.** The sheet sat in the Sessions screen's stacking context (below the tab bar), so touches near the bottom went to the tab bar. It is now rendered in `body` with its scrim above the tab bar (as in the specimen), so Cancel and every item are tappable; the sheet and its title also no longer keep a text selection or handles after the long-press.
- **Phone layout alignment.** Header rows of the bottom-tab screens (Changes, Files/Attachments, Settings) now share one 16px + safe-area side gutter (the Files refresh and Attachments Upload buttons sat 4px from the edge); the Info & diagnostics hook table's amber rows no longer spill 6px past the settings gutter; and Settings › Appearance puts its first group (Skin) under the same group spacing as every other section.
- **Build and console warnings cleaned up.** `vite.config.js` is now `vite.config.mjs`, which removes the "ESM syntax in a file loaded as CommonJS" build warning (output is byte-identical apart from source maps; the updater watches both names so an update from an older version still rebuilds). `index.html` also declares `mobile-web-app-capable`, which silences Chrome's deprecation warning for the `apple-` meta alone. The `Unrecognized feature: 'hid'` console message on browsers without WebHID is intentional and now documented in `docs/ref/auth.md`.
- **429 lockout caused by a login page's own requests.** The pre-auth failure limit now counts the same wrong cookie/token once per 60 s per source (a different value is still counted every time), a 401 for a `vt_session` cookie whose signature does not verify deletes that cookie, and the frontend holds API calls and the workspace/fs-watch/notify sockets until login completes (`/api/auth*` and `/api/health/live` excepted). Before, opening the page with a cookie from another FarShell port on the same host sent ~18 unauthenticated calls and locked the correct password out for 5 minutes. Two FarShells on one host still share the cookie name (documented in `docs/ref/auth.md`).
- **Frontend bundle strips whitespace and comments again; the initial-payload cap is back to 300 KiB.** The vite 8 migration left the `build.minify` options without effect in lib mode, so `app.js` + `core.js` kept indentation and source comments (346,035 B) and the cap had been raised to 350 KiB. Whitespace removal now goes through `rolldownOptions.output.minify` (names and syntax are kept so the build-output tests still work): 287,512 B, `voice.js` 52,852 B.
- **Phone: opening a viewer and then tapping a bottom tab no longer leaves a dead history entry.** Closing a route panel with `history:'replace'` left its history entry behind, so the next Back press closed nothing. The entry is now actually popped (one step per panel, only while the current entry carries the panel marker, with a 300 ms wait guard); history pushes that arrive meanwhile are queued in order.
- **Expanded rail: delegation branch lines show the child's state again.** The turn into a merged child is drawn in the done colour and a failed child in the error colour (closed children stay faint), matching the collapsed rail and the phone Fleet. The expanded rail had hard-coded the neutral line, so every branch looked the same.
- **E2E flake: `appReady` no longer rises before the first settings load.** `bootApp()` does not wait for settings, so on a slow link the late settings reply re-applied the saved skin over a value the test had just set (the same family as the ADR-45 race). `main.js` now raises `appReady` after boot **and** the first `core/settings.js` `load()` (`firstLoad()`), waiting for settings at most 5 s so it can never hang. The screen itself is not delayed.
- The sidebar header's `+` menu no longer covers the sort control below it; it opens beside the sidebar.
- Status-bar chips use tabular figures again (a `font` shorthand had reset them, so a CPU 25 % → 100 % change shifted the chips next to it); the phone settings header text is 16px from the right edge (was 4px); the agent table's number column is right-aligned; settings labels and controls share a vertical centre (offsets of +2, +5 and +21px are gone).
- The agent mark in the collapsed session bar sits exactly in the middle of its status ring; the expanded row's right margin leaked into the collapsed cell and pushed it 3 px left.
- **A tool or doc output that merely prints a prompt phrase** (`Enter to select · ↑/↓ to navigate`, `Do you want to proceed?`, Codex `unanswered)`) no longer raises a false `waiting`/choice request: the PTY detector now confirms the current tmux screen (last 14 lines, no working marker after it) first, and the screen check honors Codex's question footer.
- **Inline approval buttons no longer include numbered lists printed before the prompt** (earlier tool output, a six-step plan); only the last run of numbers at or below the prompt line, or directly above a footer-type choice line, is offered.
- **A rejected or failed Claude Code question no longer leaves a 「choice」 wait in the sidebar for up to 2 minutes** when the model goes on to call another tool: the `PostToolUseFailure` hook resolves the wait.
- Server messages that people read (approval and sharing errors, `fsh migrate-auth`, socket rejections, notifications, blocked-queue reasons) now follow `VT_LANG=en` instead of always being Korean. Korean output is unchanged.
- English help (`agent-detect`, `webui`, `tunnel`, `permissions`, `profiles`, `terminal`) matches the Korean help again; the Korean `webui` help describes the single 「Sharing and permissions…」 row-menu item that the app actually has.

### Removed
- `fsh profile token set --from-clauth` and the clauth token import. Get a one-year token with `claude setup-token` and paste it into `fsh profile token set <profile>` (hidden prompt, or `--stdin`); a token is never accepted as a command-line argument.

### Security
- **Hotswap independent review fixes.** Creating a session with an account no longer rewrites more than the usage statusLine wrapper in the profile's `settings.json` (it used to run the whole settings sync, which also copied global hooks and MCP definitions with their keys into the profile on every session); the rest still follows only `fsh profile sync-settings`. `AGENTS.md` contract 16 now states this exception (FarShell's own profile folders only, global `~/.claude` read-only) and a failure is logged instead of swallowed. A session created with `profile` must be named `[A-Za-z0-9_-]` (tmux formats such as `#{session_id}` used to leave a marker-less orphan session carrying the account's environment). API-endpoint profiles can no longer set `SHELL`, `ZDOTDIR`, `PROMPT_COMMAND`, `*_PROXY`, `SSL_CERT_*`, `NODE_EXTRA_CA_CERTS`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, `SSH_AUTH_SOCK`, `GIT_*` (case-insensitive); a non-local `http://` endpoint is flagged in the review. The Codex app-server's reply must name its `codexHome` (a missing one used to pass the home check), and a new session of a Codex profile and the usage app-server now exclude each other per profile. Usage files are read with `O_NOFOLLOW` + `fstat` (regular, own, no group/other bits, folder 0700) and the wrapper closes a wider existing folder. Changing the default account writes an access-log line. Profile names refuse DEL, bidi controls, zero-width and separator characters. `docs/ref/agents.md` documents the same-UID limit: an agent in a session can read that session's token, and "agents cannot choose an account" is not an OS boundary.
- Changing the update switches needs a browser session plus password re-entry and is audited; agents, peers, the machine token and relayed calls are refused (`/api/update/*`).
- `AGENTS.md` contract 16: the server checks agent configuration files but never writes them.
- **OSC 52 clipboard writes from a plain (non-tmux) terminal are blocked by default.** Output from a terminal without tmux (a `cat`ed file, an ssh'd server) could silently replace the clipboard. tmux sessions (remote panes included) are unchanged — tmux already forwards only its own copies (`set-clipboard external`, measured on 3.7c). New per-device setting `terminal.osc52Untrusted` (Settings › Terminal) allows it again; the block shows one warning toast per session. Requests over 1 MiB are ignored in all cases, and the copy toast now previews the first 40 characters and the length. The guide and `docs/ref/terminal.md` / `voice.md` no longer claim that a program inside tmux can send OSC 52.

---

## [2.10.1] — 2026-11-10

### Added
- **Menu size setting** (Settings › Appearance (모양) › Menu size (메뉴 크기): small / normal / large, desktop only, `ui.side.scale`). It scales the activity bar and collapsed strip (44 / 48 / 52), the collapsed session cells (36 / 40 / 44), the session row text and line heights by one step, and the default sidebar width (320 / 360 / 392). A sidebar width you set by dragging is never overridden; changing the size refits each terminal once.
- **「Clear cache」 and 「Log out」 in the FarShell menu** (and the command palette: `app.clear-cache`, `session.logout`). Clear cache unregisters the service worker, empties Cache Storage, re-fetches the app files and reloads; your `ui.*` settings stay, and push notifications are re-subscribed if they were on. Log out ends only this browser's web login (`POST /api/auth/logout`); the registered device is kept.
- **`fsh tmux extkeys on|off|status`**: a trial switch for tmux extended keys (Shift+Enter and friends). It edits only the marked block in `~/.config/vt/tmux.local.conf` (idempotent, your other lines are kept) and reloads. The default stays off. Trial checklist in `docs/ref/terminal.md`.
- **Remote pane proxy watchdog.** The proxy sends the browser an app `ping` every 15 s and closes a pane that has been silent for 45 s or whose send blocks for over 2 s; the upstream host link uses protocol ping/pong (15 s interval, 15 s deadline). The host-switch relay gets the same upstream check.
- `scripts/lock_python.sh` (regenerates the hash locks; needs `uv`) and `scripts/check_python_lock.py` (CI check that requirements and locks agree).

### Changed
- **Collapsed session bar redesign.** The 48px strip now shows each session as the agent mark inside a 2px state ring (both in the state colour; the ring shape — dotted idle, dashed waiting, rotating working, solid done — carries the state), with 「not seen yet」 as a small dot, a count badge for working internal sub-agents, and delegation children indented under their parent with a branch line.
- **Collapsed order matches expanded.** The collapsed strip uses the expanded rail's tree order (Needs attention (개입 필요) first, then your sort / manual order / split groups, children under their parents) instead of always sorting by name, and its first icon lines up with the expanded first row.
- **Subagents with the same name are told apart.** They are numbered by start time (`general-purpose #1`, `#2`) with the first 4 characters of the id, and the 「Finished subagents N」 fold button carries a check icon and the done color.
- **A session made by another Mac says which one** (「Made on m5-studio」) instead of 「Made on another Mac」. The server records the verified grant label in the tmux option `@fsh_origin_host` and returns it as `originHost`; sessions without a record and older servers keep the old wording.
- The voice install no longer installs `pyobjc-framework-Cocoa` separately; it is part of `requirements-voice.txt` and the lock.
- Already downloaded voice models are reused when their hashes match (no re-download). Custom `custom:` models are not pinned.

### Fixed
- The viewer's top-bar buttons, the encoding picker and the Markdown 「Copy address」 button no longer render with the old near-black background in the new design.
- A quiet remote-host pane no longer drops and reconnects every 45 s.
- A native subagent that never appeared in the parent's Stop-hook `background_tasks` list is no longer marked done just because it is absent; completion now comes from `subagent_stop`/`stop_failure` or from a listed row disappearing. A one-time per-session warning (id prefixes and counts only) is logged when the list and the rows disagree.

### Security
- **The app document is served with a Content-Security-Policy that includes `script-src 'self'`** (`server/security_headers.py` `APP_CSP`). Inline scripts, `on*=` handlers, `eval`, off-origin scripts and Blob modules are blocked; the theme boot, the `?e2e=1` loader and the voice AudioWorklet moved to static files and the login, upload and onboarding handlers became listeners / `data-action`. The `window.uploadFile` bridge is gone. Remote relay responses keep their own policy.
- **Python dependencies are hash-locked** (`locks/core.txt`, `voice.txt`, `dev.txt`). `install.sh`, CI and `fsh update` install only with `pip install --require-hashes`, so a changed or tampered upstream file stops the install.
- **Voice models are pinned** to a Hugging Face commit and per-file SHA-256 (`server/stt_engines/model_pins.json`, 4 catalog models). Hashes are checked after download and again right before a model loads; a mismatching file is deleted and reported.
- Tests: an e2e regression test opens the viewers, worklet, service worker and a port-preview iframe and fails on any CSP violation.

---

## [2.10.0] — 2026-11-10

### Added
- **Phone file editing keys.** While editing a file on a phone the bottom tabs hide and a small key row sits on top of the soft keyboard: Tab, ←, →, ↑, ↓, Esc and 「Save」. It follows the keyboard, so 「Save」 and the line you are typing on stay visible; stopping the edit brings the tabs back.
- **Keybar modifier hint.** On a phone the keybar says what an armed modifier will do next to Shift: 「Ctrl next key only」 after one tap, 「Ctrl locked」 after two. The keys do not move when it appears.
- **Six-box code entry** on the login OTP step: one digit per box, moves on as you type, Backspace goes back, and pasting or autofilling the six digits fills every box. Errors and limits are unchanged.
- **Exposing a dangerous port from the web asks you to type the port number** (mock P06-d). When the server refuses an exposure with `dangerous_port` (Chrome DevTools 9222, Node inspector 9229, Docker API 2375/2376, ngrok 4040–4043, cloudflared 20241–20245, FarShell's own proxy range — still decided only by `port_share_store.danger_reason`), the ports panel shows the reason and enables Expose (공개) only after the exact port number is typed (paste works; focus starts on Cancel (취소); Esc cancels). Only then does it resend with `force_danger: true`. The CLI's `--force` is unchanged.
- **`windows` and `vscode` skins get square controls**: `--radius-xs`/`--radius-sm` and the tab corner `--trad` are 2px in those two skins; menus, dialogs, cards and window corners keep their radius.
- **Reorder and hide activity-bar icons.** Settings › Status bar · activity bar (상태 막대 · 활동 막대) has a new Activity bar order (활동 막대 순서) column (mock O05): drag or use ↑↓ to reorder the activities and the bottom buttons (MCP, mic, settings), and the eye button hides an activity from the bar. Sessions (세션) stays first and cannot be hidden; the bottom buttons can only be reordered. A hidden activity still opens from the palette and shows in the sidebar as before. Saved per device (`ui.activity.layout`); the settings section was renamed from "Status bar" (상태 막대).
- **The MCP · Skills · Plugins (MCP · 스킬 · 플러그인) window is laid out like the rest of the redesign** (mock P09-b): a top bar with the target, host and session, a left navigation with icons and counts, a sticky filter bar, 56px rows with the name, kind tag and source path, and a footer bar. Same window size, same features; the legacy detailed view is unchanged.
- **Focus mode preview** in Settings › Appearance (모양) (mock O04-B): a small sketch under the skin preview shows the edge bands and the 「개입 1」 pill and follows Show bars at screen edges (가장자리에 막대 띄우기), Needs-you pill (개입 표시) and Edge reveal delay (가장자리 반응 시간).
- **Collapse Running (실행 중) and grouped views in the session sidebar**, remembered per device (`rail.view`). Rows created elsewhere now say so on line 3 next to the icon — Created on another Mac (다른 맥에서 만듦) or Created directly (직접 만듦) (mock D02).
- **Pin a tool to the right** (redesign phase 9). The 「오른쪽에 고정」 button in a tool panel's header pins that tool (Changes (변경), Queue (큐), Files (파일) …) as a second, 300px sidebar on the right, and the left sidebar goes back to Sessions — the session list and the tool side by side. At 1280px and wider it takes room beside the panes; between 720 and 1279px it floats over them as a drawer so pane sizes do not change; focus mode hides it. The pinned tool's activity icon gets a small accent dot, pin and unpin move the panel instead of reopening it (scroll and state survive), closing the panel unpins it, and each change refits every pane once. Saved per device (`ui.side.pinned`).
- **Desktop focus mode** (redesign phase 7). `Cmd+.` (`Alt+Shift+.` elsewhere, matched on the physical key; rebindable), a title-bar button, the FarShell menu and the palette hide the activity bar, sidebar, title bar and status bar so the panes reach the window edges. Only the space the bars reserve goes to zero, so each visible pane refits once — one WS `resize` on the way in and one on the way out (measured in e2e); the bars keep their size and fade with transform and opacity. Resting the pointer on the left, top or bottom 8px edge (instant / 250ms / 500ms) floats that bar over the panes without resizing them (zero `resize`; the left one dims the panes and closes on a session pick or `Esc`), and hidden bars are `inert`. A pill at the top right shows the longest-waiting session with its kind and jumps to it, next to "⌘. End"; an entry hint shows the first three times; tablets without hover get an exit button. Settings → Appearance → Focus mode holds the switch and three options (this device). The on/off state is not saved: a reload starts with the bars. Desktop and phone focus mode now share one switch (`layout/focus.js`), one `focus.toggle` and one pill, and crossing 720px in window width ends focus mode in either direction. **Known overlap:** outside the Mac the default `Alt+Shift+.` is the same key as readline/emacs `M->` (end of history/buffer), so the app takes it before the shell does; rebind Focus mode (집중 모드) in Settings › Keymap if you use it.
- **Phone focus mode and a visible mic on phones** (redesign phase 8). The phone had no visible mic (the activity bar is hidden under 720px); the mic now floats as a 56px button at the bottom right of the Terminal tab, 16px above the bottom tabs or the open keybar, with the same recording state and setup dot. A focus button in the Terminal tab's top bar hides the top bar and bottom tabs and keeps the terminal and keybar (shown even if closed); the mic becomes the first keybar key. A pill at the top right shows a waiting session (tap to open it) and an exit button; pulling down from the top 24px edge past 64px also exits, as does leaving the Terminal tab. There is no two-finger gesture (it would clash with pinch zoom). It shares the `focus.toggle` action and `html.vt-focus` class with desktop focus mode. The automatic focus for a short visible height (landscape + keyboard) is unchanged.
- **Edit and save files from the viewer (files-overhaul step 8).** 「Edit」 in the viewer's top bar edits the open file in place; ⌘S / Ctrl+S or 「Save」 saves it (no autosave). The first save asks for the **web login password** again (elevation, kept 15 minutes) — saving is the first write path over the public tunnel, so a machine token, an agent or a cross-site page cannot do it. Text files up to 2 MB that are fully loaded, with a known encoding and one kind of line ending; the file's encoding, BOM and line endings are kept. The server writes a temp file next to the original, `fsync`s and renames it under a per-file lock, so two saves of the same version never both win, and a retry after a timeout (`save_id`) never writes twice. If the file changed elsewhere first, a conflict banner offers 「Compare」, 「Reload」 and 「Overwrite with mine」. Unsaved edits survive closing the viewer and come back when the file is reopened. On a phone the edit bar stays at the top so 「Save」 is visible above the keyboard.
- **New file, rename and Move to Trash** in the file tree's row menu and the viewer's top bar. Nothing is ever overwritten by name, and delete only **moves the file to the OS trash** (macOS: the Finder path, so 「Put Back」 works; Linux: the freedesktop trash) — if no trash can be used, nothing is deleted. Writes are limited to this computer (not to a remote host), to the new write boundary `VT_WRITE_ROOTS` (default: the browse boundary; `off` turns writing off), and never inside execution-config folders (`.github`, `.vscode`, `.husky`, …) or a `.git` file. API: `PUT /api/fs/file`, `POST /api/fs/new`, `/api/fs/rename`, `/api/fs/delete` ([API.md](./API.md)). Every write is recorded in the audit log (path hash and size only).
- **Folders: new folder, rename and Move to Trash.** A folder row's menu in the file tree gains 「New folder here…」, 「Rename…」 and 「Move to Trash…」 (confirm: Move to Trash (휴지통으로 이동) / Move to Trash, focus on Cancel). A folder moves to the OS trash with its contents and is never deleted; if no trash can be used nothing happens. Same rules as files (password elevation, human browser session, audit, per-name lock, this computer only) plus: a browse/write root itself, execution-config folders (`.github`, `.vscode`, …) and anything inside them, symlinked folders, mount points and moving a folder into itself are refused, and a rename never replaces an existing name — not even an empty folder created at the last moment (`RENAME_EXCL`). API: `POST /api/fs/mkdir`, and `kind: "dir"` on `/api/fs/rename` and `/api/fs/delete` ([API.md](./API.md)); a request without `kind: "dir"` still refuses folders.
- **Closing a file with unsaved edits asks 「저장 / 버리기 / 취소」 (Save / Discard / Cancel).** Closing the viewer (×, Esc, the backdrop, the phone's back button), opening another file in it, or closing its pane now asks first; Esc and the default focus are Cancel, and Save closes only after the save succeeds. Moving the viewer to another surface still keeps the edits and resumes them, and leaving the page still triggers the browser's prompt.
- **Changed-line marks while editing.** In edit mode the gutter marks added (green bar), modified (dashed blue bar) and deleted lines (red wedge) relative to the version that was loaded or last saved.
- **Search inside files.** Type `?` in the palette (`? groupByZone`) or press `Cmd+Shift+F` (Mac) / `Ctrl+Shift+G` for the new 「Search contents」 side of the sidebar's Files activity. Results are grouped by file with the match highlighted; Enter opens the file at that line (on the host you are viewing), `Cmd+Enter` in a new pane, `⌥Enter` moves a palette search to the sidebar. Options: match case `⌥C`, whole word `⌥W`, regex `⌥R` (plain text by default), include and exclude globs. The palette searches the current session's repository, the sidebar the tree's current folder; a wide palette previews the lines around the selected match. Progress shows the elapsed time with 「Cancel」; limits, the deadline, regex errors and an unavailable search are each explained on the progress row. Works on other hosts through the host switch.
- `GET /api/fs/grep`: one engine — a `scan_worker` child process lists candidates with `git ls-files --cached --others --exclude-standard` in a work tree (`.gitignore` respected) or the filename-search walk outside one, drops deny-listed names, deny/hidden/excluded folders and risky mounts **before reading**, and reads the rest with `O_NOFOLLOW` (symlinks never followed, binaries skipped). Limits: 10 s deadline with partial results, 200 MB read, 2 MB per file, 500 result lines, 1 MB output. Regex mode is bounded by the process deadline and refuses patterns that match empty text; errors name the character. One search per client (a new one cancels the old, a dropped connection kills the process), two overall (503 `grep_busy`); if the process can't start the answer is 503, never an in-process search. Result files are re-checked against the boundary before they are returned. A new `grep` thread pool keeps searches off the `fs` pool. Measurements: `docs/ref/session-view-measurements.md` §7.6.
- **File viewer previews** (files overhaul step 7). Markdown opens rendered with a 「렌더 | 원문」 switch (raw HTML shows as text, only http/https/mailto links — opened in a new tab with `noopener noreferrer` — relative images from the document's folder, external images replaced by a placeholder), CSV/TSV as a table (up to 1 MB, only visible rows drawn), SVG as a picture only (`<img>` plus a sandbox CSP — its scripts never run), video (mp4, webm) and audio (mp3, m4a, wav) in the browser's player with byte ranges, and PDF as download only. Markdown uses `marked` 18.1.2 and `DOMPurify` 3.4.17 in a lazy chunk (about 32 KB gzip) fetched the first time a markdown file is rendered; the initial page payload grows by under 1 KB.
- **Download a browsed file** from the tree's row menu, the viewer header (also on the phone), the pane viewer and the binary/PDF screens. `GET /api/fs/download?path&rev` (authenticated, no ticket) sends it as an attachment and refuses with 409 if the file changed since you looked at it; the size limit is `VT_MAX_UPLOAD_MB`. Progress shows from 1 MB; files over 64 MB go to the browser's own download. Only files on this computer — on a remote host the buttons are dimmed with the reason.
- `/api/fs/raw` now also serves SVG (always with `Content-Security-Policy: sandbox; default-src 'none'; …`) and mp4/webm/mp3/m4a/wav (extension and magic bytes must agree), answers `Range` (206, suffix ranges, 416, `If-Range`) and streams from the checked file descriptor instead of reading the whole file into memory, cutting the transfer if the file changes mid-send. `/api/fs/file` reports `media` for video and audio.
- `/api/fs/tree` pages: the whole folder is sorted (up to 50,000 entries) before a page of `limit` (≤1000) is cut, with `after=` cursors, `total`, `next`, `capped` and a file `mtime`. Before, it cut the first 1000 entries in disk order and then sorted them, so which 1000 you saw was arbitrary and the rest were unreachable. Old clients get the same first page.
- `/ws-fs-watch` has a `tree` subscription: one recursive watch on a tree root whose notices list the changed folders (relative, at most 200, else `overflow`). Hidden folders and deny-listed names are never listed.
- **Downloads can be cancelled and queue at three.** The download progress card (and a new 「Waiting」 card) has 「Cancel」; at most three downloads run at once and the rest start in order. Cancelling aborts the request and saves nothing; the server stops reading and closes the file when the connection drops.
- **Image preview: Fit / 100%.** Images and SVGs get a 「Fit | 100%」 switch with the current scale; at 100% the picture scrolls, and ⌘/Ctrl + wheel or a pinch zooms from 10% to 800%. SVG is still drawn only through `<img>` with the sandbox CSP.
- **Content search: real progress and stale results.** A search that runs longer than 400 ms shows files read / candidate files with a filling bar (`GET /api/fs/grep/progress`, relayed to other hosts); older servers keep the elapsed time. In the sidebar, a file change inside the searched folder after the results arrived shows 「Results are out of date · Search again」.

### Changed
- **Phone settings pages** follow the 「정돈」 mock: a one-line header with a back button, 56px rows with switches, selects and numbers to the right of the label (wrapping below only when the label would get too narrow), and switch-style toggles.
- **Big diffs open quickly and highlight.js is gone** (files overhaul phase 9). The diff in Changes (변경) and in a commit's file draws only the rows on screen instead of one DOM row per line: a 5,000-line diff paints in 32 ms instead of 184 ms (119 ms instead of 852 ms on a 4x-throttled phone profile) with about 750 DOM nodes instead of 30,000. Rows look the same (one line-number column, colour only on +/− and changed words), and clicking a line still opens Instruct on this line… (이 줄에 지시…) for the prompt queue. Diffs of up to 400 rows are still drawn whole so the browser's find covers them. Context lines are now highlighted by the same CodeMirror language packs as the file view, so a file and its diff use the same colours; `frontend/vendor/highlight.min.js` (127 KB) was removed and dropped from the service worker's precache (cache key `vt-static-v11`). Leftover CSS of the old modal viewer and folder tree was removed. Measurements: `docs/ref/session-view-measurements.md` §7.7.
- **The 「작업대」 redesign is complete** (phases 1–9). The desktop is now an activity bar and one shared-width sidebar on the left (sessions or a tool), an optional pinned tool on the right, a 36px title bar and a 24px status bar; the panes keep their size when you switch activities, drag widths or enter focus mode. The default skin `farshell` moved to a blue accent with amber kept for `waiting`, the tool panels, overlays, session rows and the phone layout were redrawn to the same mock, and DESIGN.md §0 now states structural principles (frame first, active = a 2px accent line) while keeping the old prohibitions (no emoji, no icon in a coloured box, no glow, blur only on an OS-mimicking title bar, one moving thing per screen).
- **Settings window redrawn to the redesign mock** (redesign phase 9). 1240×788 raised window with a 44px head, a 220px nav (32px items, the current one on the selection tint), left-aligned content with 22px titles and 12px group heads, scope tags as outlined labels, and a 300px preview column; the status-bar zones sit side by side and the device table uses 48px rows.
- **App icon, PWA colours and the port access pages follow the new palette** (redesign phase 9). The icon is the terminal mark in the accent blue on the near-black chrome (was a purple tile), the tab favicon's state badges use the phase-3 status colours, `manifest.json` uses `#121316`/`#17181b`, and the port app's access-code and device-only pages drop the old amber/green.
- **Removed the hidden legacy rail and the right usage rail** (redesign phase 9). The 48px icon rail, its settings flyout and the 2.0 right usage rail stayed in the page as hidden markup; they are gone, together with the once-a-minute `/api/usage` poll that only painted a badge nobody could see. The earphone media key and the guide stay in the palette. The initial download (app.js + core.js) shrank from 349,789 to about 335,700 bytes: the tooltip, the resize caption and the voice target pin now load when first used.
- **Phone layout redrawn to the redesign mock** (redesign phase 8, compact under 720px). Top bar and bottom tabs are 52px (20px icons, a 2px accent line on the active tab, only the waiting count badge is amber). Session cards are two lines and 64px (state · agent · name · elapsed / keyword · location · changes · glyphs); the Needs attention (개입 필요) card has an amber border and left strip, the question in terminal colors and 44px answer buttons with the number drawn apart. The Sessions tab gets a top row with conversation archive and new-session buttons. Sheets have a 16px top radius, a handle and 44px items; rename uses a 44px, 16px-text input. The keybar is 90px (keys 44×36, gap 6), Ctrl next-key outlined and locked filled. The login card sits 112px from the top on a phone instead of in the middle, so the keyboard no longer covers the password field. Row behaviour (inline answers, long press 500ms/8px, view editing) is unchanged.
- **Overlays redrawn to the redesign mock** (redesign phase 6). Error and warning toasts are 340px cards with an icon, a muted second line, up to two action buttons and a close button (`showToast(msg, type, { detail, actions })`); the status-bar message is a tinted chip. The voice panel is 440px beside the mic with 24 level bars, a partial-transcript box, the target picker and a server-state dot; Input (입력) is its only filled button and Stop recording (녹음 종료) is outlined in red. The agent access request and pair approval windows fill no button — Deny (거부) left with default focus, 「한 번만 · 이 세션 동안 · 나중에」 right — keep the 400ms input guard, show the agent's reason in a box and pin the decision row to the bottom; a dangerous confirm focuses Cancel (취소) instead of filling it, and the password check gets a lock. **Session previews show the session's screen in terminal colors**: the palette's `@` (and default list with sessions) opens a right-hand preview, and the empty-pane picker's cards show the last 6 lines, refreshed every 3s. The text comes from `GET /api/tmux/preview` and is drawn as text with token classes only. **Task history (작업 기록) and the subagent record are one window**: the session on the left, the selected internal subagent's or delegated session's record on the right with a kind filter; View report (보고 보기) now opens the parent's record with that child selected (it was an alert), and the separate 「서브에이전트 기록」/Inside the agent (에이전트 내부) windows are gone. Also restyled: worktree, sharing, conversation archive and file-viewer windows, the session-list settings sheet (now beside the sidebar), connected screens (a popover above the status-bar chip), onboarding, the disconnect overlay (no blur), the server-unreachable banner (a tinted strip under the title bar), tooltips and the terminal search bar.
- **Tool panels redrawn to one layout** (redesign phase 5). Changes · Queue (큐) · Attachments (첨부) · Snippets (스니펫) · Ports (포트) · Usage (사용량) · System (시스템) share a 40px head (title plus context — `저장소 / 브랜치`, `N건 대기`, used / limit, tunnels exposed), 28px section heads with counts, 36px rows (48–52 for two lines) whose actions appear on hover, and the sidebar's background instead of a black body. **Changes**: the branch, upstream, ↑↓ and +/− sit on the first line, the commit box (⌘/Ctrl+Enter) is above the lists, rows show a status letter, file name and folder with the state word, and hover gives 「view」 and stage/unstage; section heads add **stage all / unstage all**; commit rows show hash · subject · age (one ref tag plus 「+N」). A file's diff has one line-number column, line text in the normal text colour with green/red only on the +/− sign and the **changed words**, a hover hint Instruct on this line…, a target-session choice in the instruction box and a footer counting the instructions queued from it. Commit details show subject, author · time · parents, body and the changed files. **Queue**: target and Add (추가) ⌘↵ on one line, the auto-send state next to Run now (지금 실행), items as lines (number · target or Auto → (자동 →) · state tag) instead of cards. **Attachments**: All (전체) / Shared (공유 중) / Expiring soon (만료 임박) counts, the usage bar under them, two-line rows with type icons and 「N일 후 자동 삭제」, select mode in place of the filter row, and a Issued links (발급된 링크) section (copy · cancel). **Snippets**: compact two-line rows with play · split · edit · delete on hover; editing is a sub-screen with a Send mode (전송 방식) choice (끝에 Enter / 입력만); delete asks in a dialog. **Ports**: tunnel cards first (status dot and words: exposed · paused · broken), columns Ports · Process (프로세스) · Up (가동) · Memory (메모리) (PID and CPU come back when the panel is wider), 「노출 중 · mode」 under exposed processes, and icon actions. **Usage** and **System**: 8px cards, values turn amber from 75%, Running (실행 중) / 활성 / 재인증 필요 as word tags. Empty states say what to do next. The MCP window gets the dialog surface and a 48px head; its contents are unchanged.
- **In-terminal search moved to `Alt+Shift+F` on every platform** (Mac: `⌥⇧F`, was `⌘⇧F`), because `⌘⇧F` now searches file contents. A binding you set yourself is kept and wins over the new default; the first `⌘⇧F` on a Mac says where in-terminal search went. **Known overlap:** on a Mac with `terminal.optionMode` = `meta` (the default), `⌥⇧F` is also `M-F` (forward word in readline/emacs), and Find in terminal (터미널 내 검색) takes it first; rebind it in Settings › Keymap if you need `M-F`.
- **New default palette and design tokens** (redesign phase 3). The default skin `farshell` now uses a blue accent (`#7aa2ff`) on a lifted near-black (panes `#121316`, chrome `#17181b`); amber is kept only for the `waiting` state (`#f2b350`), and `done` is sky blue (`#5fb8f0`) so a finished session's dot no longer looks like the selection. Its terminal palette changed to match. All 9 skins gain a floating-surface background (menus, dialogs), terminal colors for previews outside xterm (taken from each skin's own terminal palette), title/status/activity bar colors (VS Code gets its blue status bar, macOS a translucent title bar) and a scrim; menus in `farshell` use the floating surface. The type scale is now 11/12/13/15/18/22/28 (existing size names moved to the nearest step, so most UI text is 0.5px smaller) and corners are 4/6/8 (controls 6, menus and dialogs 8). Status colors that equalled the accent (`done` in macOS, Linear and Vercel) now differ from it, and a few terminal ANSI colors under the contrast bar were adjusted (macOS, Catppuccin and VS Code bright black; Windows bright magenta; Notepad yellow and cyan). `scripts/check_contrast.py` and the token tests now also check the floating surface, the status bar, terminal colors, tinted rows and that `done` differs from the accent.
- **The Files (파일) tree is rebuilt for big folders and stays still when files change** (files overhaul phase 5). It now draws only the rows on screen (a 5,000-entry folder keeps about 30 rows in the DOM), shows folders a page of 1000 at a time with 「더 불러오기」 instead of silently stopping at the first 1000, and watches its root once: a change re-reads only the folder that changed (one request) instead of every expanded folder (101 requests with 100 open; 656 ms of redraw on a throttled phone profile, now about 4 ms). Changed files get a blue dot and their folders a ring until you open them. Keyboard navigation (↑↓ ←→ Home End, Enter, ⌥Enter to insert the path, ⇧F10 for the row menu, typing jumps to a name, `/` filters), a name filter (`rail`, `*.tsx`), a host label, and a row menu (open · insert path · copy path · share link · refresh). Row height is 28px, 22px with Settings → Appearance (모양) → Compact file tree (파일 트리 촘촘하게), 44px on a phone, where a long press opens the menu as a sheet. Measurements: `docs/ref/session-view-measurements.md` §7.5.
- **New session rows in the desktop sidebar** (redesign phase 4). Each row has a state-icon column and up to four lines: agent · name · delegation toggle · elapsed time (moved up from line 3) · ⋯ (shown on hover); WT · directory · branch with its icon · `+add` in green and `−del` in red; state keyword · tool · badge · internal-subagent chip · share · origin; other screens. The row you are looking at gets a blue tint and a 2px blue bar, a waiting row an amber tint and bar, and secondary text on both tints steps up a level; idle and not-open rows dim their name by text step, not opacity. **A waiting row open in this tab has inline answer buttons** (「1 · 예」 「3 · 아니오」 … and Go to terminal (터미널로)), the same ones and the same request as the phone. The **Sessions (세션)** activity shows the number of waiting sessions as an amber badge. The header is 36px with 「세션 N」 and history · settings · new session · collapse buttons; section heads are 28px, Needs attention gains an eye button to hide it, and grouped views get the same head with a pencil. Delegated children and internal subagents hang off a thin line under the parent's icon, each child saying Separate terminal (별도 터미널) or 「내부 · 작업 중」. Ended rows show their actions on hover. The collapsed 48px strip uses 40px cells with the agent mark in the corner, and its tooltip adds other screens and sharing. Phones keep the current look (their redesign is phase 8) but share the answer buttons, the internal-subagent chip and the 「다른 화면 N」 icon.
- **Phone: the bottom nav's Attachments tab is now Files.** It opens the file tree by default, with a Files | Attachments (파일 | 첨부) switch at the top to reach attachments; the tab remembers the last side (`ui.mobile.filesSegment`) and keeps the upload badge.
- **Desktop workbench: an activity bar and one sidebar** (redesign phase 1). The left rail and the right-hand dock become one sidebar beside a 48px activity bar: Sessions shows the rail as before, and Changes · Files · Queue · Attachments · Snippets · Ports · Usage · System show the panels the dock showed, unchanged. Manage MCP · skills (MCP · 스킬 관리), the mic and Settings (설정) sit at the bottom of the bar. **Every activity shares one width** (default 360px, 240–480, at most 40vw; 260 in the 720–1279px tier), so switching activities never resizes the terminals. Clicking the current activity or ⌘B (Alt+Shift+B; now labelled Toggle sidebar (사이드바 토글)) collapses it — sessions to the 48px strip, tools to nothing. The dock tab strip, its collapse chevron and the right-hand dock space are gone; dragging an activity into a pane works as dragging a dock tab did. Width, activity and collapse are new device settings (`ui.side.*`); a device without them starts from its old dock width (or rail width) and rail collapse state, which are left untouched. The 720–1279px tier starts collapsed and pushes the panes when opened instead of overlaying them.
- **Desktop title bar and status bar** (redesign phase 2). The 28px menu bar at the top becomes a 36px **title bar** — the FarShell menu, the Mac this screen shows (a host switcher when you have paired Macs), the active pane's Repository (저장소) › Branch (브랜치) › Sessions, a centred search field that opens the palette (⌘K; 280px wide in the 720–1279px tier, where the path is hidden), and the keyboard toggle and window buttons on the right — and its chips move to a 24px **status bar** along the bottom. The agents chip (`개입 N · 작업 N · 완료 N`) is pinned at its left end and stays visible while a short message (copied, saved…) shows next to it; warnings still float as cards, now 16px above the status bar. Settings → 메뉴바 is now **상태 막대**: the agents chip is shown as pinned and can no longer be moved or turned off, the default left side reads E2E · 세이프모드 · Connected screens (연결된 화면), and a saved layout keeps your other choices (it is re-saved as generation 3). The FarShell menu's 「메뉴바 설정」 is now Status bar settings (상태 막대 설정). Phones are unchanged.

### Fixed
- **A failed save now says why next to Save failed (저장 실패)** (found on a real phone). The edit toolbar shows 「Save failed — <cause>」 mapped from the server's error code (not logged in in the browser, password re-check needed, path changed, file changed meanwhile, another write in progress, over 2 MB, disk full, not writable, …); an unknown code reads 「The server refused (code)」. The cause is the only part that gets an ellipsis on a 390px screen, and the full text is in the tooltip and `aria-label`. The server's Korean `reason` is never shown in the English UI.
- **No keyboard shortcut hint on touch screens.** The Files (파일) sidebar's Search contents (내용 검색) toggle no longer shows `Ctrl+Shift+G` on a phone or any coarse-pointer device.
- **Session card line 2 no longer cuts the branch to 「/m…」.** In the Fleet (phone) and sidebar rows the base rule `flex:1` on the branch and `flex:1 1 auto` on the directory split the free width, so the branch collapsed to zero width even when there was room. The branch now stays whole (ellipsis only past 60% of the line) and the directory shortens first; the diff counts are unchanged.
- **File tree, markdown and raw-text bodies are the pane surface, not black.** `.vt-vw-body` and the editor gutter used `--crust` (`#000` in the `farshell` skin); they now use `--color-bg-0`. Dock panel bodies keep `bg-1`.
- **File and folder writes: second round of review follow-ups.** A write path ending in `/` or containing a `.` or empty component is now refused: `lstat("x/link/")` follows the link while the path itself drops the trailing `/`, so renaming or trashing `.../link/` acted on the link's **target**. Renaming or trashing a folder that is a browse/write root, an ancestor of one, the FarShell install folder, the state folder (`~/.vt`) or an ancestor of those is refused by device and inode, not only by spelling (a case or normalisation variant such as `~/GitHub/work` on a case-insensitive disk no longer slips past a root `~/GitHub/Work/c`). A folder with another file system mounted anywhere inside it (bind mount, disk image) is not moved to the trash. New folders, new files, saves and renames can no longer assemble a bare git repository layout (`HEAD` + `objects/` + `refs/`, whose `config` runs commands when someone runs git there), and nothing is written directly inside a folder that already has that layout.
- **File writes: review follow-ups on save, rename and trash.** A macOS trash helper that hit its deadline after moving the file now reports `trash_mismatch` instead of "not deleted". The Linux trash percent-encodes the path's bytes in `.trashinfo` (non-UTF-8 names no longer fail), shortens names so `<name>.trashinfo` fits in 255 bytes, and turns any error before the move (name too long, permission) into 409 `trash_unavailable` instead of 500. Cleanup after a failed save, new file or rename unlinks a name only while it is still the inode the server created. Rename re-checks both ends through the folder fd right before `rename` (an overwrite target swapped for a symlink is 409 `changed`), and a case-only rename compares the folders' device and inode. The write deny list compares names after removing default-ignorable code points, NFD and casefold (HFS+ treats `.g<U+200C>it` as `.git`), refuses a name that is the same inode as `.git` or a hook config in the same folder, and now also covers `.storybook/`, `.npmrc`, `.pre-commit-config.yaml` and `lefthook.yml` (with variants). The per-name save lock uses the same normalised name. Temp files left by a crash (`.fsh-<uuid>.tmp`, mode 0600, older than 15 minutes, yours) are removed by the next save in that folder. In the editor, leaving edit mode during a conflict whose disk text could not be fetched keeps the last known text instead of emptying the editor. Server tests can no longer move files to the real Trash: `conftest.py` defaults to no trash and fails any call to the macOS helper.
- **A commit's details showed its parent hash as the title.** `/api/git/show` split the commit fields one place short, so the subject was the parent hashes and the body began with the refs and the real subject. It now returns `subject`, `body` and `parents` correctly.
- **Previews and downloads (`/api/fs/raw`, `/api/fs/download`) can no longer leak file descriptors.** A `Range` with a non-ASCII digit (`bytes=²-`) or a number of thousands of digits made the server answer 500 and leave the opened file open, and a client that disconnected while the headers were being sent left it open too — repeated, the server ran out of descriptors. Range numbers are now ASCII digits (huge ones mean "larger than any file"), anything that fails after the open closes the file, and the reply closes it however the connection ends. The unused `HEAD` branch of `/api/fs/raw` was removed (only `GET` is routed).
- **File content search no longer walks folders it is meant to skip, reads through folder symlinks, or piles up matches.** Inside a repository, risky mounts, File Provider / iCloud folders and quarantined paths were removed only after `git ls-files` had listed them, so git itself walked them (a home folder that is a repo walked `~/Library`); they are now passed to git as exclude pathspecs. Files are opened one path component at a time without following symlinks, so a crafted index entry through a folder symlink can no longer read a file outside the root (the result was dropped, but the `dropped` count revealed whether the text existed there). A line keeps at most 20 matches, so a regex like `.` on a 2 MB line no longer collects millions of spans.
- **A CSV with a huge number of columns no longer freezes the tab.** Under the 1 MB cap a file of commas has hundreds of thousands of columns, and the table built that many cells for the header and every visible row. Over 512 columns or 100,000 rows the viewer now opens the source and says why.
- **The build now ships third-party licence notices.** Minifying dropped the `@license` comments of bundled libraries (marked, DOMPurify and others). `npm run build` writes `frontend/dist/THIRD_PARTY_NOTICES.md` with each bundled package's licence and its text (DOMPurify under Apache-2.0), and the release tarball includes it.
- **Dragging the rail or dock width no longer refits every terminal on every frame.** Their width resizers never raised the refit gate, so each pointer move refitted every visible terminal and sent a WS `resize` (SIGWINCH) per pane — measured 6 resizes for a 6-step drag. The sidebar resizer now defers fits until release (`window.vtSurfaceDrag`), so each pane gets at most one `resize`, and the width is saved once instead of on every move.

---

## [2.9.0] — 2026-11-09

### Fixed
- **tmux config changes in the repo now actually reach tmux.** The installer used to copy `config/vt-tmux.conf` to `~/.config/vt/tmux.conf` once, and that copy took precedence forever, so later changes (for example the 2.x resize fix) never applied. fsh now always uses the repo config (`VT_TMUX_CONF` still replaces it entirely); personal settings go in `~/.config/vt/tmux.local.conf`, read at the end of it. `fsh tmux reload` (also run by `install.sh` and `fsh sync`) moves the old copy aside — an untouched copy to `tmux.conf.bak-<date>`, an edited one to `tmux.conf.legacy` with a note to move your lines — and re-reads the config into a running tmux without closing sessions. `fsh doctor` gains a "tmux config" check. Settings you removed stay in a running tmux until its server restarts.
- **File viewer: a growing file no longer costs megabytes per change.** With more than 256 KB on screen, a refresh first checks the 8 KB before the loaded end; when the file only grew it reads just the new bytes and appends them (a tail view follows the new end), and auto-refresh of a view over 1 MB runs at most once a second. Before, every change re-read everything loaded (4 MB or more) — over a tunnel, a phone watching a build log downloaded continuously. Measurements: `docs/ref/session-view-measurements.md` §7.4.
- **File viewer: a refresh during opening no longer duplicates the end of the file.** The whole open (including the remaining ranges and a line jump's extra load) now runs before a refresh of the same viewer.
- **File viewer: `path:line` links with a huge line number no longer load up to the 64 MB cap.** A jump loads at most one more Show more (더 보기), and only when the line is likely inside it; otherwise a toast points to Show more and View end (끝부분 보기).
- **`/api/usage` answers 304 again while a usage window has a reset time.** Its ETag included `resets_in_sec`, which the server recomputes every request and which drops every second, so the ETag changed every second and the client re-downloaded the snapshot on every poll. The ETag now uses that value rounded down to the minute (the unit the UI shows); the response body still carries the exact seconds, and the ETag still changes when the displayed minute does.
- File viewer editors are destroyed when the overlay closes, shows another file or a viewer pane closes, instead of lingering (with their window listeners) until the next file was opened.

### Changed
- **The file viewer opens large files without freezing.** File contents now render with CodeMirror 6 (read-only), which draws only the visible lines; before, every line became DOM rows, so a 512 KB file froze the page for about 2.3 s on a throttled phone profile and an auto-refreshing file kept it frozen. Measurements: `docs/ref/session-view-measurements.md` §7. A refresh now changes only the lines that changed and keeps scroll and selection. Line numbers, syntax highlighting for the same languages, image and binary states, and the diff view are unchanged. On desktop, Ctrl/Cmd+F inside the file opens a search panel that covers the whole file. The editor is a lazy chunk (about 146 KB gzip, plus a small chunk per language) downloaded the first time a file is opened; the initial page payload does not change.
- **The file viewer reads files in ranges and shows more of them.** Files are fetched 1 MB at a time and shown from the first piece; up to 4 MB opens at once (it was the first 512 KB), and a bigger file gets Show more (더 보기) (next 4 MB, up to 64 MB) and View end (끝부분 보기) (the last 1 MB, line numbers counted from the end). A note says that find and go-to-line only cover the loaded part. A refresh (button or auto-refresh) asks the server whether the file changed and does nothing on 304; a file that keeps changing while it is read stops with a notice instead of looping. Files whose encoding is uncertain or whose line endings are mixed show the reason (read-only) and an encoding choice (CP949, EUC-KR, Shift_JIS, UTF-16, Latin-1, …). Clicking `path:line:col` in the terminal opens the file at that line, and a link in a remote pane opens the file on that pane's host. Measurements: `docs/ref/session-view-measurements.md` §7.2.
- On macOS, `fsh start` launches the server (and a tmux server it creates) through a small `FarShell.app` launcher, so macOS permission prompts say **FarShell** instead of `python3.14`, and an answer is remembered across restarts, releases and Python upgrades. The app is built once under `~/.vt/app` and rebuilt only when its source changes. `VT_MACOS_APP=0` keeps the old behaviour. An already running tmux server keeps its old permission owner until it is restarted.
- On macOS, automatic scans no longer walk into the locations macOS guards with a permission prompt (Desktop, Documents, Downloads, Pictures, Movies, Music, `~/Library`, `/Volumes`), so restarting the server no longer raises a burst of prompts. `VT_SCAN_INCLUDE_PROTECTED=1` puts them back; opening such a folder in the file tab still works.
- **Releases finish in minutes.** `python3 scripts/release.py X.Y.Z` releases the tip of `origin/dev` only when its CI already passed, builds the release commit in a temporary worktree (VERSION, README badges, CHANGELOG — nothing else), signs and verifies the tag, pushes `dev`, `master`, `release/X.Y` and the tag in one atomic push, and waits for the Release workflow. It no longer waits for a second full CI run on `master`.
- CI runs the server tests in parallel across the runner's cores (`pytest-xdist`, one file per worker). A tmux test that read a freshly created pane's path before tmux reported it now waits for the path first.
- CI skips pushes whose head commit is a release commit (its code is the already-tested parent), and cancels a running workflow when a newer push to the same branch arrives. The Release workflow now refuses a tag whose commit (or, for a release commit, its parent) has no successful CI run.

### Added
- `/api/fs/file` reads in **versions, ranges and encodings** (the file viewer uses them; see the viewer entry under Changed). Every reply carries `rev` (from the opened file's `fstat`) and an `ETag`; `If-None-Match` gets a 304 with no body, and `expected_rev` that no longer matches gets 409 `changed`. `offset`/`length` read up to 1MB per request, ending on a line end so multibyte characters are never split (`next_offset`, `eof`, `line_truncated` for a line longer than the window), and `tail=N` reads the end of a file. `encoding=auto|utf-8|utf-16le|utf-16be|cp949|euc-kr|shift_jis|latin-1`; `auto` recognises BOMs and BOM-less UTF-16 (no longer shown as binary) and reports `unknown` with a reason instead of guessing. Without the new parameters the reply keeps its old shape. Works through a remote host as well.
- `frontend/tests/perf/`: a file-viewer render benchmark (headless Chrome over the DevTools protocol, no new dependency; desktop and 4x CPU-throttled phone profiles, 10 runs each). It renders the current viewer code against generated files, diffs and trees served by a small fake server — no real code or paths, never the running server. Not part of CI. Baseline: `docs/ref/session-view-measurements.md` §7.
- `fsguard` gains the write-side building blocks for a future editor, still closed: `open_resolved_parent` returns `(parent dir fd, name)` opened one component at a time without following links, and `resolve_for_write` adds a write-only refusal of execution-config folders (`.github`, `.gitlab`, `.husky`, `.devcontainer`, `.vscode`, `.circleci`) on top of every read rule. There is no write API; `resolve_for_write` refuses everything until one exists.
- The Attachments (첨부) tab has a **pin** button on each row. A pinned file is kept out of the 30-day (`VT_FILES_TTL_DAYS`) and total-size cleanup. The store already honoured a `pin` flag, but nothing could set it; `POST /api/files/{id}/pin` now does.

### Fixed
- **Security:** a PIN share's one-time download cookie worked more than once. The server only checked it and asked the browser to delete it, so for 60 seconds the same value downloaded the file again, from several requests at once or from a copied cookie. The cookie is now checked and consumed in one step under the store lock; if the transfer fails the PIN is asked again. A `once` share is consumed in the same step, so concurrent requests no longer both get the file.
- **Security:** sharing a file from the Files (파일) tab (`/api/fs/share-import`) could copy a file from outside the browse root if a parent directory was swapped for a symlink between the boundary check and the open (`O_NOFOLLOW` only covers the last path component). The file is now opened one component at a time without following links (`fsguard.open_resolved`); a swap is refused with 400.
- The Files tab's "insert path into terminal" typed the path without shell quoting, so a file named like `a$(cmd).txt` in a cloned repository ran `cmd` when you pressed Enter. It now uses the same quoting as upload inserts.
- Resuming a PIN-protected share download works again. Since the download cookie became one-time, a browser or download manager that resumed a broken transfer got the PIN page instead of the rest of the file. The same browser can now resume with a range request until the cookie's original 60-second expiry; a plain request for the whole file still needs the PIN, and a one-time link still never sends the whole file twice.
- **Security:** revoking a device could be undone by that device's own request arriving at the same moment: the daily "last seen" update saved the device list it had read before the revoke, putting the device back (or dropping a device registered in between). Every change to the device list now re-reads it under one lock.
- **Security:** inserting a path into the terminal no longer accepts names with control characters. Quoting does not stop them: the terminal's line editor acts on characters such as Ctrl-U or a carriage return before the shell sees the quotes, so a file named with them could erase the quote and run a command without Enter being pressed. Such paths are now refused with a message, in the Files tab, upload insert, the Attachments (첨부) tab, `fsh files insert` and files received from a paired Mac. Files received from a paired Mac are also typed with shell quoting now, like local inserts.
- Uploads, share-link downloads and PIN checks no longer stall the whole server while the file store's lock is held (for example by `fsh files`): the store calls and the upload's disk copy run off the event loop.
- **Security:** a screen switched to another Mac (host switch) trusted that Mac's response headers. The relayed answer opens in **this** server's origin, yet the other Mac's `Content-Type` passed through (answering `text/html` or SVG ran script here), and its `Content-Security-Policy` / `X-Content-Type-Options` replaced this server's (`frame-ancestors *` allowed clickjacking, `report-uri` sent reports to its URL, `x` turned sniffing back on). This server now builds the relayed headers itself: always `nosniff`, its own `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'; sandbox` (the other Mac's is dropped), and an allowed `Content-Type` per route — JSON everywhere, the image types on `/api/fs/raw`, any type on attachment downloads with `attachment` forced and active types as `application/octet-stream`; anything else is served as `text/plain`. Only content length, validators and range headers are copied; `Cache-Control` is kept private. `If-Range` now travels with `Range`.
- **Security (internal):** `fsguard.open_resolved` refuses a path with a `..` component anywhere, not only at the end, and relative paths. Every caller already passed resolved paths, so nothing was reachable; the check makes it part of the contract.
- `API.md`: `/api/fs/file` refuses deny-listed paths (403) rather than masking them, `/api/fs/search` documents its `timeout` field, and the `fs_unavailable` 503 is described.

---

## [2.8.1] — 2026-11-05

### Fixed
- `fsh status` no longer shows the server watchdog as stopped in the first seconds after `fsh start` or `fsh restart`: it reports the watchdog as starting while its single-instance lock is held, even before the first state file is written.
- **A hung directory no longer takes the whole server down.** The repository scan used to hold its lock while `os.scandir` could block forever in `open()` on a network mount (seen with `~/OrbStack` when the browse root is the home folder); requests waited on that lock with no deadline, filled the default thread pool and every threaded API stopped answering for hours while the port stayed open. The scan now runs in a child process with a deadline, never enters network/virtual mounts (`VT_SCAN_INCLUDE_MOUNTS` to opt back in), quarantines a folder that hangs, and waiters get the previous list (or 503 `discovery_busy`) after 8 s.
- Blocking calls moved off the event loop: pane resolution on every agent hook, the status sweep's screen reads, CLI detection in the PTY output path, queue listing, tmux preview, open-on-Mac, and user-path checks in the file tab, git, snippets, share import and worktree routes. A static test forbids the known blocking calls in async handlers.
- WebSocket broadcasts send concurrently with a 2 s deadline per client and close a client that cannot keep up; `/ws-workspace` and `/ws-fs-watch` now send a ping every 15 s.
- The frontend puts deadlines on every request (the login gate shows a retry instead of spinning), polls without overlapping and backs off on failure, marks stale lists Updates delayed (갱신 지연), and reconnects a WebSocket that has been silent for 45 s.

### Added
- `server/resilience/`: named thread pools with admission caps and deadlines, `TimedLock`, a subprocess runner that never waits forever, mount detection, a path breaker, `SIGUSR1` stack dumps (`$VT_RUN_DIR/stacks.log`) and stack traces for work or locks that run too long.
- `GET /api/health/live` (open) and `GET /api/health/ready` (pools, stuck work, locks, mounts, quarantine). `fsh status` and `fsh doctor` use it instead of only checking the port.
- Server watchdog (`server_watchdog.py`, started by `fsh start`, `VT_SERVER_WATCHDOG=0` to disable): after 3 failed readiness checks it saves an incident bundle under `$VT_RUN_DIR/incidents/` and runs `fsh restart` (at most 3 times per hour). `fsh watchdog status|check|unquarantine|agent install`.

---

## [2.8.0] — 2026-11-05

### Changed
- CI and the release workflow now run the frontend on Node 22 (jsdom 30 needs Node 22.22 or newer); `package.json` `engines` says the same. Running the frontend tests needs Node 22+.
- Test tooling: `jsdom` 29 → 30. The one voice-panel test that broke put the mic button inside a hidden template, and jsdom 30 (like browsers) refuses `focus()` on an element that is not rendered; the test now un-hides the template. The vite 8 / jsdom 30 note in the Dependabot config is gone.
- Frontend build moved to **vite 8** (Rolldown/oxc). The extra whitespace-and-comment stripping pass over every output chunk is gone: identifiers must stay readable for the build-output tests, so the build now writes unminified chunks and the initial payload is 317,045 B (ceiling 358,400 B). Chunk boundaries are declared as Rolldown code-splitting groups (`includeDependenciesRecursively: false`, so a group only takes the modules the rules name). A dead `import './term/touch.js'` in `main.js` was removed (the module is only loaded on touch devices).
- The settings gear at the bottom of the right-hand dock strip is gone (Settings is in the FarShell menu, and `Mod+,`); the pending-approval count badge now sits on the FarShell menu button. Rail settings and menu bar settings no longer share the gear icon: rail settings uses a sliders icon, menu bar settings a top-panel icon.
- The view tab strip is gone: the top of the window is now just the menu bar (⌘K, the keyboard toggle and the macOS/Windows window decorations moved into it). Switching sessions and grouped views, naming a group and closing are done from the rail. Views themselves are unchanged — grouped layouts, a viewer pane attached to a session and the remembered closed groups work as before. The four key bindings for next/previous tab and moving a tab (`Mod+Shift+←/→`, `Mod+Alt+Shift+←/→`) are removed.
- Native subagent rows in the rail no longer show the tool they are running (e.g. `Bash`) on an extra line; it appeared and vanished with every call and made the list flicker. The record viewer still lists tool calls.
- The desktop rail's session row menu (⋯) no longer has 위로 이동 / 아래로 이동; reorder by dragging. The phone's row sheet keeps them (it cannot drag).
- The initial-bundle ceiling (`app.js` + `core.js`) went from 300 KiB to 350 KiB in CI, the release workflow and the build-output test; it exists to catch a vendor library leaking into the eager bundle. At the same time four boot-irrelevant modules (agent profiles, snippet helpers, the system panel, the number spinner) moved into lazy chunks, taking the payload from 307,191 B to 275,880 B. The `<select>` dropdown layer (`ui/select.js`) is now a lazy `select` chunk behind a small stub (`ui/select-lazy.js`) that loads it when a `<select>` first appears and during idle time after boot (payload 275,880 B -> 268,813 B); if the chunk fails to load, native selects keep working. The modal scaffold (`panels/panel.js`) and the confirm/prompt/alert dialogs (`core/dialog.js`) are a lazy `panel` chunk behind `core/dialog-lazy.js`; if that chunk cannot be fetched, the browser's own confirm/prompt/alert is used instead (payload 268,813 B -> 260,750 B). The upload engine (`term/upload.js`) and the usage-guide body are lazy chunks (`upload`, `panel`) behind small core stubs (`term/upload-lite.js` keeps drop detection, the window-level drop guard and the `window.vtUpload*` bridges; payload 260,750 B -> 252,058 B). The build log now lists the top modules in `core.js`. Removed dead code: `core/signals.ts`, `getKeyDecision`, `currentTab`.
- The bottom status bar moved to the top as a full-width, Mac-style **menu bar** (28px, on every skin; wide and regular screens only). The tab row sits below it, and the rail, dock and page start under it. Settings → "bottom bar" (하단바) is now **"menu bar" (메뉴바)** and keeps your saved chip layout.
- GitHub Actions in CI and the release workflow moved to their current majors (checkout 7, setup-node 7, setup-python 7, upload-artifact 7, action-gh-release 3), still pinned to commit SHAs. The majors only move the actions to the Node 24 runtime; verified with a full CI run on `dev`.
- Frontend tooling: `vite-plugin-solid` 2.11.14 → 2.11.15 (patch).
- Dependabot: pip version-update PRs are off (they only raised `>=` floors, which would break the voice install on Python 3.11); security updates still open PRs.

### Added
- **Chunked voice upload.** Browsers with AudioWorklet (https or localhost) now send a recording as 16kHz PCM16 chunks of about 0.5 s to the new `POST /voice/chunk` while you record, so a network drop in a long recording no longer loses it: unacknowledged chunks are re-sent and the server joins them in order (out-of-order, repeated and late chunks are handled; 60 s total, 5 s per chunk, one open recording per caller, discarded after 30 s without a request). On stop it runs through the same dedup, recognition and injection path as `/voice/input`. `POST /voice/chunk/cancel` discards a recording. Browsers without AudioWorklet, or where it fails to start, fall back to the existing MediaRecorder + `/voice/input` upload unchanged.
- **Voice auto stop** (Settings → Voice and notifications (음성 및 알림) → Voice input (음성 입력) → Auto stop (자동 종료), off by default): on the chunked path the server runs an energy VAD (RMS against an adaptive noise floor, no new dependency) on the audio as it arrives, and once speech has been confirmed (300 ms) followed by 1 s of silence the chunk response carries `endpoint: true`; the browser then stops and sends the recording exactly as if you had pressed stop. Without speech it never stops early (the 60 s limit stays).
- **Partial results while recording** (Show partial results (부분 결과 표시), on by default): the server periodically recognizes the last 20 s of what has arrived so far and returns it as `partial` in the chunk response; the status panel shows it dimmed, it is never typed into the pane, and the final recognition replaces it. Partial recognition never waits for the STT engine (skipped while another recognition runs or is queued, never loads the model), runs at most one at a time per recording, is spaced out to at most a third of engine time, is discarded when the final chunk arrives or the recording is cancelled, and logs only lengths and timings. A final recognition can wait for at most one partial already inside the engine; turn the setting off on a slow server.
- **Input level meter** in the voice status panel while recording (RMS with an adaptive noise floor, fast rise and slow fall, a different color when the sound clips; coarser steps with `prefers-reduced-motion`). Only the chunked path has it.
- **Voice input: pin the input target.** Voice used to go to whichever session you were viewing when recording started. Voice panel and Settings → Voice and notifications now have an **Input target** choice per device: "Follow the session I'm viewing" (default) or a specific session. While pinned, voice goes to that session whatever you are viewing, the mic button shows a hollow dot and the target shows "(pinned)" during recording. If the pinned session is gone, recording is blocked ("The pinned input target no longer exists") instead of falling back to the active session. The choice is stored in this browser.
- **Voice input: confirm before sending (`voice.confirm`).** New setting Settings → Voice and notifications → "Confirm before sending": `off`, `shell` (default) or `on`. By default, text recognized for a plain shell (or a pane FarShell cannot identify) is no longer typed straight in: the voice panel shows it in an editable box with "Send" and "Cancel" (5 minutes, single use). Panes running an AI agent such as Claude or Codex still get the text immediately. Risky commands (`rm -rf`, `sudo`, `curl … | sh`, `git push --force`, `git reset --hard`, `mkfs`, `dd of=`, `> /dev/…` …) are always confirmed unless the setting is `off`. New `POST /voice/inject` types the confirmed text (principal-bound single-use token, target re-validated, control characters stripped, length-limited, duplicate-safe); `POST /voice/input` and the completing `POST /voice/chunk` (chunked upload, including a recording ended by auto stop) answer with `pending_confirm` and a `confirm_token` when a confirm step is needed, through one shared decision-and-typing function, and the browser shows the same confirm box for both. A re-sent recording (same `X-Voice-Id`) gets the same pending result back and is never typed twice. The Voice Daemon has no confirm screen and keeps typing straight in, but now refuses risky commands. This changes the former "text + Enter, runs immediately" contract for the browser.
- **FarShell menu** at the left of the menu bar: new session, quick open, copy the access address, settings and menu bar settings.
- Three menu bar chips: **agents** (`개입 N · 작업 N · 완료 N`; click to jump to the session that has waited longest), **Notifications (알림)** (this browser's push notifications on/off, click to toggle) and a **clock**. If you had customised the layout before, they are added once at their default places.

### Fixed
- TTS could play on the recording device during a recording if its voice WebSocket reconnected mid-recording (the server clears a disconnected screen's pause). The browser now re-sends the pause on reconnect and declines audio that arrives in that gap.
- Restarting a CLI after a settings change no longer fails with `invalid literal for int() with base 10: ''` when the CLI was the first process of its tmux pane. tmux 3.8 reports an empty `#{pane_pid}` for the exited pane that `remain-on-exit` keeps, and the check that nobody else took over the pane crashed on it. An exited pane now counts as free; a live pane whose process id cannot be read stops the restart instead of being skipped.
- `fsh start` reusing a running main tunnel now records its PID in `tunnel.pid` when the file is missing (only if exactly one process matches), so `fsh stop` and status no longer lose a tunnel whose pid file was dropped.
- Restarting a CLI after a settings change (the agent-config restart) gave up with "the CLI did not exit normally" even though it had exited, when tmux was slow to reap the finished process (it stayed as a `<defunct>` zombie for 20+ seconds with tmux 3.4 on Ubuntu 24.04). An exited-but-unreaped process now counts as exited, both when waiting for the CLI to quit and when checking that nothing else took over the pane.
- The first `fsh restart` after upgrading to 2.7 no longer says the access address changed when it did not (it read the tunnel log before moving it to its new folder).

---

## [2.7.0] — 2026-11-03

### Security
- CI workflows: the token is read-only (`permissions: contents: read`), every GitHub Action is pinned to a commit SHA, and the release workflow no longer interpolates the tag name into a shell script (it validates `vX.Y.Z` first), attaches a `.sha256` file and requests a build provenance attestation (GitHub stores attestations only for public repositories, so releases built while the repository is private have none; the step never blocks a release).
- Frontend tooling dependencies updated until `npm audit` reports nothing (vite 7.3.7, solid-js 1.9.18 with seroval 1.6.12, undici 7.30.1, source-map-js 1.2.2); `package.json` now says MIT like `LICENSE`. All of these are build/test tools — nothing from them runs on your Mac at runtime. Python requirements audit clean (`pip-audit`), but they are still lower-bounded only (`>=`) without hashes.
- The app is no longer frameable (`X-Frame-Options: DENY`, `frame-ancestors 'none'`), so a page cannot overlay a terminal for clickjacking. Responses also carry `nosniff`, `Referrer-Policy: same-origin` and a `Permissions-Policy` that disables camera, location, payment, USB, serial, Bluetooth and HID. A full script CSP is still to do.
- A file path typed into a terminal after an upload carried the file's name as is, and the sender chooses that name (for example another paired Mac), so a name like `a$(…).png` or one with a backtick or `;` ran when you pressed Enter. Inserted paths are now shell-quoted when they contain anything but letters, digits and `_@%+=:,./-` (ordinary names are unchanged), and the hook commands written to the Claude Code and Codex settings quote an install folder that has a space or shell characters.
- File share links with a PIN: the five-attempt limit did not hold under concurrent requests (each request judged from the count it read at the start and wrote back count + 1, so a burst of 40 guesses was all verified). Attempts are now reserved atomically before the PIN is checked, wrong guesses also feed the per-source lockout, the form body is capped at 4KB, and new PINs must be at least 6 characters (`fsh files --pin` generates 6; existing shares keep working).
- The code viewer's git diff showed the contents of files it is meant to hide when the file name needed quoting (non-ASCII such as `서버.pem`, a `"`, a backslash), in merge-conflict and merge-commit diffs, and for tool state directories like `.sometool/`. The redaction now reads every header form git writes, applies the viewer's hidden-directory rule, and hides a section whose header it cannot read.
- No server starts without authentication any more. Only `--network all` used to refuse; `fsh voice`, `fsh clip` and the lan/tailscale/localhost scopes started with no password. With no password set, `fsh start`/`voice`/`clip` now create a random web sign-in password, show it once in the terminal and store only its hash (`fsh password` changes it); outside a terminal they stop instead.
- DNS rebinding: a web page whose name later resolves to this Mac was same-origin with FarShell (`Origin` and `Host` both the attacker's name), so the origin check let it through — a shell when no password was set. A new outermost `Host` allowlist accepts only names an attacker cannot point here with DNS (IP literals, `localhost`, single-label and `.local` names, `*.ts.net`, `*.trycloudflare.com`, ngrok domains, your configured tunnel/ngrok hostname) plus `VT_ALLOWED_HOSTS` for anything else, e.g. a reverse proxy or custom domain.
- Opening a cloned repository could run a command as the FarShell server without any click: a bare-repository-shaped folder committed inside the repository is discovered as the repository once a pane `cd`s into it, and the rail badge's automatic `git status` then ran its `core.fsmonitor`. Every server git call now goes through `server/git_safe.py` (`safe.bareRepository=explicit`, `core.fsmonitor=false`, no hooks for calls you did not ask for, `--no-ext-diff --no-textconv` on diffs). Dock commit and worktree create/remove still run the repository's hooks, like the git CLI. `worktree create` also refuses a `base` that starts with `-` (it was passed to git as an option). See `docs/ref/worktree.md`.
- An exposed port's one-time `session` ticket (60 seconds, carried in the app's `/__fsh/cb?t=` URL) was also accepted by the main login, registering a 90-day device without password or OTP. Tickets now carry a purpose (`device` / `port-share`) and each side accepts only its own; a ticket used in the wrong place is refused without being consumed.
- Login lockout is now per visitor on the public tunnel. All tunnel requests arrive from loopback and used to share one lock key, so anyone with the URL could fail five times every ten minutes and keep the owner locked out. Lockout is keyed like the pre-auth limit (`CF-Connecting-IP` from loopback), and a new-device cap across all sources (20 failures a minute, 30 an hour) stops rotating addresses; a registered device is never held by that cap.
- Runtime files (logs, pid files, the tunnel registry) moved from the shared `/tmp` to `~/.vt/run` (0700, next to the unix socket). Another account on the same Mac could pre-create `/tmp/vt-pids` or `/tmp/cloudflared.log` and redirect the `fsh mobile` QR ticket and port tickets to its own tunnel, or plant pid files for `fsh stop`. The folder is used only if it is yours, not a symlink and 0700. **After upgrading run `fsh restart` once**: `restart` (and `stop`, or `start` when nothing is running) moves your own files from `/tmp` and replaces the old tunnel watchdog; other commands leave a running old server's files alone, and `fsh status` warns until then. A `VT_RUN_DIR=/tmp` left in the environment by the previous version (tmux panes, daemons) counts as unset. An explicit `VT_RUN_DIR` must also be a folder of your own.

### Changed
- View tabs: text is one step larger (15px, tabs at least 200px wide), the hover card lists each member as `name · state · branch`, and right-clicking a tab (or the Menu key) opens a menu with Rename (이름 변경) and Close view (뷰 닫기). There is no ungroup item; the menu loads on first use so the initial payload stays under its cap.
- A web terminal whose tmux session ended while other sessions remain is now closed (4004) instead of silently showing another session in its pane. With `detach-on-destroy off` tmux moves the client to a surviving session, so the screen never learned the session was gone; the server now tracks each PTY's tmux session id and ends the PTY when that id disappears (renames and deliberate session switches are not affected).
- When a session ends (confirmed: the terminal closes with 4004 and tmux no longer lists it, or you confirm Kill (종료)), its view is closed instead of leaving an empty view behind — for a single view, or the last session of a group. A group that still has another session keeps its view and only that pane goes empty; restores after a restart or reboot still keep their panes. Resuming a session reuses its Execution needs verification (실행 확인 필요) pane when there is one, otherwise it opens as a new view.
- The session history search index no longer stores a second copy of every message body (FTS5 `content=''` plus a rowid-to-conversation table), which took the index from 1.8 GB to 1.0 GB on a 300k-message archive; hits were already re-read and permission-checked in the catalog. An index in the old layout is rebuilt once from scratch, during which search falls back to SQL `LIKE` as before (about 10 minutes for 300k messages).
- Session history restore points are thinned hourly: per file the newest 20, the last state of each generation and one per day are kept forever, for local captures and for manifests received from peers. Every capture of a growing transcript used to add a manifest listing all of its chunks (up to 854 per file), so the catalog grew quadratically (0.9 GB, plus 0.9 GB per daily backup). A local manifest is dropped only after every send peer has received it, and replication now sends a conversation's messages since its previous surviving manifest, so peers added later still get every message.
- `fsh claude [name]` / `fsh codex [name]` now start the CLI with the profile right in the current terminal, like typing `claude`, instead of creating a new FarShell tmux session and attaching to it. Such a run is not recorded by the server (session-state and retirement checks do not see it). `--tmux` keeps the old behaviour; without a terminal it is used automatically.

### Added
- `SECURITY.md` / `SECURITY.ko.md` (how to report privately, what FarShell does and does not defend against, hardening checklist, how to verify a download) and `.github/dependabot.yml`.
- `VT_TUNNEL_ALLOWED_MAIL` (opt-in): put Cloudflare's email-PIN gate in front of the quick tunnel (`cloudflared --allowed-mail`), so a leaked URL does not even reach the login page. Browser-only — pair other Macs over Tailscale.
- Session history search takes `mode=all|any` besides the default whole-phrase match: `all` finds conversations that contain every whitespace-separated term in any order, `any` at least one (max 8 terms). Results keep their key order.
- `fsh claude|codex --bypass` skips permission prompts for that one session (`--dangerously-skip-permissions` / `--dangerously-bypass-approvals-and-sandbox`). Shell aliases never reached the profile's process, so there was no way to start a profile session in bypass mode; the default stays the CLI's own.
- `fsh doctor` checks whether the terminal has macOS Full Disk Access. Granting it once to the terminal app stops macOS from asking again for every new `~/.local/share/claude/versions/<version>` binary.

### Fixed
- Mac Option now defaults to the terminal Meta key (`terminal.optionMode` = `meta`), so Option combos such as Option+P in Claude Code reach the terminal instead of typing `π`. Devices that already saved a choice keep it; switch to Type characters (문자 입력) in Settings → Keymap to type Option special characters.
- The session history collector re-verified every live Claude/Codex conversation on every 2-second tick (each check spawns tmux twice, `ps` twice and `git`), and projected delegation edges by asking tmux for the live sessions (3 tmux commands plus `ps`) even when there were no delegations. A conversation already verified for a runtime now reuses that verification, and the projection reads the running runtimes the catalog already keeps; the server's child processes dropped from about 55 to about 14 per 10 seconds.
- The archive quota check parsed every local and replicated manifest and stat'ed every chunk (over a second on a large archive) for every changed file on every 2-second collector tick and once more per new chunk, holding the GIL the terminal stream needs; it was the main cause of the server's idle CPU and the terminal lag. The full count now runs at most every 5 minutes, and chunks created in between count immediately, so the check can only overestimate.
- Opening a session catalog connection opened and closed the database, `-wal` and `-shm` files to check their ownership. Closing any descriptor drops every POSIX lock the process holds on that file, so SQLite's locks of other live connections in the same process could be released; the check now uses `lstat` and only opens a file to create it or fix a wrong mode. It also chmod-ed each file on every connection, and every chmod posts a file-system event. The agent profile registry had the same open/close/chmod on every connection.
- The server now keeps one idle session catalog connection, so the WAL is no longer checkpointed into the whole catalog and deleted on every short-lived connection.
- The session history collector committed to `catalog.sqlite3` every 2 seconds even when nothing had changed (a `seen` stamp per unchanged file, the worker and replication heartbeats, re-upserting already-verified executions, and an unconditional `runtimes`/pane update on every 5-second reconcile), and the search index rewrote its progress row on every pass. Each commit is a WAL write plus fsync, which kept `fseventsd` and Spotlight busy and the machine laggy. These writes now happen only on a real change, heartbeats at most every 15 seconds, the liveness stamp at most every 60 seconds.
- Clauth replacement readiness judged sessions from the process running the check, so a run from the shell could never see a running session; it now uses the state the server recorded plus tmux liveness. A long-lived token or API key profile is certified for concurrency by two simultaneous sessions of the same profile, recorded against its authentication.
- Reads through a shared global entry that is itself a link (a skill kept in a repository) now start at the directory it serves, still O_NOFOLLOW and bounded to the user's home; linked skills and shared plugins no longer leave `skill-coverage-incomplete`, `plugins-reinstall-required` or `configuration-verification-unavailable` in the readiness report.
- `fsh profile share` compares a profile's copy with what a global entry serves when that entry is itself a link, so copies of skills kept in a repository are replaced by links instead of being left as stale profile-only versions.
- Clauth replacement readiness no longer loses the second source's configuration and conversation receipts: a loop variable shadowed the receipts list, so every source after the first looked unmigrated.
- Clauth replacement readiness recomputes a configuration import with the skill selection that import recorded; before, packages left out for containing links made every later check fail with `source-verification-unavailable`.
- `fsh profile login` closes its job when the terminal hangs up or is terminated, so the profile is no longer left blocked; `fsh profile recover <id>` clears jobs interrupted by older crashes after re-reading the native files.
- Profile sessions launched from the owner's shell are now verified by the server itself (a 5-second check of recent `starting` sessions); `fsh profile session` shows the recorded state, since SessionStart evidence lives only in the server's memory.
- Profile conversation imports, resume checks and rollbacks stream (hash and copy in chunks, verified before the file becomes visible) instead of loading whole files, so transcripts and subagent records beyond 64 MiB import. A conversation bundle may use up to 2 GiB.
- Listing profile-migration conversations no longer loads whole transcripts or caps the total size, so a
  shared multi-gigabyte `~/.claude` can be scanned; hashes are streamed only when a conversation is reviewed.
- Resume restores Claude bypass OFF explicitly and Codex YOLO ON/OFF with recorded approval, sandbox and reviewer settings. Profile-scoped Claude hooks and verified native Codex records prevent borrowing current defaults or another profile's policy; missing, corrupt or unsupported settings refuse launch.
- Resuming a stopped Claude session now starts in the permission mode it last ran in (accept edits, plan, bypass permissions); before, `--resume` always came back in the default mode. The mode is read from the hook payload's `permission_mode` of the session's own main agent and kept per conversation in the session catalog; `default`, no record, or any mode outside that list adds nothing to the command. A notice shows when a non-default mode was restored, and the confirm text says so. Codex is unchanged. Delegated children still never inherit bypass.
- Resume history indexing past oversized records with persisted skip checkpoints; distinguish preserved raw originals from omitted search content. Drain replication backlogs in bounded batches while retaining byte-rate, chunk and cancellation limits.
- File popup/sheet over a terminal: the terminal area under the popup could go blank while output kept streaming (repaint only ran on open/move/resize/close). The visible session is now repainted every 300ms while the overlay is open, and the card sits on its own compositing layer.
- Blank views after a restart or re-login: `/api/tmux/attach` no longer answers 404 ("session gone") when tmux merely timed out or was unreachable — it returns 503 and the boot retries (`tmux_runner.session_state`). A pane whose local tmux session could not be found at restore keeps its tmux name (`lost`) instead of being saved as an anonymous empty pane, and is re-attached when the session shows up in the server's tmux list.
- Limit interactive history capture passes to keep terminal input responsive during backfill; preserve compressed-record indexing progress.
- New tmux sessions without a name are numbered from `-1` (was `-2`) and are named after the requested `cwd` folder instead of the server's working directory.
- Preserve GPU statistics in the system API response so the HUD can display them.
- Compact HUD reset times and chip spacing; show only usage in GPU chips.

### Added
- `fsh claude [name]` and `fsh codex [name]` open a session with a managed profile in the current directory and attach to it (`--resume <conversation>` supported); names must match exactly, `fsh profile default <name>` sets the profile used without a name (or the only profile of that tool).
- `fsh profile sync-settings` and `toggle`: managed Claude profiles follow the global `settings.json` and MCP server definitions key by key (three-way, global files only read), keep a key the profile changed, never copy account keys, and switch plugins/skills on or off per profile while configuration and MCP keys stay shared. Launching a profile applies it automatically.
- `fsh profile share <id>`: managed Claude profiles link the global `~/.claude` skills, agents, commands, hooks, plugins, `CLAUDE.md` and conversation history instead of keeping copies, like clauth's per-session tree. Profile-only extensions, the login/token and `settings.json` stay separate; replaced copies move to `.pre-share/`. `fsguard` accepts only a link to exactly the same-named global entry. History-sharing profiles skip conversation import and are certified by a verified resume.
- Long-lived Claude tokens for managed profiles (`fsh profile token set|status|clear`): a `claude setup-token` mint is stored write-only (0600) and injected as `CLAUDE_CODE_OAUTH_TOKEN` for that profile's sessions, so sessions cannot be signed out by racing on a single-use refresh chain. `--from-clauth <name>` reuses a mint clauth already holds (refreshing logins are refused). Expiry warning 30 days ahead; usage and account identity are unavailable with this token and are reported as limitations.
- `fsh profile import-config`, `import-conversations`, `launch`, `session`, `probe` and `adopt`: reviewed bulk imports and
  verification from the owner's shell, sharing the web flow's checks. Clauth replacement readiness now asks for a verified
  native resume only for the five newest conversations per source and lists unowned conversations as a limitation.
- Claude direct skills can be turned on and off from Manage MCP · skills (MCP · 스킬 관리): the whole-FarShell view writes `skillOverrides` in the user `settings.json`, a selected project writes its `.claude/settings.local.json`, so a skill off globally can be on for one project. Linked skills toggle by name without following the link; a frontmatter name that differs from the folder, or an unreadable settings file, keeps the row read-only.
- Conversation history and MCP · skills · plugins open as 1240px centered panels, and the rail settings sheet is 760px, with one step larger text (15px labels, 44px+ rows) so they read comfortably on a desktop. The MCP panel keeps its small size when docked.
- Settings is a larger centered panel (1240px, 15px labels, 48px rows) with a live preview column for Terminal and Appearance. Changing font size, cursor style/blink shows the result in a mock terminal next to the controls; hovering or focusing a skin chip previews that skin's terminal colors without applying it. The preview column only opens at 1100px and wider and never changes a setting itself.
- Quick open `>` is now a settings sheet: every setting shows its path and current value, and terminal and rail settings change in place (Enter toggles, ←/→ steps a choice or number) without closing the sheet. Settings that need their own screen (security, permissions, voice models) open that section instead. Rows are 48px with 15px labels. The settings screen and the sheet read one shared definition, `panels/settings/index-data.js`.
- Session rail state sections: the Repository (저장소) / All sessions (전체 세션) / Session library (세션 보관함) tabs are gone. One list shows Needs attention (개입 필요) → Running (실행 중) → Recently ended (최근 종료) (collapsible, newest N) with a Library (보관함) line that swaps in the archived sessions. Ended rows share the running rows' three-line shape and the common row menu (Task history (작업 기록), Rename (이름 변경), Archive (보관), Delete (삭제)); sorting, delegation tree and grouped views are back for the running list, and a waiting session no longer appears twice. Rail settings gain Group by repository (저장소별로 묶기), Recently ended shown (최근 종료 표시 개수) and Auto-archive (자동 보관). `DELETE /api/session-catalog/sessions/{id}` removes an archived session record (conversations stay; delegation-linked sessions are refused), `POST /api/session-catalog/settings` sets the auto-archive age (default 30 days, archive only — never delete), and the snapshot reports `archived_count`. The phone Fleet uses the same sections; the work-record dialog drops its bordered cards.
- Resume a stopped session from the session list: `POST /api/session-catalog/sessions/{id}/resume` restarts it under the same session ID from its latest verified conversation, and `POST /api/session-catalog/reconcile` re-observes tmux on demand. Stopped rows now show a primary "Resume (이어서 시작)" action with rename/archive in a ⋯ menu, execution states are spelled out (종료됨 · 아직 실행 전 · 연결 확인 중 · 상태 확인 필요 · 과거 기록), and past records with no linked conversation can be archived in one step. The session record dialog is regrouped (actions, linked conversations, delegation, run history).
- Share a file from the Files (파일) tab or any file viewer (row/header link button): `POST /api/fs/share-import` (elevated) copies the file into the file store as a snapshot and opens the share-link dialog for it. Same browse boundary as `/api/fs/file`; reuses the snapshot while source path, size and mtime are unchanged.

### Changed
- Snippets and the prompt queue panels share one look: command-block cards (header / body / actions) and a
  block-style scope switch with counts. Line breaks show as `↵` markers, so a trailing Enter is visible in
  the text itself; the "Press Enter at the end" switch is gone (the editor shows a live preview instead).
  Korean instructions use the UI font instead of falling back from the monospace font; only English
  commands in the snippet editor switch to monospace. The queue's legacy CSS moved into `components.css`.
- Durable repository/workspace/session catalog, human-only conversation archive, immutable raw
  copies, Claude/Codex normalization, encrypted peer replication packets and consistent backup
  export/offline restore. Catalog-aware layout v6 retains stopped sessions and host identities.
  Execution permissions, pair membership and file leases are epoch-bound; legacy grants require
  explicit human review. Durable peer streams and delegation assertions reject changed identities.
  Replication supports source scopes, key rotation, separate receive quotas and explicit deletion
  tombstones; receiving a replica never starts a CLI. This does not certify every provider dependency,
  legacy name-only layout adoption, real-account resumption or an operational deployment.
- Snippets moved into a dock tab and were rebuilt: choose how to run at run time ("Type into this
  session" / "New session") instead of when saving, a trailing newline in the text means "press Enter
  after the last line", edit, search, name the new session (taken names become `name-1`, `name-2`),
  and no more browser-default radio/checkbox controls. Existing "auto-run" snippets keep their behavior.
  `PATCH /api/snippets/{id}` now edits name/text/scope; `POST /api/tmux/create` takes `unique_name`.
- Status bar customization: Settings → Status bar chooses which chips (connected screens, E2E,
  safe mode, CPU, GPU, RAM, network, usage, version, server) show, on which side and in what order, by
  drag, a position select or up/down buttons, with a live preview. Saved per device. The default layout no
  longer shows the `server :port` chip (it was always on the far left and said nothing new).
- `fsh update` updates an install by channel (`stable` = SSH-signed release tag, `dev` = `origin/dev`,
  `devmode` = manual pull) with rollback, and re-syncs Claude Code/Codex hooks and the `fsh` skill link;
  `fsh sync` does the sync alone. Pin the release-signing key once with `fsh update trust`.
- Managed Claude/Codex launch profiles with reviewed source-preserving imports, private
  API configuration test clones, native session attribution, profile quota readers,
  fixed-snapshot plugin installation and disposable OS-sandbox verification.
  Add reversible archive/restore and rename, JSON/TOML hook disabling/restoration,
  fixed-SHA public GitHub downloads, dependency bundles, native plugin update/recovery,
  official API quota adapters, source OAuth identity and observed native-turn evidence.
  Alibaba quota remains unsupported without collecting console credentials.
  Full OAuth replacement certification remains pending live account validation.
- Unified MCP · skills · plugins management: all/selected session views, per-profile source settings,
  category, description and source, mixed selection and presets, environment variables with hidden secret values and conditional CLI resume,
  the existing peer-sync state, and remote change requests approved on the target host.
- Separate session menu status, workspace and branch into readable sections on desktop and mobile.
- Native Claude Code/Codex subagent rows and read-only transcript viewer, with bounded
  retention, child event ordering, dedicated transcript path checks and host relay support.


---

## [2.6.0] — 2026-10-19

### Added

- **시스템 패널·HUD에 GPU 사용률.** `/api/system/stats`에 `gpu`(`pct`, `name`, `count`, macOS `cores`, NVIDIA `mem_used`/`mem_total`)를 더했다. macOS `ioreg`, Linux/WSL2 `nvidia-smi` → AMD `gpu_busy_percent`로 읽고 GPU가 여럿이면 가장 바쁜 하나를 낸다. 읽지 못하면 `null`이고 칸을 숨긴다.
- **`fsh doctor` 에 브라우저 항목.** 브라우저 broker 스위치, 켠 어댑터 수(사용 가능 수), 열린 탭 수를 보이고, 조작할 수 없게 된 탭이나 읽지 못한 설정·탭 장부는 경고한다. 서버에 묻지 않고 직접 읽는다(`python -m authz browser doctor`).

### Fixed

- **`fsh lease acquire` 의 상대 경로가 부른 폴더가 아니라 `server/` 기준으로 풀리던 것.** 와일드카드가 있는 상대 glob 은 절대화되지도 않았다.
- **wav 입력을 ffmpeg 로 변환할 때(pyav 없음) 출력 경로가 입력과 같아 변환 없이 원본이 나가던 것.**

---

## [2.5.0] — 2026-10-18

### Added

- **브라우저 broker — 에이전트가 격리된 브라우저 탭을 연다 (`VT_AUTHZ_ENFORCE=browser`, 기본 꺼짐).** `GET /api/browser/adapters`·`POST /adapters/{name}/enable`·`POST|GET /api/browser/tabs`·`POST /tabs/{id}/navigate|snapshot|screenshot|click|type|eval|cookies|storage|network|handoff`·`DELETE /tabs/{id}`, `fsh browser adapters|enable|tabs|close`, MCP `browser_*` 11개(서버가 켠 것을 `whoami` 가 알릴 때만, `browser_eval` 은 `browser.js` 가 있을 때만 보임), 설정 > 권한의 「브라우저」 구역(어댑터 켜기/끄기·탭 소유 목록). **마스터 스위치가 꺼져 있으면 모든 라우트가 없는 라우트와 같은 404 이고 그 밖의 어떤 응답도 바뀌지 않는다**(matrix 315행 추가, 기존 행 변경 없음). 어댑터 공통 계약과 실연동 둘(`playwright`·`cdp`), 나머지 넷은 사용 불가를 알리고 모든 조작을 거부하는 자리 표시. 어댑터는 사람(또는 터미널)이 켜고 처음엔 동의를 받으며 잘못된 설정은 꺼짐으로 읽는다(N-26). **사용자 프로필(profile=user) 연결·attach·다운로드는 구현하지 않았다(후속 과제)** — 요청하면 501 `unsupported_profile`.
- **URL 정책 (R9.3, N-27).** 기본은 `about:blank` 와 FarShell 이 노출한 localhost 포트뿐. `file:`·`chrome:`·`chrome-extension:`·`devtools:`·`view-source:`·최상위 `data:`/`blob:`·`javascript:` 거부, 사설·링크 로컬·메타데이터 IP 는 허용 목록에 IP·CIDR·host:port 로 명시해야 열림(십진·8진·16진·IPv6 에 감싼 IPv4 도 같은 판정, IDN 은 punycode 로 정확 비교). redirect hop·서브프레임·하위 리소스를 어댑터가 네트워크 계층에서 막고, 클릭·입력·eval 뒤 모든 프레임 URL 을 broker 가 다시 검사해 어긋나면 탭을 `about:blank` 로 돌린다.
- **값 가림 (R9.5)·한도·소유 (R9.2)·장애 (F7)·세대 (N-28)·회수 (N-15).** 쿠키·storage 는 이름과 플래그만(값은 `values:true` + grant 조건 `values`), network 의 민감 헤더·64KB 초과 본문은 언제나 가림, 값은 감사에 남지 않음. `eval` 은 `browser.js`(아무도 기본으로 갖지 않음), 탭당 60/분·이동 30/분·`eval` 10/분. 탭은 연 주체의 것이고 남은 이름 붙인 grant 나 같은 pair 만. 어댑터가 내려가면 탭은 `orphaned`(소유 유지, 조작 거부), 서버를 다시 띄우면 세대가 올라 옛 탭을 이어받지 않고, 회수 saga 의 `browser_tabs` 단계는 탭을 닫지 않고 소유권만 푼다(`browser_handoff` 로 사람에게 넘긴 탭은 구분). `~/.vt/authz/tabs.json` 은 0700/0600.
- relay 허용 목록에 `browser` 그룹(다른 Mac 용)을 더했지만 **기본 그룹 목록·프리셋·`*` 에는 넣지 않았다** — grant 가 이름으로 적어야 하고 relay 로는 `eval`·쿠키·storage·network 를 못 한다.

- **다른 Mac 의 에이전트 권한 — 프로토콜 v2 (`VT_AUTHZ_ENFORCE=peer`, 기본 꺼짐).** 서명에 대리 주체(`X-Peer-Obo: agent:<호스트>/<세션 key>`)를 **있을 때만** 더한다(없으면 서명 문자열이 예전과 글자 하나까지 같아 v1 peer 는 이전된 `view`/`control` 그대로 동작). obo 는 서명에 들어 있어 바꿔치기·붙이기·떼기가 모두 인증 실패이고, 상대는 자기 호스트의 에이전트만 보증할 수 있으며, v2 호출은 본문 해시가 필수·peer 당 분당 600건이다. 꺼짐에서는 `/api/peer/v2/*` 가 «없는 라우트»와 같은 404 로 답하고 `tools/list`·헤더·파일이 예전과 같다.
- **공유 세션 읽기·쓰기를 다른 Mac 에서 (`/api/peer/v2/session/shared|read|send`, `authz/request|status|grants`).** 에이전트는 상대 Mac 의 **공유된** 세션만 보고, 처음 쓰면 그 Mac 의 승인함에 요청이 뜬다(202). 읽기는 일반 승인, 한 줄 입력은 재인증(elevated)한 사람만 승인하며 공유 정책이 상한이다(대리 주체에게도 적용). 회수하면 다음 호출부터 거부(캐시 없음)이고 입력 직전에 한 번 더 확인한다.
- **원격 위임 (`/api/peer/v2/deleg/spawn|send|close|report`, `VT_AUTHZ_ENFORCE=peer,deleg`).** 부모 Mac 의 에이전트가 다른 Mac 에 하위 세션을 만들고(원격 spawn 은 elevated 승인, 작업 폴더·worktree 는 받지 않음) 추가 지시·닫기를 보내며, 자식의 보고는 부모 Mac 의 큐에 한 번만 도착한다. 위임 원장의 부모·자식에 `host` 가 생기고 outbox 대상에 `peer:<id>` 가 허용되며, 받는 쪽이 머리글을 자기 장부로 다시 만든다.
- **MCP 도구 `read_session`·`send_to_session`·`list_shared_sessions`·`spawn_session`·`list_delegations` 의 `host` 인자.** 서버가 `peer` 를 켰을 때만 도구 정의에 나타난다. 로컬 라우트(`/api/agent/shared*`, `/api/delegations`)도 `host` 를 받는다(꺼짐이면 409 `remote_disabled`).
- **다른 Mac 의 에이전트가 pair 에 합류 (`/api/peer/v2/pair/join`, `pair/status`).** 구성원 주체가 `peer:X/obo:agent:X/…` 가 되고, 결과는 합류자가 자기 신원으로 읽는다.
- **회수 전파 (`/api/peer/v2/revoke`, N-13·N-14).** 권한을 거두면(`fsh host rm`·`revoke-all`·상대 에이전트 grant 회수) 상대에게만 서명된 알림을 보낸다. 받는 쪽은 알림만 믿지 않고 **보낸 쪽에 되물어** 「인증된 응답에 그 grant 가 없을 때만」 회수로 인정한다(닿지 못하면 인정하지 않음). 확인되면 그 호스트로 열린 원격 터미널 스트림과 위임을 닫는다. 못 보낸 알림은 `~/.vt/peer_outbox.json`(0600)에 쌓여 backoff 로 재시도한다. B 에서 회수하면 A 의 터미널 스트림이 5초 안에 닫힘을 서버 둘로 시험한다.
- **전송로별 상한 (N-24).** 대리 주체는 grant 가 있어도 세션 보기·읽기·한 줄 입력·메시지·위임·승인 요청만 쓸 수 있다(`surface_forbidden`). 관리·relay·브라우저·파일은 이 표면으로 열리지 않고, relay 허용 목록은 v2·승인함·pair·위임 라우트에 닿지 않는다. 별도 터널 리스너는 만들지 않았다.
- **`fsh host rotate <id>` — 연결 secret 회전 (D16 = b, 만료 없음).** 양쪽을 두 단계로 바꾼다: 상대가 새 secret 을 10분 보류(옛·새 모두 통함) -> 내 파일을 한 번에 교체하고 새 secret 으로 서명한 확인 요청. 어느 지점에서 실패해도 이전 secret 이 남고(확인 거절 시 되돌림, 확인이 끊기면 다음 실행이 정리), 마지막 회전 시각은 `fsh host list`·peer 감사·authz 감사(`peer.rotate`)에 남는다.

- **페어 승인 화면과 설정 > 권한의 「페어」·「폴더 lease」 구역.** 승인함의 `pair` 요청이 한 화면에 누가 누구와 하는지·묶음(세션·폴더·lease)·역할별 프리셋 이름과 정확한 scope·조건·확인 문구 둘(나란히, 비교 안내)·높은 권한 체크 박스(처음엔 모두 꺼짐)를 보인다. 허용 버튼은 줄 것을 그대로 적고, 높은 권한을 체크했을 때만 비밀번호를 한 번 다시 묻는다(체크 없으면 묻지 않음). 기본 포커스 거부·400ms 무장·Esc=나중에는 그대로이고 서버가 거절하면 그 이유를 보이고 창은 열어 둔다. 「페어」 구역은 진행 중·최근 끝난 페어, 끝내기/회수(확인), 역할 넘기기 제안·수락, 「코드 보기」(실시간 남은 시간)를 보이고 기능이 꺼진 서버는 오류가 아니라 한 줄 안내를 낸다. 「폴더 lease」 구역은 보유자·경로·모드·배타·만료와 「놓기」(확인), 상속된 lease 의 읽기 전용 표시, FarShell 밖 쓰기는 막지 못한다는 안내를 보인다. 권한 목록의 페어 권한에는 페어 표시가 붙고, 감사 기록은 `pair.*`·`lease.*` 를 개수·상태만으로 읽기 쉬운 문장으로 보인다. 페어·lease 이벤트는 종류마다 한 번만 다시 읽게 묶는다.

- **통합 승인함·권한·감사 API (`/api/authz/*`, 플래그 없음).** 세션 공유·에이전트 메시지·호스트 권한 변경(`fsh host allow-*`)·에이전트가 직접 낸 요청이 한 목록(`GET /api/authz/approvals`)에 종류(`kind`)·요청자(위임 계보 포함)·리소스·요청한 권한과 조건·프리셋(보기·협업·운전·제어)·경과/남은 시간으로 보인다. 결정은 한 경로(`POST /api/authz/approvals/{id}/decision`, `allow|deny|later` × `once|session|deny`)이고 옛 결정 함수를 그대로 불러 선착순·재전송 멱등·승인권자 확인이 같다. 승인자는 요청보다 좁게(scope·기간)만 줄 수 있다. `GET /api/authz/grants`(승인한 사람·경로·프리셋·만료·남은 횟수), `DELETE /api/authz/grants/{id}?scopes=`(종류별 기존 회수 경로), `GET /api/authz/audit`(주 체인과 거부 기록을 합치고 서버가 해시 체인을 검증한 `chain: ok|broken`), `POST /api/authz/panic`(재인증한 사람만; 사람이 아닌 주체의 권한과 보류 요청을 전부 거둠)을 더했다. 옛 `/api/agent/share/*` 는 본문 그대로 같은 함수를 쓰는 얇은 껍데기로 남는다. 모든 집행 플래그를 꺼도 안전하다(읽기·관리 라우트일 뿐이다).
- **에이전트가 권한을 직접 요청한다 (`POST /api/authz/requests`, `GET /api/authz/whoami`).** `{resource, scopes, reason, ttl}` 로 요청하면 항상 202 보류이고 사람이 승인함에서 «한 번만(사용 1회) / 이 세션 동안 / 거부»를 고른다. 호출자당 분당 6건·대기 20건·전체 200건, 거절 뒤 5분 쿨다운, `authz.*`·`pair.manage` 는 요청할 수 없다. 사유 문구는 승인 화면에만 보이고 감사에는 길이와 sha8 만 남는다. `whoami`(unix socket) 는 호출자와 유효 scope·조건, 맞는 프리셋을 알려 준다.
- **`fsh authz whoami|grants|requests|audit [--follow] [--since]|revoke|panic` 와 MCP 도구 `whoami`·`request_access`·`list_my_grants`.** MCP 도구 목록은 whoami 의 scope 로 거른다. `fsh authz` 는 unix socket 으로 서버에 묻는 조회 명령이다. 터미널은 승인도 회수도 하지 않는다 — `revoke`·`panic` 은 서버를 부르지 않고 웹/폰에서 사람이 한다고 안내한다. 에이전트 pane 안에서는 조회도 거절된다. 도움말은 ko/en.
- **`/ws-workspace` 의 `authz_request`·`authz_resolved`·`authz_revoked` 이벤트.** id 와 종류만 싣는 내용 없는 알림이다. 옛 `agent_share_request*` 도 한 릴리스 동안 같이 나간다.
- **사전 인증 실패 한도.** 틀린 쿠키·토큰·로그인·일회용 티켓·페어링 코드와 peer 서명 실패를 출처별로 센다. 60초에 10번이면 그 출처는 5분 동안 429(`Retry-After`)이고, 로그인·페어링 엔드포인트는 전체 분당 300회 상한이 따로 있다. 메모리에만 있어 재시작하면 풀리고, unix socket 은 대상이 아니며, Origin 검사는 루프백도 면제하지 않는다. 서명은 맞는데 만료된 쿠키나 자격 없는 요청은 세지 않는다. 터널이 클라이언트 주소 헤더를 주지 않으면 원격 사용자 전체가 한 출처로 묶이는 한계가 있다(`docs/ref/auth.md`).
- **큐 항목의 막힘 사유에 사람이 읽는 문구가 붙는다.** `grant_revoked`·`delegation_closed`·`relationship_gone`·`authz_unavailable` 코드는 그대로 두고, `GET /api/queue` 항목에 `blocked_text`(ko/en)를, `fsh queue` 출력에 같은 문구를 싣는다.
- **통합 승인함 화면과 설정 > 권한.** 세션 공유·메시지·다른 맥·일반 요청이 한 결정 창으로 온다. 한 번에 요청 하나만(「모두 허용」 없음), 요청을 프리셋 이름(보기·협업·운전·제어)과 정확한 scope·조건으로 보여 주고 «거부 / 한 번만 / 이 세션 동안»을 고른다(받지 않는 종류는 이유를 보인다). 기본 포커스 거부·400ms 무장·Esc=나중에는 그대로다. 높은 권한 요청은 따로 표시되고 비밀번호를 다시 확인해야 허용된다. 대기 건수는 설정 버튼의 배지로 보인다. 설정에 「권한」 구역이 생겨 대기 목록·허용된 권한(거르기·회수·기본 규칙은 따로)·감사 기록(최근 순, 체인 배지, 거부 기록 선택)·비상 정지(두 단계 확인 + 재인증)를 한곳에서 본다. 옛 「에이전트 권한」 패널과 승인 모달은 이 화면으로 대체됐다. `fsh help permissions` 추가.
- **큐 패널이 막힌 항목의 사람용 문구(`blocked_text`)를 보인다.**
- **폴더 lease — 「이 경로는 내가 쓰는 중」 표시 (`/api/leases`, `fsh lease`, MCP `lease_acquire`·`lease_renew`·`lease_release`·`lease_list`).** 경로 또는 glob 에 `read`/`write`(+`exclusive`) lease 를 잡는다. 기본 30분, 최대 8시간(갱신해도 만든 때부터 8시간을 못 넘긴다). 정적 prefix 를 realpath 로 고정하고 `..`·열람 루트(`VT_BROWSE_ROOTS`) 밖·거부 목록·숨김 상태 폴더는 거부한다. 겹침은 보수적으로 판정해 모르면 충돌이다. 다른 보유자와 겹치는 write 는 409 `lease_conflict`(보유자 닉네임과 만료 시각만)이고, 같은 위임 계보는 충돌하지 않는다. 잡으려면 그 경로의 `fs.write`(읽기는 `fs.read`) 권한이 필요하다(사람은 기본 보유). 보유 세션이 사라지거나(tmux 를 못 읽으면 유지) 만료되거나 관리자가 회수(`DELETE /api/authz/leases/{id}`)하거나 근거 grant 가 회수되면 사라진다. 주체당 분당 30회, 모든 변경은 감사된다(사유 문구는 길이만). 사람은 lease 에 막히지 않고, 남의 lease 경로에서 쓰면 감사 한 줄과 `lease_notice` 이벤트만 남는다.
- **lease 강제 (`VT_AUTHZ_ENFORCE=lease`, 기본 꺼짐).** 켜면 FarShell 이 대신 하는 쓰기 — `git stage`·`unstage`·`commit`(스테이지된 모든 경로), 세션 작업 폴더로 가는 업로드·파일 삽입·peer 파일 수신, 위임 spawn 의 작업 폴더 — 가 사람이 아닌 호출자에게 남의 lease 경로에서 403 `lease_conflict` 로 막힌다. 꺼져 있으면 모든 응답이 그대로다. **에이전트가 자기 도구로 직접 쓰는 것과 같은 사용자의 다른 프로세스는 막지 못한다 — lease 는 권고이며 잠금이 아니다.**
- **위임 자식의 lease (`lease` 켜짐).** 같은 폴더 자식은 부모가 그 폴더에 가진 lease 를 함께 쓰고(부모를 갱신·놓으면 따라간다), worktree 로 띄운 자식은 새 worktree 경로에 자기만의 exclusive write lease 를 서버가 발급받는다(부모의 원래 폴더 lease 는 상속하지 않는다). 위임이 닫히면 자식 몫이 함께 놓인다.
- **회수 saga (`lease` 켜짐).** grant 회수·비상 정지·호스트 `deny-*` 뒤에 `mark_revoking → close_streams → drop_queued → cancel_messages → close_delegations → release_leases → verify → mark_revoked` 를 돈다(`~/.vt/authz/sagas.json`, 단계마다 멱등). 서버가 도중에 죽어도 다음 시작과 30초마다 이어서 처리하고, 확인에서 남은 것이 보이면 처음부터 다시 돈다. 이후 기능이 `saga.register()` 로 단계를 더한다.
- **`fsh lease guard install|uninstall|status` — 선택 설치 pre-commit 훅.** `fsh lease check --staged` 로 남의 lease 파일이 든 커밋을 멈추고 보유자 닉네임과 파일 목록을 보인다. 기존 pre-commit 훅은 덮지 않고 `pre-commit.fsh-chained` 로 옮겨 먼저 실행하며 uninstall 이 되돌린다. 서버에 닿지 못하면 경고 한 줄만 내고 커밋은 통과시키고 `~/.vt/authz/guard-skipped.log` 에 시각·사유·파일 개수만 남긴다. 기계 토큰을 쓰지 않고 경로는 명령 인자가 아니라 본문으로만 간다. `git commit --no-verify` 로 건너뛸 수 있다. `fsh doctor` 가 활성 lease 수·차단 여부·이 저장소의 guard 상태·끝나지 않은 회수 정리를 보여 준다.
- **pair — 두 세션이 한 작업 묶음을 driver/navigator 로 함께 (`VT_AUTHZ_ENFORCE=pair`, 기본 꺼짐).** `POST /api/pairs`(만들기: 사람, 또는 `pair.manage` 를 가진 에이전트)·`/{id}/code`·`/join`·`/{id}/status`·`GET /api/pairs`·`/{id}/handoff`·`/{id}/handoff/accept`·`DELETE /{id}`, `fsh pair start|code|join|status|handoff|accept|end|revoke [--verify]`, MCP `pair_create`·`pair_join`·`pair_status`·`pair_handoff`·`pair_accept`(서버가 pair 를 켠 것을 `whoami` 가 알릴 때만 보임), `fsh doctor` 의 pair 줄. **마스터 스위치가 꺼져 있으면 모든 pair 라우트가 409 `pair_disabled` 이고 그 밖의 어떤 응답도 바뀌지 않는다.** pair 는 주체가 아니라 사람이 한 번 승인하는 grant 묶음이다.
- **pair 절차.** 코드는 Crockford base32 8자(`ABCD-EFGH`)와 두 단어 확인 문구, 5분·1회용, 시작자당 시간당 10개. 같은 pair 에서 대기 중인 코드는 그대로 다시 주고(멱등), 같은 시작자가 다른 묶음으로 다시 만들면 이전의 합류 전 pair 와 코드는 폐기된다. 틀린 코드 5번이면 대기 중인 코드가 폐기된다. 베어러 토큰은 없다 — 합류자는 자기 검증된 신원으로 `status` 를 읽어 결과를 안다. 승인은 승인함의 새 종류 `pair`(`pq-…`) 하나에서 사람이 한 화면으로 한다: 묶음을 말로 쓴 요약, 두 확인 문구, 역할별 프리셋, 요청한 elevated 항목(raw 입력·세션 관리·릴레이·브라우저 js/민감)을 명시로 체크해야만 주고 체크가 있으면 재인증(elevated 세션)이 필요하다. 에이전트는 승인할 수 없다. 이후 권한을 넓히려면 새 승인이다. `pair.manage` 는 pair 가 켜진 서버에서만 `request_access` 로 요청할 수 있다.
- **pair 역할·handoff·관계.** 역할은 driver(「운전」: 보기·읽기·메시지·파일 읽기 + 한 줄 입력·파일 쓰기·위임 spawn)와 navigator(「협업」) 둘이고 driver 는 언제나 정확히 한 명이다(브라우저 부분은 중개가 생길 때까지 뺀다). handoff 는 driver 가 제안하고 navigator 가 수락하면 저장소 락 아래에서 역할·grant·lease 가 한 번에 바뀌고 세대 번호가 오른다. 2분 안에 수락하지 않으면 원래대로이고, 운전대를 쥐지 않은 사람은 수락 없이 가져갈 수 있다. 활성 pair 의 구성원끼리는 별도 승인 없이 메시지를 보내고(`msg` 관계 `pair`), 같은 pair 구성원의 non-exclusive write lease 는 서로 충돌하지 않는다. pair 가 준 grant 는 공유 정책 상한을 따로 겹치지 않는다(역할이 상한).
- **pair 끝내기와 회수 saga.** 명시적 종료, 사람의 회수(권한 화면에서 pair grant 하나만 회수해도 pair 전체), 유휴(`VT_PAIR_IDLE_MIN`, 기본 120분 — 구성원 세션의 활동도 센다), 구성원 세션 소멸, 최대 8시간, 비상 정지. 끝나는 순간 grant 가 `revoking` 이 되어 엔진이 거부하고 lease 가 놓이며, saga 단계 `pair_grants`·`pair_leases`·`pair_messages`·`pair_delegations`·`pair_verify`·`pair_finalize` 가 구성원 간 대기 메시지·큐 항목, pair 중에 만든 위임을 정리하고 확인한다(멱등, 크래시 후 이어서). 감사에는 개수·상태·세대만 남고 세션 이름·경로·코드·확인 문구는 남지 않는다. 같은 uid 의 프로세스가 권한 저장소를 고칠 수 있다는 한계는 그대로다(`docs/ref/auth.md` 「Pairs」).
- **모든 라우트가 인가 분류를 한 표에 선언한다 (`server/authz/route_table.py`, 동작 변화 없음).** HTTP·WebSocket 라우트 247건을 `public`·`human`(승격 표시 포함)·`socket`(소켓 허용표 항목 기록)·`peer`(`peer_svc.NEEDS` 키)·`relay`·`authenticated`(엔진 scope·조건) 중 정확히 하나로 적었다. 새 라우트를 표에 안 적으면 `server/tests/test_authz_route_table.py` 가 앱의 실제 라우트 트리(include 된 라우터·WS·마운트)를 훑어 실패하고, 더할 줄을 메시지로 알려 준다. 표와 실제 관문이 어긋나는 경우(소켓·기계 토큰 허용표가 여는 `human` 라우트, 허용표에 없는 `socket` 라우트, 앱에 없는 라우트를 여는 허용표 줄, `NEEDS` 없는 peer 라우트)도 잡는다. 미들웨어 예외 목록은 `main.AUTH_EXEMPT_*` 상수로 꺼냈다(판정 동일). `docs/ref/auth.md` 에 「Every route declares its authorization class」 절을 더했다.

### Changed

- 기본 브라우저 컨트롤을 FarShell 컨트롤로 바꾼다. 모든 `<select>`는 `ui/select.js`가 자동으로 FarShell 드롭다운(`.vt-dd`, 방향키·Home/End·글자 점프·Esc, combobox/listbox aria)으로 바꾸고 — 네이티브 select는 값·이벤트의 정본으로 숨겨 남아 기존 코드가 그대로 동작한다 — 체크박스는 CSS로 토큰에 맞게 다시 그린다(체크·부분 선택·포커스·비활성). 숫자 입력은 `ui/number-spinner.js`(공용 위치로 이동)로 통일하고 레일 설정의 「최근 종료 표시 개수」도 같은 스피너를 쓴다. `frontend/tests/native-controls.test.js`가 `type="number"`가 다시 늘어나는 것을 막는다. 끄려면 `data-native`.
- Native form controls are replaced by FarShell controls. Every `<select>` is auto-enhanced by `ui/select.js` into a themed dropdown (arrow/Home/End/type-ahead/Esc, combobox/listbox ARIA) while the native select stays hidden as the source of truth for value and events; checkboxes are redrawn with tokens (checked, indeterminate, focus, disabled); number fields all use the shared `ui/number-spinner.js`. A test blocks new raw `type="number"` inputs. Opt out with `data-native`.
- 설정 숫자 입력에 공용 전용 스피너를 적용한다. 범위·간격을 지키는 증감 버튼과 직접 입력·키보드 조절을 제공하며 모바일 버튼은 가로로 배치한다. 음성 최소 작업 시간에도 같은 컨트롤을 사용한다.
- Settings numeric inputs use shared custom step buttons with bounds, step validation, direct editing and keyboard controls. Touch buttons sit side by side; voice minimum-duration inputs use the same control.

- 레일·모바일 세션 메뉴의 공유 설정·권한 진입점을 「공유 및 권한」으로 통합한다. 해당 세션의 직접 권한과 회수를 함께 제공하고 공유 해제는 확인을 거친다. 내부 서브에이전트와 FarShell 위임 터미널을 구분하고, 작업 중 도구 이름에 레이블을 붙이며 중복 작업 위치 메뉴를 제거한다.
- Rail/mobile session menus consolidate sharing and direct session permissions with revocation and confirmed unsharing. Native agent records and FarShell delegated terminals have distinct labels; working tool names are explicit and the duplicate workspace-details action is removed.

- **프리셋의 일부만 덮는 요청 표시를 「… 일부」에서 「… 범위 안」으로 바꾼다.** 영어 화면의 「Part of Control」이 모호해서 「Within Control」로 읽히게 했다.
- **모바일에서 승인 모달이 하단 내비에 가려지지 않고, 설정 홈의 「권한」 줄에 승인 대기 건수가 붙는다.** 승인 모달 안의 「대상」 이름과 id 도 줄을 나눠 붙어 읽히지 않게 했다.

- **거부 기록을 주 감사 체인에서 분리했다.** 정책 거절·속도 제한·잠금·인증 실패는 `~/.vt/audit/denials.jsonl`(0600, 1MB × 3세대, 분당 60줄 + 누락 개수 줄)에 남고, 쓰기 실패는 요청을 막지 않는다. 해시 체인(`authz.jsonl`)에는 허용 판정과 모든 authz·pair·lease·grant 변경(사람의 거절 결정 포함)이 남아 거부 폭주가 정당한 이력을 밀어내지 못한다. 이미 체인에 있는 거부는 옮기지 않는다. `GET /api/authz/audit`·`GET /api/agent/share/audit` 은 둘을 합쳐 읽는다.
- **공용 기계 토큰을 정리한다 (`VT_AUTHZ_ENFORCE=legacy`, 기본 꺼짐).** 켜면 `VT_AUTH_TOKEN` 은 더 이상 API 전체를 여는 열쇠가 아니다. 토큰(Bearer)은 unix socket 이 저장소 안 클라이언트에게 열어 주는 (메서드, 경로) 허용표 안에서만 쓸 수 있고, 그 밖(`/api/sessions/{id}/keys`, `/api/queue` 쓰기, `/api/hosts/*`, 파일·git 쓰기, WebSocket 등)은 403 `legacy_token_scope` 로 소켓이나 로그인을 쓰라고 안내한다. `?token=` 쿼리는 400 `token_query_unsupported`, 토큰 값을 세션 쿠키로 쓰는 방식은 401 `token_cookie_unsupported` 로 받지 않고, 접근 로그는 `token`·`secret`·`password` 류 쿼리 값을 가린다. 웹 앱도 주소창의 `?token=` 을 읽지 않고 지운 뒤 평소 로그인 화면을 보여 준다(이 부분은 플래그와 무관). 로그인한 브라우저·소켓·peer 서명은 그대로다. 꺼 두면 서버는 아무것도 바뀌지 않는다.
- **비밀번호 없이 토큰만 있는 서버는 승인이 필요한 기능을 멈춰 두지 않고 이유를 알린다 (`legacy` 켜짐).** 세션 공유·관계 없는 세션으로의 에이전트 메시지·`fsh host allow-*` 처럼 사람의 승인이 필요한 호출은 403 `approval_unavailable_no_password` 로 답하고(`fsh password` 로 비밀번호를 설정하라는 안내), `fsh doctor` 와 서버 시작 로그가 한 번 알린다. 이미 부여된 권한은 그대로 동작한다. 이런 서버의 서명 쿠키는 더 이상 「사람」이 아니다(사람 전용 라우트 403). 비밀번호도 토큰도 없는 서버는 지금과 같다.
- **`fsh doctor`·`fsh status` 가 범위 밖으로 거절된 토큰 요청을 보여 준다 (`legacy` 켜짐).** 최근 24시간의 거절 수를 경로·user agent 별로 보여 줘서, 다음 릴리스에서 기본값이 바뀌기 전에 어느 외부 스크립트를 소켓이나 로그인으로 옮겨야 하는지 알 수 있다. 이번 릴리스에서 토큰은 여전히 기본으로 받는다(사용만 집계).
- **다른 맥(peer)·중계·호스트 조작을 엔진이 판정한다 (`VT_AUTHZ_ENFORCE=peer`, 기본 꺼짐).** 서명(HMAC)은 어느 맥인지 확인할 뿐이고 무엇을 할 수 있는지는 grant 가 정한다. grant 는 `hosts.json` 의 등급(보기·제어)과 에이전트 메시지 스위치에서 그 자리에서 번역하므로 `fsh host` 변경이 바로 반영되고, 라우트 × 등급마다 응답과 오류 본문이 옛 검사와 같다. 라우트가 필요로 하는 (권한, 조건)은 한 표(`peer_svc.NEEDS`)에 적고, 빠진 라우트는 시험이 잡는다. 열린 터미널 소켓은 입력 프레임마다 권한을 다시 묻고 2초마다 grant 를 읽어, 지우거나 낮춘 맥을 5초 안에 끊는다(relay 소켓은 30초였다). relay 는 허용 목록 규칙을 그룹으로 옮겨 엔진에 묻되 확인 순서(등급 관문 → 허용 목록)와 오류 코드는 그대로다. **제어(control) 등급은 그 맥이 이 맥의 터미널에 명령을 칠 수 있다는 뜻이며 원격 셸과 같다**는 점을 문서에 분명히 적었다.
- **이 서버에서 다른 맥을 조작하는 길은 로그인한 사람만 쓴다 (`peer` 켜짐).** `/api/hosts` 목록, `/api/hosts/{id}/…`(세션 생성·종료·이름 변경, 화면 끊기, 검색, ping), `/api/hosts/{id}/relay/…`, `/ws/hosts/{id}/relay/…`, `/ws/remote/…` 는 지금까지 인증만 되면 기계 토큰과 에이전트도 쓸 수 있었다. 이제 호출자가 `host:<id>` 의 권한을 가져야 한다: 브라우저에서 로그인한 사람은 그대로 쓰고(웹 앱 동작 변화 없음), `fsh`(unix socket)는 목록과 ping 만, 에이전트와 명시한 기계 토큰은 403 `host_access_denied`(WebSocket 은 4003)다. 비밀번호·토큰이 없는 서버의 무인증 호출은 그대로 열려 있다. `?token=` 링크로만 접속한 브라우저는 호스트 전환을 못 쓰므로 비밀번호로 로그인해야 한다.
- **`fsh host allow-control|deny-control|allow-agent|deny-agent` 는 서버에 요청한다 (`peer` 켜짐).** 같은 계정의 프로세스(터미널의 에이전트 포함)가 `hosts.json` 을 직접 고쳐 다른 맥의 접근을 올릴 수 있던 길을 줄였다. 접근을 줄이는 `deny-*` 는 바로 적용하고 감사 기록에 남기며, 늘리는 `allow-*` 는 승인 요청(승인함의 새 종류 `peer`)이 되어 사람이 웹에서 승인해야 적용된다. pane 없는 CLI·에이전트·기계 토큰은 승인할 수 없고, `allow-control` 은 재인증한 사람만 승인한다. 꺼져 있거나 소켓이 없거나 옛 서버면 예전처럼 직접 쓴다(`set_grant_level`/`set_grant_agent` 는 한 릴리스 더 남는다). `fsh host help` 에 설명을 넣었다(ko/en).
- **입력 직전에 권한을 다시 확인한다.** 엔진 켜짐(`VT_AUTHZ_ENFORCE=deleg`·`msg`·`share`)에서, 요청을 받을 때 통과한 판정이 실제 입력 사이에 낡는 경합을 막는다. 위임 지시·결과와 에이전트 메시지가 큐에서 나가기 직전, 그리고 공유 세션 직접 입력(`send_to_session`)이 나가기 직전에 pane 락 안에서 첫 키를 보내기 전에 엔진에 다시 묻는다. 그 사이 grant가 회수되거나 위임이 닫히거나 관계가 사라졌거나 공유가 읽기 전용으로 내려갔으면 아무것도 입력하지 않는다. 큐 항목은 `blocked`(사유 `grant_revoked`·`delegation_closed`·`relationship_gone`, 자동 재시도 없음)가 되고 감사에 내용 없이 남으며, 공유 입력은 403 `grant_revoked`다. 엔진을 못 쓰는 순간에는 닫힌다(큐: 재시도되는 `authz_unavailable`, 공유: 503). 플래그가 꺼져 있으면 예전과 같다.
- **위임 자식의 권한 한계를 명시했다.** 자식 grant는 부모 grant와 요청의 교집합이며(`scopes.child_grants`), 부모가 가졌어도 `browser.js`·`browser.sensitive`·`session.manage`·`relay`·`authz.admin`·`pair.manage`와 raw 입력은 어떤 자식에게도 상속되지 않는다. 자식은 사람에게 묻는 길인 `authz.request`만은 유지하고, 그 요청에는 소속 위임 id가 저장소 필드로 남는다(받은편지함 계보 표시용, API 응답·판정에는 쓰지 않는다). 판정 결과는 바뀌지 않는다.
- **위임 소유 무결성을 굳혔다.** 위임 장부에서 부모-자식 간선(`parent.key`, 채워진 뒤의 `child.key`)과 `id`를 바꾸는 쓰기는 감사하고 거부한다(`edge_immutable`). `send_to_child`·`close`는 그 위임의 엄격한 부모만 할 수 있고(자식 자신·형제·다른 부모의 자식·조부모 불가, 켜짐에서는 엔진 grant와 장부의 부모 키가 모두 맞아야 한다), 부모와 자식이 같은 손상 항목은 없는 위임으로 취급한다. 같은 이름으로 다시 만든 세션이나 이어받은 대화(새 세션)는 `session_created`가 달라 소유를 만들지도 가져가지도 못한다.
- **승인 결정은 먼저 온 쪽이 이긴다.** 엔진 켜짐(`VT_AUTHZ_ENFORCE=share`·`msg`)에서 이미 결정된 요청에 같은 결정을 다시 보내면 처음 결과를 그대로(`replayed: true`) 200으로 돌려주고 grant·감사를 다시 만들지 않으며, 다른 결정(또는 허용 수준이 다른 재요청)은 409 `already_decided`다. 화면 둘이 동시에 눌러도 이긴 쪽은 하나다. 결정된 요청은 10분 동안 해결 기록으로만 남고 그 뒤 정리된다. 거절 쿨다운(5분)은 그대로다.
- **승인자는 요청한 권한을 이미 가진 사람이어야 한다.** 승인 시 요청의 (권한, 조건)마다 승인하는 사람 자신의 판정을 엔진에 묻는다. 재인증하지 않은 사람은 elevated 사유(raw 입력, 쓰기 relay 그룹, 브라우저 JS 등) 요청을 승인할 수 없고(`elevation_required`), 금지 규칙이 승인자를 막으면 403 `approver_lacks_scope`다. 에이전트·훅·로컬 CLI·서비스·peer·기계 토큰은 전과 같이 `human_session_required`다. 켜짐 이전의 판정은 바뀌지 않는다.

- **권한 기록에 승인 경로(`approved_via`)를 남긴다.** 엔진이 쓰는 모든 grant에 `approved_by` 옆에 `manual`(사람이 직접) · `window`(자동 승인 구간) · `system`(엔진 기본 규칙·위임 장부에서 파생) · `migrated`(옛 저장소에서 옮김)를 기록하고, 권한 목록 응답(`approvedVia`)에 보여 준다. 필드가 없는 옛 기록은 `migrated`로 읽는다. 자동 승인 구간으로 승인된 grant는 새 구간을 열거나 늘리는 근거가 될 수 없다는 규칙을 구간 생성 검증 함수에 넣었다(구간 기능 자체는 아직 없다).
- 모바일: 상단 세션 이름이 팝업 대신 하단 「세션」 탭과 터미널을 오가는 탭 전환이 된다. 상단 세션 시트를 없애고 「뷰 편집」(뷰 순서·닫기)을 「세션」 탭으로 옮겨 세션 관리를 한 곳으로 합친다.
- 모바일: 하단 내비의 변경·첨부·설정을 팝업이 아니라 탭 화면으로 그린다 — 상단 바와 하단 내비 사이를 불투명하게 채우고, 슬라이드 애니메이션·반투명 배경·× 버튼·history 항목 쌓기를 없앤다.
- 모바일 상단 바를 다시 보이게 한다(칸 헤더만 숨김).

### Fixed

- 터미널 링크 밑줄이 한글·이모지 뒤에서 왼쪽으로 밀리던 것을 칸 단위로 계산해 고치고, 줄바꿈된 긴 URL을 하나로 잡으며, `~/` 경로를 홈 기준으로 연다(`/api/fs/roots`에 `home` 추가).
- **읽을 수 없는 권한 저장소를 빈 파일로 덮어 모든 권한이 사라지던 문제.** `~/.vt/authz/*.json`과 옛 `agent_grants.json`이 깨지거나 읽히지 않으면, 그 파일을 바꾸는 변경은 이제 503 `store_unreadable`로 거부된다(같은 트랜잭션의 다른 문서도 저장하지 않는다). 손상 파일은 지우지도 고치지도 않고, 내용이 같은 복사본(`<이름>.corrupt-<id>`)을 한 번만 남긴다. 읽기는 전과 같이 fail closed다. `fsh migrate-auth --status`가 「저장소 읽기 불가」 줄로, `fsh doctor`가 실패 항목으로 알려 준다. 파일을 고치거나 `fsh migrate-auth --restore <ts>`로 되돌리면 다음 변경부터 다시 쓸 수 있다.

## [2.4.0] — 2026-10-15

> 우측 패널(소스 컨트롤·파일·첨부·포트·사용량·상단 메뉴)을 다듬고, 에이전트 상태 판정의 구멍(완료 확인·질문 만료)을 메운 릴리스다. 상태 줄과 dock에서 이 기계의 CPU·RAM·네트워크를 볼 수 있고, 포트 노출을 일시 닫거나 새 주소를 받을 수 있다.

### Added

- **시스템 사용률(CPU·RAM·네트워크)**. 상태 줄에 CPU / RAM / NET 칩(3초마다 갱신, 80% 넘으면 주의·90% 넘으면 위험 색)이 생기고, 누르면 dock의 「시스템」 탭이 열려 막대와 최근 2분의 흐름을 보여준다. 서버는 `GET /api/system/stats`로 이 서버가 도는 기계의 값을 낸다 — 새 의존성 없이 macOS는 `host_statistics`·`vm_stat`·`netstat -ib`, Linux·WSL2는 `/proc`을 읽는다(읽지 못한 항목은 칩을 숨긴다). 호스트 전환 화면에서는 relay로 그 맥의 값을 가져온다. 파서는 실제 명령 출력 샘플로 테스트하며, Linux·WSL2 경로는 샘플 기반이다.

- **파일 창의 「떠 있는 창」 전환 버튼**. 파일 창 머리줄의 버튼 하나로 위쪽에 붙은 시트와 끌어서 옮기고 크기를 바꾸는 떠 있는 창을 오간다(설정 → 모양의 `viewer.surface`와 같은 값이라 설정에서도 바뀐다). 떠 있는 창의 위치·크기는 기억한다.

- **우측 패널 개선**. 소스 컨트롤에 깃 그래프(부모·브랜치 이름표)와 브랜치 선택(읽기 전용, 기본은 현재 브랜치), 파일 탭의 하위 2단계 미리 불러오기(`/api/fs/tree?depth=`), 첨부의 직접 그린 체크박스와 전체 선택, 포트의 열 맞춘 표와 노출 관리(접근 방식 변경·일시 닫기·새 주소 받기, `POST /api/ports/{port}/share/pause|resume|refresh-url`, `fsh tunnel unexpose --keep-policy`), 사용량 카드의 재인증 버튼(새 터미널에서 `clauth login <프로필>`/`codex login`). 상단 탭은 전부 SVG 아이콘이다.

- **에이전트 간 메시지 권한을 엔진으로 옮길 수 있다(`VT_AUTHZ_ENFORCE=msg`, 기본 꺼짐)**. 켜면 보낸 세션은 본문의 `pane`/`tmux` 주장이 아니라 인증된 호출자(unix socket peer 또는 검증된 pane)로 정해지고, 확인할 수 없는 호출은 403 `identity_unverified`가 된다. 위임 부모↔자식과 같은 부모의 형제(열린 위임만)는 승인 없이 보낼 수 있고, 그 밖의 세션 앞으로는 사람이 승인하기 전까지 202(`pending`)로 멈춘다 — 요청은 공유 세션 승인함에 나타나고, 승인하면 (보낸 세션→받는 세션) 한 쌍의 권한이 생기며 철회하면 다시 보류된다(거절은 5분 쿨다운). MCP `send_message`와 `fsh msg send`는 "승인 대기 중 — 승인되면 같은 호출을 다시 하세요"를 보여 준다. 다른 Mac에서 온 메시지는 `hosts.json`의 등급과 `fsh host allow-agent` 스위치를 엔진이 같은 결과로 판정하고, 분당 20건·대화당 10 hop 상한도 그대로다. 감사는 해시 체인 로그에 글자 수와 sha8만 남긴다. 꺼 두면 아무것도 바뀌지 않는다.

- **에이전트 위임 권한을 엔진으로 옮길 수 있다(`VT_AUTHZ_ENFORCE=deleg`, 기본 꺼짐)**. 켜면 하위 세션 만들기(열린 3개·깊이 1·분당 5회·`VT_AGENT_SPAWN`)와 부모의 지시·닫기, 자식의 보고를 `server/authz/` 엔진이 판정하고 감사는 해시 체인 로그에 남긴다(작업 지시·보고 내용은 길이와 sha8만). `~/.vt/delegations.json`은 소유 원장으로 계속 쓰고 거기서 부모→자식 `deleg.control`, 자식→자신 `deleg.report` grant를 파생하므로 플래그를 끄면 곧바로 이전 동작으로 돌아간다(끈 사이의 변경은 다시 켤 때 이어받는다). 켠 상태에서만 달라지는 것: 명시한 `cwd`와 워크트리 기준 저장소가 열람 경계(`VT_BROWSE_ROOTS`) 밖이면 403 `cwd_outside_roots`, 안전 모드(`VT_SAFE_MODE`)에서는 하위 세션을 만들 수 없다(403 `safe_mode`), 엔진·감사 장애는 503으로 닫힌다. `fsh delegate close`는 서버(unix socket, 주체 `cli`)를 거친다 — 닫기만 허용되고 서버가 안 떠 있을 때만 직접 쓴다. 자식이 부모의 폴더 권한을 공유 참조하거나(워크트리 없이) 새 워크트리 경로에 자식 전용 권한을 받는 규칙을 기록하고 부모 권한이 사라지면 함께 회수하지만, 강제는 파일 lease를 넣을 때 한다. 엔드포인트와 상태 코드는 그대로다.

- **공유 세션 권한을 엔진으로 옮길 수 있다(`VT_AUTHZ_ENFORCE=share`, 기본 꺼짐)**. 켜면 에이전트가 공유 세션을 읽고 쓰는 판정(grant × 공유 상한 × 분당 한도), 보류 요청·거절 쿨다운(5분)·승인·철회와 감사를 `server/authz/` 엔진이 쥔다. 상태는 `~/.vt/authz/{grants,approvals,shares,meta}.json`, 감사는 `~/.vt/audit/authz.jsonl`(hash chain, 입력·화면 내용은 기록하지 않고 성공한 읽기는 주체·세션당 10분에 한 줄)이다. 옛 `agent_grants.json`·`agent_access.log`는 같이 써서 플래그를 끄면 곧바로 이전 동작으로 돌아가고, 끈 사이 옛 코드가 바꾼 권한은 다시 켤 때 이어받는다. 공유 정책의 진실은 `shares.json`이 되고 tmux `@fsh_share_*`는 표시용 미러라서, 손으로 고쳐 어긋나면 낮은 등급을 쓴다. 엔드포인트와 상태 코드는 그대로이고 읽기·쓰기·승인·철회 응답에 `grantId`가 붙는다. 결정·철회·공유 지정은 감사 기록을 못 쓰면 503 `audit_unavailable`로 멈춘다. 꺼 두면 아무것도 바뀌지 않는다. 공용 기계 토큰으로 직접 닿는 라우트(H1)는 이 단계에서 막지 않는다.

- **unix socket 인증 경로(병행)**. 서버가 `~/.vt/run/fsh.sock`(디렉터리 0700, 소켓 0600)에서도 듣고, 연결의 peer uid/pid를 커널에서 읽어 호출자를 정한다(macOS `LOCAL_PEERCRED`·`LOCAL_PEERPID`, Linux `SO_PEERCRED`). pane 안이면 agent(훅이면 같은 agent에 `via=hook`), 그 밖은 local(`cli` 또는 `svc:<이름>`)이며 사람(human)이 되는 길은 없다. 시작할 때 자기 자신에게 붙어 peer pid를 검증하고 틀리면 소켓을 열지 않는다. MCP·훅·클립보드·음성·`fsh manage`·`fsh`는 소켓을 먼저 쓰고 없으면 `VT_AUTH_TOKEN`으로 내려간다(`VT_AUTHZ_SOCKET=0`이면 소켓을 건너뜀). 소켓으로 열린 경로는 `API.md` «Unix socket» 표의 것뿐이다. `fsh doctor`·`fsh status`가 소켓 상태와 최근 24시간 토큰 사용 수를 보여 준다.

- **노출 포트 자동 재노출**. `fsh tunnel expose`가 「기간이 끝나거나 재부팅해도 자동으로 다시 열까요?」를 묻고(`--auto-renew`/`--no-auto-renew`로 생략, 터미널이 아니면 끔), 웹 포트 패널의 공개 대화상자에도 같은 선택이 생겼다. 켜면 만료 시각에 내리지 않고 고른 기간만큼 연장하며(접속 코드·로그인 기기 유지), 재부팅이나 `fsh stop`으로 터널이 사라지면 서버가 1분 안에 다시 연다(익명 터널은 새 주소, URL 변경 훅으로 알림). 지금까지는 30일이 최대였고 재부팅하면 정책만 남고 터널은 돌아오지 않았다. 나중에 바꾸려면 `fsh tunnel auto <port> on|off` 또는 터널 행의 「자동 켜기/끄기」. 모든 모드에서 고를 수 있고 기본은 끔이다.

- **세션 레일 계보선과 수동 정렬**. 위임 하위 세션이 부모 밑에 붙고, 부모 상태색 레인에서 갈라진 가지로 그려진다(보고하면 완료색으로 합쳐짐, 실패는 오류색, 닫힌 하위는 「닫힌 하위 N」으로 접힘). 「세션」 머리에서 이름순·수동을 고르고, 수동이면 끌어서 또는 행 메뉴 위로·아래로 이동으로 순서를 바꾼다(부모와 자식이 한 덩어리). 하위 행 메뉴에 보고 보기·부모 세션으로 이동·위임 닫기. 계보는 서버 위임 장부 기준이라 에이전트가 tmux 옵션을 바꿔도 트리가 바뀌지 않는다. 폰 Fleet도 같다.

- **에이전트 위임(하위 세션)**. 에이전트가 MCP `spawn_session`으로 하위 세션을 만들어 일을 맡기고, 결과를 `[위임 결과 …]` 큐 입력으로 돌려받는다(`report_back`, 보고 없이 턴이 끝나면 Stop 훅의 마지막 응답, 승인 대기, 세션 소멸). 소유는 서버 장부(`~/.vt/delegations.json`)의 세션 식별자로만 판정하고, 깊이 1·열린 자식 3개·분당 5회로 제한한다. 자식은 서버가 고른 명령으로 기본 권한 모드로 뜬다(부모의 권한 우회를 물려주지 않는다). `send_to_child`, `close_delegation`, `list_delegations`, `fsh delegate`. 끄려면 `VT_AGENT_SPAWN=0`. 레퍼런스 11곳을 조사했다(기록은 로컬 전용).

### Changed

- **파일 뷰어가 이름을 모르는 도구의 상태 디렉토리도 막는다**. 지금까지는 `.ssh`·`.claude` 같은 이름을 하나씩 거부 목록에 올려야 했고, 목록에 없는 도구의 `.도구이름/.auth.json`은 열렸다. 이제 열람 루트 아래의 `.`로 시작하는 디렉토리는 허용 목록(`.github`·`.gitlab`·`.vscode`·`.devcontainer`·`.husky`·`.storybook`·`.circleci`·`.changeset`·`.worktrees`)에 없으면 거부하고, 파일 트리와 검색에서도 감춘다. 루트 경로 자체와 그 위쪽(예: 점 디렉토리 안의 `VT_BROWSE_ROOTS`, 자동 추가되는 `~/.worktrees` 루트)은 검사하지 않는다. `.git/` 안의 파일도 이제 열리지 않는다. `.gitignore` 같은 점 파일은 그대로 열린다.

- **권한 어휘를 67개에서 scope 17개 + 조건으로 줄였다**. 권한 엔진(`server/authz/`)이 이름을 잘게 나누는 대신 scope는 「어떤 종류의 힘」(`session.view`·`session.read`·`session.input`·`session.manage`·`msg.send`·`deleg.spawn`·`deleg.control`·`fs.read`·`fs.write`·`browser`·`browser.js`·`browser.sensitive`·`relay`·`authz.request`·`authz.admin`·`pair.manage`·`agent.report`)만 가리키고, 세부는 조건(`modes`·`ops`·`groups`·`role`)이 가진다. 조건이 없으면 가장 좁은 기본값(한 줄 입력, 관리 없음, relay 그룹 없음, 파일 쓰기만, 브라우저 js 제외)을 쓰고, 판정 지점이 scope가 요구하는 조건 값을 넘기지 않으면 모르는 scope처럼 **거부**한다(시험이 모든 호출 지점을 대조). 재인증(elevated) 승인은 이름이 아니라 (scope, 조건)으로 정한다: raw 입력, 쓰기·입력 relay 그룹, 브라우저 js·민감 조작, peer의 보기·읽기 초과, 원격 위임. 승인 화면에는 프리셋 4개(보기·협업·운전·제어)만 보인다. 주체는 9종에서 5종(`human`·`local`·`agent`·`peer`·`legacy_token`)이 됐다: CLI·서비스·훅이 `local`(속성 `name`=`cli`/`svc:<이름>`)이나 훅이 붙은 `agent`(`via=hook`)로 합쳐지고 pair·무인증은 주체가 아니다. 저장소의 옛 이름 grant·승인은 읽을 때 고정 표(`LEGACY_TO_COARSE`)로 변환하고 문서를 쓸 때 새 형태(`schema: 2`)로 저장하며, 처음 덮어쓰기 전에 `pre-schema2` 백업을 만든다. 감사 체인의 과거 기록은 바꾸지 않는다. `fsh migrate-auth --status/--verify`가 스키마를 보고, 되돌릴 때는 커밋을 되돌린 뒤 `--restore <ts>`를 쓴다. 플래그를 끈 기본 동작과 공개 API·상태 코드는 그대로이고, 지금 닿는 판정은 바뀌지 않는다(특성 matrix 차이 0). 닿지 않던 곳만 좁아졌다: 사람 기본에서 `browser.sensitive` 제외, 에이전트 기본은 자기 세션의 보기·읽기·한 줄 입력뿐(관리·raw는 명시 grant).

- **tmux attach/detach 알림이 토큰을 URL에 싣지 않는다**. `server/hooks/tmux_client_notify.sh`가 curl 인자에 `?token=`을 붙여 `ps`와 접근 로그에 기계 토큰이 보였다. 이제 소켓을 쓰고, 소켓이 없으면 `Authorization` 헤더를 curl 설정(`-K`, 프로세스 치환)으로 넘겨 argv에 값이 없다. 저장소 안 스크립트가 curl 인자에 토큰을 싣지 않는지 시험이 지킨다.

- **개인 값 가드가 기록 문서와 개인 단어까지 막고, 켜져 있는지 알려 준다**. 지금까지 가드(`scripts/guard_personal.py`)는 클론마다 `core.hooksPath`를 손으로 켜야 했고 아무도 켜지 않아서, 조사 노트·계획서·개인 식별 값이 커밋에 섞여 GitHub까지 올라갔다. `install.sh`가 git 클론이면 훅을 켜고, `fsh doctor`가 꺼져 있으면 경고한다. 가드는 새로 들어오는 `research_notes/`·`reports/`·`docs/` 허용 폴더 밖 파일·`docs/ref/*-plan.md`·`docs/ref/references.md`·루트 `*_DESIGN.md`를 이름으로 막고, 저장소 밖 `~/.vt-guard-words`(줄마다 하나, 대소문자 구분·단어 경계)에 적은 조직·프로필·기기 이름이 추가된 줄이나 파일 이름에 있으면 막는다. 출력에는 그 단어를 다시 싣지 않는다. `AGENTS.md` 계약 13이 `docs/ref/`에는 현재 동작만 두라고 정한다.

### Fixed

- **답을 안 한 질문이 시간이 지나면 「유휴」로 바뀌던 것**. 서버가 훅 유실을 가정해 waiting을 2분 뒤 working으로, 15분 뒤 idle로 만료시켜서, 사람이 선택지 질문에 17분 넘게 답하지 않으면(실서버 Final 세션) 화면은 질문인데 상태는 유휴였다. 이제 만료 직전에 그 세션의 tmux 화면을 읽어(보이는 영역의 마지막 14줄) 질문이 아직 떠 있으면 대기를, 작업 표시가 있으면 작업 중을 유지하고, 작업 중인데 질문이 떠 있으면 대기로 올린다. 서버를 재시작해 메모리가 비었거나 훅을 놓쳐 서버가 모르는 세션이 질문을 띄우고 있어도 화면을 보고 대기로 되살린다(30초 간격, Claude·Codex). Claude 2.1.299의 선택지 안내 문구(`Enter to select · Tab/Arrow keys to navigate`)를 감지 패턴에 추가했다.

- **파일 창 아래 터미널의 일부가 검게 남던 것(보정)**. 파일 창이 겹친 가로 범위의 터미널 아래쪽(Claude Code 입력 상자의 테두리선 등)이 갱신되지 않고 비어 보이는 증상이 실사용에서 나왔다(터미널 내용은 멀쩡하고 화면 그리기만 어긋남). 원인은 확정하지 못했고, 파일 창이 열리고·전환되고·움직이고·크기가 바뀌고·닫힐 때 모든 터미널의 글리프 캐시를 비우고 전체 행을 다시 그리게 했다.

- **완료를 확인해도 「완료 · 확인하지 않음」이 계속 되살아나던 것**. 확인(세션 클릭)이 브라우저 메모리에서만 done을 idle로 내려서, 서버의 done(30분 TTL)이 다음 스냅샷(15초 하트비트)으로 돌아오면 idle→done 전이로 읽혀 완료와 확인하지 않음이 다시 붙었다. 이제 확인이 `POST /api/agent/ack`로 서버에도 전해져 done을 idle로 내리고 모든 기기가 같은 상태를 받는다(사람의 브라우저 세션만 호출 가능, 작업 중인 세션은 건드리지 않음).

- **우측 패널 버그**. 포트 목록의 「노출 중」 구역이 2초마다 깜박이던 것(두 요청을 함께 받아 구조가 같으면 숫자만 바꾼다), 좁은 화면에서 파일 창이 dock 밑으로 파고들던 것, 커밋 diff의 「‹ 커밋으로」가 파일 경로 헤더와 겹치던 것, 가로 스크롤하면 diff 줄 배경색이 끊기던 것, 음성 버튼이 겹친 hover 배경 때문에 가운데만 밝아지던 것, 코덱스의 7일 한도가 「5h」로 표시되던 것(창 길이로 이름을 붙인다), 코덱스 토큰이 만료되면 카드가 사라지던 것.

- **`fsh tunnel list`가 macOS에서 정책 2개 이상이면 행을 못 그리던 것**. 줄바꿈이 든 정책 목록을 `awk -v`로 넘기면 macOS 기본 awk가 프로그램 전체를 포기했다. 환경변수로 넘긴다.

- **새 터널 주소가 늦게 열리면 URL 훅이 영영 게시를 못 하던 것**. 훅은 죽은 주소를 올리지 않으려고 `start`에서 약 60초 동안 주소가 응답하는지 확인하는데, 그 안에 열리지 않으면 게시를 건너뛰고 다시 시도하는 곳이 없었다. 실제로 새 quick tunnel이 62초 뒤에야 열려 새 주소가 게시되지 않았다. 이제 `start`에서 건너뛰면 백그라운드 재시도(`fsh tunnel __hook-retry`)가 15초마다 최대 40번(약 10분) 확인하다가 열리면 한 번 게시한다. 그 사이 주소가 바뀌면 옛 주소는 버리고, 재시도는 한 번에 하나만 돌며 `fsh stop`이 함께 내린다. `VT_TUNNEL_RETRY_TRIES`·`VT_TUNNEL_RETRY_INTERVAL`로 조절한다. 도움말(한국어·영어)과 `docs/ref/tunnel.md`에 설명을 더했다.

- **훅 설치가 설정 파일의 심볼릭 링크와 권한을 망가뜨리던 것**. `fsh hooks install`/`uninstall`과 MCP 쓰기가 설정 파일(`settings.json`, `config.toml`, `hooks.json`)을 임시 파일로 바꿔치기해, dotfiles나 계정 폴더가 공유 파일을 심볼릭 링크로 걸어 둔 경우 링크가 일반 파일로 바뀌고 원본은 낡은 채 남았다. 훅 쪽은 원래 0644였던 파일도 0600으로 바꿨다. 쓰기를 `server/config_io.py` 한곳으로 모아 링크 끝의 실제 파일을 쓰고, 권한을 물려받고, `fsync` 뒤에 교체하고, 락 이름을 실제 파일 기준으로 정하고, 읽은 뒤 파일이 바뀌었으면 쓰지 않고, 오래된 임시 파일을 치운다. 하드링크는 안전하게 쓸 수 없어 거부하고 이유를 알린다. CRLF·BOM 보존은 하지 않는다. (설계: `docs/plan-2.4/60-magpie-candidates.md`)

- **세션 상태가 엉뚱한 세션에 붙거나 옛 상태가 이기던 것**. tmux 세션마다 그 pane을 지금 가진 에이전트 세션 하나(소유자)만 상태를 낸다. `/clear`·`--resume`·재실행으로 새 세션이 열리면 옛 세션은 은퇴하고, 그 늦은 훅은 무시한다. 예전엔 한 세션에 엔트리가 셋까지 쌓여 옛 `done`이 지금의 `working`을 이겼다(실서버). 소유자가 아닌 session_id의 훅(같은 pane을 물려받은 `claude -p` 같은 자식)은 상태·큐·음성을 건드리지 않는다. `SessionEnd`는 완료가 아니라 반납이라 `/clear`가 「완료」 배지와 큐 투입을 만들지 않는다. 설치기가 `SessionEnd`·`UserPromptSubmit`도 관리한다(`fsh hooks install` 다시 실행).

- **질문이 떴는데 대기 상태가 안 뜨거나 바로 풀리던 것**. Claude `AskUserQuestion`·`ExitPlanMode`의 PreToolUse에서 바로 대기로 올리고, 대기는 그 도구의 post(같은 `tool_use_id`)·다음 프롬프트·Stop·사람 입력으로만 풀린다. 서브에이전트(`agent_id`)나 병렬 도구의 이벤트는 대기를 풀지 않고, 서브에이전트 도구는 끝난 세션을 다시 작업 중으로 만들지 않는다. 화면 감지·중단 문구·입력 해제·TTL 전이도 15초 하트비트를 기다리지 않고 바로 화면에 간다.

- **같은 pane을 물려받은 프로세스의 훅이 세션 상태를 바꾸던 것**. 훅이 자기 pid를 보내고, 서버가 프로세스 표로 그 위의 에이전트가 정말 그 pane의 포그라운드 대화형 프로세스인지 대조한다. Bash 도구나 MCP가 띄운 `claude -p`는 소유권을 가져가지 못하고, 데몬처럼 pane 밖에서 돈 훅은 pane 주장을 버린다. 확인된 에이전트는 비정상 종료로 남은 옛 상태를 바로 넘겨받는다. `TMUX_PANE`이 없는 Claude 훅(데스크톱 앱·IDE)은 같은 폴더의 세션에 붙이지 않는다. 백그라운드 Claude 세션(`CLAUDE_JOB_DIR`)의 훅은 보내지 않고, 늦게 도착한 이벤트는 버린다.

- **이름을 바꾸거나 닫은 세션, 다른 세션으로 옮겨 간 화면의 상태**. tmux 훅이 올 때마다 엔트리가 tmux 세션 id로 이름 변경을 따라가고, 닫힌 세션의 엔트리는 지운다(같은 이름의 새 세션이 옛 상태를 물려받지 않는다). 웹 터미널의 tmux 클라이언트가 다른 세션으로 옮겨 가면(`detach-on-destroy`, `switch-client`, `prefix s`) 그 화면의 질문·중단 감지가 옮겨 간 세션에 붙는다. 지난 턴의 Claude `Interrupted ·` 줄이 다시 그려져도 지금 작업을 끝내지 않는다.

- **Codex 승인·질문 대기를 pane으로 찾지 못하던 것**. 프로세스로 확인된 Codex 훅(`codex --no-daemon` 등)은 pane으로 세션을 찾고, 확인되지 않으면 같은 폴더에서 Codex가 떠 있는 pane만 후보로 본다. pane 제목의 `Action Required`로 대기를 보강하고, 거절·ESC로 훅 없이 끝난 대기도 제목으로 내린다.

- **초기 번들이 300KiB 상한에 닿아 있던 것**. Vite lib(ES) 모드는 공백·주석을 줄이지 않아 `core.js`에 주석과 들여쓰기가 그대로 실렸다. 산출 청크마다 esbuild로 공백·주석만 걷는 단계를 더해 초기 페이로드가 307KB에서 253KB로 줄었다(`shell.js` 220→168KB, `voice.js` 42→32KB). 식별자는 그대로 두고 소스맵은 이어 붙인다.

- **큐·에이전트 메시지의 여러 줄 지시가 첫 줄에서 제출되던 것**. 자동 입력(큐, 대상 지정 음성, 원격 입력)이 `send-keys -l` 대신 tmux 버퍼 붙여넣기(`paste-buffer -p -r`)로 들어가고, 200ms 뒤 Enter를 따로 보낸다. 같은 pane에 쓰는 자동 입력은 pane별 락으로 직렬화한다.

- **큐 투입이 사람의 입력에 끼어들던 것**. stop 뒤 무조건 3초를 기다리던 대신, 그 세션에 최근 사람이 입력했으면 자동 투입을 미루고 재시도한다. `send_to_session`도 이때 409 `target_human_typing`을 낸다.

- **닫힌 세션의 마지막 훅이 다른 세션 상태로 기록되던 것**. 훅이 보고한 pane이 이미 없으면 cwd로 대신 찾지 않는다(`pane_resolve` `pane-gone`). 하위 세션을 닫자 같은 폴더의 부모가 `done`이 돼 큐가 부모 셸에 입력되던 문제였다. 예전 계약(`test_unknown_pane_id_falls_back_to_cwd`)을 뒤집었다.

- **큐 자동 투입 예약이 버려지던 것**. 예약을 서버 전체에 하나만 두던 것을 세션별로 나눴고, 워커 스레드에서 부른 예약도 서버 루프로 넘긴다(`schedule_drain_threadsafe`). 점검 루프는 세션을 지목한 `pending` 항목이 있는데 그 세션이 확실히 쉬고 있으면 다시 흘린다.

- **큐 항목 안정성**. 전송 중 항목을 `sending`으로 자리에 남겨 삭제를 거부한다(409 `item_sending`). 일시적인 이유로 막힌 항목은 백오프(5초부터 2배, 최대 5회)로 자동 재시도하고, 다 쓰면 Web Push로 알린다. 오래 멈춘 전송과 재시작으로 끊긴 전송은 중복 투입을 막으려고 재시도 없이 막아 둔다. 상태 전이를 `~/.vt/queue_transitions.jsonl`에 남기고 `fsh queue log`·`GET /api/queue/transitions`로 본다. `fsh queue run`은 서버가 떠 있으면 서버에 맡긴다.

- **dock의 마이크·STT 버튼 중복**. 별도 「STT」 버튼을 없애고 마이크 버튼이 상태를 겸한다: 준비 필요·진행 중·실패일 때만 모서리에 점이 붙고(`data-voice-state`), 툴팁·`aria-label`에 상태가 들어간다. 음성 상태 패널은 마이크 버튼을 길게 누르거나 우클릭, 또는 팔레트 「음성 입력 상태」로 연다(녹음을 시도하면 지금처럼 자동으로 열린다).

- **음성 버튼 시작 흐름과 「다시 보내기」가 영구히 남던 것**. 시작은 STT 상태 확인(GET), 마이크, 입력 대상 순으로 바꿨다(마이크가 없으면 서버 상태를 만들지 않고, 이전 재전송 보관분은 녹음이 실제로 시작될 때만 버린다). 모델이 준비되지 않은 환경은 올리기 요청 없이 안내만 보이고, `GET /voice/stt/status`에 `selected_ready`를 더했다. 재시도는 429·502·503·504와 네트워크 오류만 하고, 다시 보내기는 1회·15초 안에만 남는다.

### Added

- **키보드 입력 경로 통합**. 물리 키와 문자를 분리하고 녹화·최상위 모달의 우선순위를 통일했다. 기기별 바인딩과 Option 문자/Meta 모드를 추가하고 Android sticky 입력·붙여넣기 중복을 수정했다. ADB 실기기 및 자동 검증을 완료했으며 macOS OS 입력 경로 검증은 남아 있다.

- **세션별 음성 입력·응답 읽기**. 녹음 대상을 재전송까지 고정하고 Claude·Codex 완료 음성을 지정한 화면 또는 서버에서 순차 재생한다. 기기 이동·취소·새 세션 기본값과 모바일 설정의 녹음 버튼을 추가하고 중복 로컬 마이크 경로를 제거했다.

- **세션 카드 작업 공간 구분**. 현재 cwd의 Git 구조로 `메인`/`WT`와 작업 공간 루트부터의 경로를 표시한다. Codex·Claude·일반 Git에서 만든 워크트리도 등록 없이 판별하며, 동명 루트는 상위 경로로 구분한다. 레일/Fleet 메뉴와 모바일·선택 카드에서 전체 작업 위치를 조회할 수 있다. 종류 조회 실패는 정상 브랜치·변경량과 구분하고 접근 경계를 재검사한다.

- **MCP 출처 관리·검토형 가져오기·선택형 동기화**. 원본 ID와 소유자·우선순위를 표시하고,
  300초 단회 미리보기 후 원본과 대상 변경을 재검사한다. 새 배포는 기본 꺼짐이며,
  FarShell 배포 대상의 원본 변경만 검토 후 적용한다. 대상 직접 편집은 보존하고 추적을 중단한다.
  설정 상태·독립 검사·실제 실행 상태를 분리하고, 플러그인 MCP는 읽기 전용으로 표시한다.
  OpenCode native 정의 및 JSONC 읽기를 지원하며, 의미를 보존할 수 없는 변환은 거절한다.

- **에이전트 세션 공유** (`server/agent_share.py`, `share_identity.py`, `routes/agent_share.py`,
  `server/mcp_farshell.py`). 에이전트는 세션을 만들 수 없다 — 사용자가 평범한 tmux 세션에 닉네임과 모드
  (`read`/`readwrite`)를 붙여 공유하면(tmux 옵션 `@fsh_share_nick`·`@fsh_share_mode`, 세션 목록의 `share`
  필드, 기존 `list-sessions` 호출에 합쳐져 tmux 호출 추가 없음) 에이전트가 MCP 도구
  `list_shared_sessions`·`read_session`·`send_to_session`으로 읽고 입력한다.
  권한은 에이전트 세션 A와 공유 세션 S의 `#{session_id}`+`#{session_created}`에 묶여(이름 변경에 안전, 같은
  이름으로 다시 만든 세션은 상속 못 함, `/new`·`/clear`·CLI 재시작에도 유지) 읽기와 쓰기를 따로 승인하며
  유효 권한은 min(허용, 현재 공유 모드)다. **승인·공유·철회는 브라우저 로그인 세션 쿠키만** 받는다
  (`auth.request_kind`·`require_human_session`, 기계 토큰·peer 서명은 403). 호출자는 `TMUX_PANE`·`TMUX`·pid를
  서버가 소켓·pane·부모 프로세스 체인(직접 연결이면 `lsof`로 소켓 소유 pid까지)으로 검증한다. 입력은 `send-keys -l`
  한 줄·4000자·제어 문자 거부, 승인 대기·작업 중인 에이전트 세션과 읽기 전용 공유에는 보내지 않고, 읽기는
  200줄(최대 2000)·64KB, 호출 속도 제한과 감사 기록(`~/.vt/agent_access.log`, 원문 없이 글자 수·sha 8자리)이 있다.
  새 엔드포인트와 `/ws-workspace`의 `agent_share_request` 이벤트는 `API.md`, 설계·한계는
  `docs/ref/terminal.md`. 프런트 UI는 바로 아래 항목.
- **에이전트 세션 공유 프런트** (`frontend/js/share/`, `share-lazy.js`, `shell/rail-data.ts`). 행 메뉴(레일·폰 Fleet 시트)에
  「에이전트와 공유…」「공유 설정…」「공유 해제」「에이전트 권한…」 — 이 맥의 tmux 행에만 들어가고 다른 맥을 보는 화면과
  이름이 `kill` 인 세션에는 없다. 공유 대화상자(닉네임 즉시 검증·409 안내·모드·경고 문구), 공유된 행의 눈/펜 아이콘 +
  닉네임과 요약줄 「공유 · 닉네임 · 모드」(보안 상태라 끄는 설정은 없다), 승인 요청 모달 큐(`agent_share_request`·
  재연결 때 대기 목록 맞춤, 읽기 요청 [거부][허용] / 쓰기 요청 [거부][읽기만 허용][쓰기까지 허용], 기본 포커스는 「거부」,
  뜬 직후 400ms 입력 무시, Esc 는 결정이 아니라 「나중에」), 권한 패널(마지막 사용·쓰기만/전체 철회·최근 기록). 호출은
  쿠키만 보낸다(`?token=`·`Authorization` 이 실리면 서버가 사람 요청으로 인정하지 않는다). 새 `share` 청크 18.6KB,
  초기 페이로드는 300,547 → 302,148B(상한 307,200).
- **Codex 앱의 「Claude 설정 가져오기」가 만든 중복 훅 감지와 `fsh hooks dedupe`** (`server/codex_hooks.py`,
  `bin/fsh`). 가져오기가 `~/.codex/hooks.json`에 FarShell 훅을 `claude` 태그로 복제하면 Codex 세션 이벤트가
  두 번 들어오고 에이전트 라벨이 어긋난다. `fsh hooks status`·`install`·`fsh doctor`가 경고하고
  `GET /api/hooks/status`에 `tools.codex.duplicates`가 추가된다. `fsh hooks dedupe [--dry-run]`은
  `agent_hook.sh` 항목만 지우고(다른 훅·들여쓰기 보존, `.vtbak` 백업, 원자적 쓰기, 멱등) FarShell은
  여전히 `hooks.json`에 쓰지 않는다.
- **개인 값·비밀이 GitHub에 올라가지 않게 막는 가드** (`scripts/guard_personal.py`, `scripts/githooks/`).
  `.gitignore`에 도구가 만든 개인 디렉터리(`.codex/`, `.agents/` 등)·`auth.json`·`.env*`·키·로컬 DB를 더하고,
  pre-commit·pre-push 훅이 `git add -f` 우회와 새 형태를 막는다(경로, 토큰 모양, 이 머신의 실제 홈 경로를
  실행 시점에 비교해 저장소에는 개인 값이 남지 않는다). 켜기: `git config core.hooksPath scripts/githooks`.

### Fixed

- 개인 설정을 기기 종류별 서버 프로필로 유지하고, 저장된 스킨을 화면에 복원한다. 변경한 항목만
  저장해 다른 화면의 최신 설정을 덮지 않는다.
- 인증 만료를 세션 종료로 처리하지 않는다. 로그인 완료 후 저장된 뷰를 복원하고, 재로그인 시
  서버 정본에서 묶음·제목·분할 비율을 되살린다.
- 세션 목록에서 묶음 구성원을 제목 아래 모으고, 레일·Fleet·모바일에서 열린/닫힌 묶음 제목을
  수정할 수 있게 했다. 구성원마다 반복되던 묶음 이름과 워크트리 아이콘은 제거했다.
- 디렉터리·브랜치·변경량과 pane 헤더는 CLI나 생성 태그 대신 활성 tmux pane의 같은 작업 위치
  스냅샷을 쓴다. 조회 실패는 같은 위치의 마지막 성공과 갱신 대기 안내를 보존하며,
  늦게 끝난 HTTP 목록이 새 push를 덮지 않는다. 설계와 검증: [세션 UI](docs/ref/session-ui.md).

- **`fsh restart`를 할 때마다 터널 워치독이 하나씩 늘던 것** (`bin/fsh` `_start_tunnel_watchdog`). pid 파일을
  잃은 상태(다른 환경에서 stop/start 했거나 파일이 지워졌을 때)에서 새로 띄워 같은 터널을 둘이
  감시했다. 이 트리의 워치독이 이미 떠 있으면 그 PID를 다시 기록하고 새로 띄우지 않는다
  (`$VT_DIR/server/…` 절대경로로만 매칭해 다른 인스턴스는 건드리지 않는다).

- 닫은 묶음 기억 정책을 고쳤다. 기억은 최대 10개(오래된 것부터 제거), `tmux_sessions` push마다 이미 종료된 구성원을 정리하고(2명 미만이면 항목 삭제, 빈 목록은 믿지 않음, 원격 칸은 건드리지 않음), 재열기는 attach가 하나라도 성공한 뒤에야 기억을 지운다(전부 실패하면 기억 유지 + 안내, 일부 실패면 그 칸은 빈 칸 + 한 줄 안내).
- agy의 「계획 있음」 배지가 화면에 안 뜨던 것을 고쳤다. 상태 키워드가 배지를 `done`에서만 읽어 `working` 엔트리에 달린 배지를 버렸다. 이제 working 행에도 「계획 있음」/「질문 있음」을 보조 표시로 낸다(상태는 그대로, RailRow·Fleet 공용).
- **계획 화면(`ExitPlanMode`)의 선택지 버튼이 버려지던 것** (`server/agent_status.py`). 훅이 먼저 오고
  화면 선택지가 나중에 오면, 선택지를 채우는 조건이 승인에만 열려 있어 계획 화면의 번호 버튼이 사라졌다.
  승인과 계획 둘 다 화면 선택지로 보강한다.
- **`ESC [ > 4 ; 2 m` 같은 사설 파라미터 CSI가 화면 텍스트에 글자로 남던 것** (`server/agent_prompt_detect.py`).
  agy가 보내는 수정 키 모드 시퀀스가 `>4;2m`으로 남아 줄 머리 문구를 가렸다. CSI 파라미터를 ECMA-48
  범위(`0x30-0x3F`)로 넓혔다.
- **Codex 0.160.0 실화면 측정(2026-10-06)으로 어긋난 감지 4건을 고쳤다** (`server/detect/codex.toml`,
  `server/agent_prompt_detect.py`, `server/agent_status.py`). 승인 거절·작업 중 ESC·질문 overlay ESC는 훅 없이
  `■ Conversation interrupted`만 남아 엔트리가 `working`으로 굳던 것을 `interrupt`로 풀되, 그 줄이 다음 턴
  재그림에 실려 와 실행 중 턴을 `done`으로 끊던 오탐은 `interrupt_stale_after`(문구 뒤에 새 입력/응답 줄이
  있으면 무시)로 막았다. 파일 편집 승인의 2번 `(a)`가 버려지던 `options` 정규식을 한 글자 키로 넓히고, 계획 확인
  overlay의 `1.`~`3.` 선택지를 읽는다(커서 오른쪽 이동 `ESC[nC`는 공백으로 취급). Plan 모드는 Stop 훅이 계획
  확인 화면보다 먼저 와 `done`이 화면 `plan`을 거절하던 것을, 10초 안에 끝난 `done`에 한해 받도록 했다.
  실측 프레임 발췌로 회귀 테스트를 추가했다(`server/tests/codex_0160_frames.py`).

- 레일·Fleet 행의 변경량에서 0인 쪽을 찍지 않는다(`+5 −0` → `+5`). 둘 다 0이면 `파일 N`으로 폴백한다.
- 서버를 재시작하면 열려 있던 페이지의 저장된 레이아웃이 전부 빈 칸이 되던 것을 고쳤다. 원인: 서버가 재시작되면 웹 세션(PTY) id가 사라져 열린 페이지의 WS가 4004를 받는데, 이를 항상 「세션 종료됨」으로 읽어 칸을 비웠고, 그 상태가 곧바로 tmux 이름 없이 자동 저장돼 새로고침·새 탭도 빈 칸만 복원했다(재현: 격리 서버 + 뷰 3개). 이제 4004를 받으면 tmux 세션이 살아 있는지 확인하고, 살아 있으면 같은 이름으로 다시 attach해 칸의 id만 바꾼다. tmux 세션이 없으면(종료됨) 이전처럼 그 칸만 빈 칸이 된다. 확인을 못 하면 재연결 백오프로 간다.

### Changed

- 모바일 세션 시트의 평소 목록을 뷰별 묶음으로 보이게 했다. 뷰 순서대로, 묶음 뷰는 뷰 이름 헤더 + 구성원 행 한 덩어리, 단독 뷰는 행 하나이고, 열려 있지 않은 세션은 아래 별도 구역에 이름순이다. 목록 렌더링 전체를 지연 청크(`screens`, `layout/session-sheet.js`)로 옮겨 상시 로드(`app.js`+`core.js`)가 305,403B에서 300,800B로 줄었다(상한 여유 약 6.4KB). 청크가 오는 동안엔 한 줄 로딩 행, 이후 다시 그릴 때는 이전 목록이 남아 시트가 깜빡이지 않는다.

- `GET /api/hosts`의 로컬 항목 세션에도 `origin`이 붙는다(원격 항목·`/api/tmux/sessions`와 같은 값, `get_all_panes` 결과에서 읽어 tmux 호출은 늘지 않는다).

### Documentation

- agy 1.2.16으로 선택 화면 ESC 스킵 뒤 `waiting` 잔류를 원시 스트림까지 재실측했다. 줄 머리 앵커가 없고 맨 `(skipped)`는 도구 출력과 겹쳐 `interrupt`를 추가하지 않았다(`docs/ref/session-view-measurements.md` §1).

### Removed

- **Unused `agent` session origin and its display setting** — agents never create sessions (decision 2026-10-06), so nothing could write `agent`. Removed the robot icon, 「에이전트가 만듦」, the rail-settings toggle and the `rail.origin.agent.show` schema key; `tmux_runner.set_origin` now accepts only `local`/`peer` and an old `@fsh_origin=agent` reads back as `external`. A stale saved `rail.origin.agent.show` is ignored. Remaining origins: `local`/`peer`/`external`. `app.js`+`core.js` 300800 -> 300547 B.


## [2.3.0] — 2026-10-06

> 세션·뷰 모델을 정리한 릴리스다(재우기/깨우기 폐지, 새로고침은 닫은 세션을 되살리지 않음, 레이아웃은 브라우저 탭별 저장).
> 호환성에 영향이 있어 마이너를 올렸다 — 아래 「마이그레이션 주의」를 먼저 읽는다. 스크롤백 영속화 제거와 파일 뷰어 표면도 이 버전이다.

### 마이그레이션 주의

- **`fsh hooks install`을 다시 실행한다.** Claude Code `PermissionRequest` 훅이 새로 등록된다. 안 하면 승인 요청은 화면 감지로만 잡힌다(유형 kind가 덜 정확하다).
- **재우기/깨우기와 「잠자는 중」이 없어졌다.** 동작은 열기·닫기·옮기기·종료 넷이다. 닫기는 칸에서 빼기만 하고 tmux는 계속 돈다. 종료만 tmux를 끝낸다.
- **새로고침이 닫은 세션을 다시 열지 않는다.** 시작할 때 저장된 레이아웃의 열린 칸만 attach하고 「모든 tmux 세션 attach」 폴백은 없앴다. 닫은 세션은 레일에서 다시 연다.
- **레이아웃은 브라우저 탭마다 저장된다.** 새 탭은 가장 최근 레이아웃을 복사해 시작한다. 스냅샷은 `v5`(옛 버전은 읽힌다).
- **모바일 세션 순서 저장(`vt-workspace-v1`)을 폐기했다.** 순서는 레이아웃(뷰 탭 순서 → 칸 순서)을 따르고, 폰에서는 세션 시트의 「뷰 편집」으로 바꾼다. 옛 값은 무시된다.
- **옛 `rail.group.*` 설정 키는 삭제됐다.** 레일 설정은 `rail.attention.*`, `rail.origin.*`를 쓴다.
- **스크롤백 영속화가 제거됐다.** 서버가 기동할 때 남은 로그를 1회 정리하고, `fsh doctor`가 `~/.vt/scrollback`이 남았는지 알려 준다.
- **Whisper 경로가 없어졌다.** 이전에 고른 Whisper 모델은 설정에서 새 모델을 다시 골라야 한다.

### Security

- **노출 포트 보안 점검과 수정** (`server/routes/port_proxy_app.py`, `server/port_share_store.py`,
  `server/routes/ports.py`). 클라이언트가 보낸 `X-Forwarded-For`·`X-Real-IP` 같은 프록시
  헤더를 앱에 그대로 넘겨, 앱이 외부 요청을 로컬 요청으로 볼 수 있던 문제를 막았다.
  PIN 재발급과 모드 변경 시 이전에 통과한 사람의 쿠키도 함께 무효가 된다. 만료된 기기의
  포트 쿠키를 거절하고, 열린 WebSocket은 60초마다 자격을 다시 확인한다. session 모드는
  쿠키 없는 방문자에게 터미널 주소를 알려 주지 않고 안내만 띄운다(처음 열기는 포트
  패널이나 `fsh tunnel expose` 출력의 링크로). Chrome 원격 디버깅(9222) 같은 위험 포트는
  `--force` 또는 웹 재확인 없이는 노출하지 않는다. PIN 실패는 IP와 함께 기록되고
  `fsh tunnel list`에 누적 횟수가 보인다(IP별 60초 차단은 그대로, share는 잠그지 않는다).
  만료된 노출은 1분 안에 터널까지 내려간다.

### Added

- **가로 폰 + 소프트 키보드에서 포커스 모드** (`term/keybar.js` `positionBar`, `20-overlay.css`). 보이는 높이(`visualViewport.height`)가 300px 미만이면 탭 바·칸 헤더·레일·dock·HUD·하단 내비를 숨기고 터미널이 남은 높이를 모두 쓴다. 키보드가 내려가 높이가 돌아오면 복귀한다.
- **터치에서 칸 나누기** (`term/session-actions.js` `splitOpenSession`, `rail-data.ts` `rowMenuItems`). 폭 720px 이상 + 터치(`pointer: coarse`)일 때만 레일·Fleet 행 메뉴에 「오른쪽에 나란히 열기」「아래에 열기」가 들어간다. 드래그 드롭의 가장자리 처리(`applyPaneDrop`)를 그대로 써서 활성 칸을 나누고 세션을 놓는다(다른 뷰의 세션은 옮기고, 비게 된 뷰는 닫는다). 터치 드래그는 만들지 않았고, 「묶기는 드래그로만」 규칙의 터치 한정 완화다. 720px 미만에는 넣지 않는다.
- **행 메뉴 맨 위에 요약 한 줄** (`shell/rail-data.ts` `rowSummary`, `RailRow.tsx` `Menu`, `Fleet.tsx`). 터치에는 호버 툴팁이 없어 행의 숨은 정보를 읽을 길이 없었다. 레일·Fleet 행 메뉴 맨 위에 선택 불가 안내 줄로 상태 · (입력 대기면) 유형 · 웹 외 N · 만든 곳 · 브랜치를 보인다(말줄임 없이 줄바꿈, aria로도 읽힘).
- **폰에서 뷰 닫기와 빈 뷰 자동 정리.** 세션 시트의 「순서 편집」을 「뷰 편집」으로 넓혔다. 편집 중 뷰마다 「닫기」 버튼(44px)이 있고 탭 ×와 같은 `closeView`를 쓴다(묶음 구성 기억, 마지막 뷰를 닫으면 시작 화면). 폭 720px 미만에서 시트를 열면 비어 있는 단독 뷰(「빈 화면」)가 자동으로 정리된다. 데스크톱의 「칸 ×는 빈 칸으로 남김」 규칙은 그대로다.
- **모바일 세션 시트에서 뷰 순서 바꾸기.** 시트 위쪽 정렬 아이콘으로 「순서 편집」을 켜면 뷰 단위로 위·아래 버튼(44px)이 나타난다. 묶음 뷰는 구성원이 함께 움직이고, 활성 뷰는 그대로이며, 저장돼 새로고침 뒤에도 같다(스와이프·키·`n/m`이 따라간다).
- **세션·뷰 규칙 개편 (「Session and view rules」, `docs/ref/terminal.md`).** 재우기/깨우기와 「잠자는 중」 개념을
  없애고 동작을 **열기 / 닫기 / 옮기기 / 종료** 넷으로 정리했다. 닫기는 칸에서 빼기만 하고(tmux는 계속 돈다),
  종료만 tmux를 끝낸다(항상 확인, 작업 중·입력 대기면 경고, 다른 브라우저 탭의 그 칸은 빈 칸이 된다).
  레일 클릭은 안 열린 세션이면 새 뷰로, 닫았던 묶음 뷰의 일원이면 묶음 전체를 다시 열고, 이미 열려 있으면 그 칸에
  포커스한다. 묶는 방법은 칸 가장자리로 드래그 하나뿐이다(⌘/Ctrl-클릭 분할 제거). 뷰 탭 클릭은 왼쪽 위 칸에 포커스한다.
  `term/session-actions.js`가 레일·모바일 시트·Fleet·칸/뷰 버튼의 단일 구현이다.
- **뷰 탭이 세그먼트 상태 막대를 가진다.** 세션마다 한 칸(창 순서), 색이 상태, 굵으면 아직 확인 안 한 변화.
  에이전트/상태 아이콘은 탭에서 빠졌다. 마우스를 올리면 세션별 상태를 글로 보여 준다.
- **레일: 구역 둘과 3줄 행.** 「개입 필요」(waiting, 접기·끄기 가능)와 「세션」(전체, **이름순만**). 행은 상태·에이전트·이름 /
  브랜치(main 포함)·변경량 / 상태 키워드·경과·만든 곳 아이콘이고 열림 표시·묶음 뷰 이름·「다른 화면 N」은 해당할 때만 나온다.
  `⋯`와 우클릭이 같은 메뉴를 연다. 헤더 톱니는 「레일 설정」(개입 필요 표시, 만든 곳별 표시, 저장소 표시).
- **세션을 만든 곳(origin)** 을 tmux 옵션 `@fsh_origin`으로 기록하고(`local`/`peer`/`agent`, 없으면 `external`)
  `origin` 필드로 내보낸다(`/api/tmux/sessions`, `/ws-workspace`, `/api/sessions`).
- **입력 대기에 kind(승인 요청 / 선택 요청 / 계획 확인 / 질문)가 붙는다.** 훅 kind > 화면 패턴 > 폴백 순으로 정하고,
  질문 원문 대신 이 키워드를 보여 준다. 읽지 않음(링)은 done만이 아니라 모든 상태 전이로 일반화했다.
- **Claude Code `PermissionRequest` 훅을 등록한다.** 승인 창이 뜨기 직전에 알려 줘 kind를 정확히 얻는다.
  **마이그레이션: 기존 설치는 `fsh hooks install`을 다시 실행해야 한다**(안 하면 승인은 화면 감지로만 잡힌다).
- **레이아웃은 브라우저 탭마다 저장하고, 새로고침이 닫은 세션을 다시 열지 않는다.** 새 브라우저 탭은 가장 최근에 저장된
  레이아웃을 복사해 시작한다. 시작할 때 저장된 레이아웃의 열린 칸만 attach하고 「모든 tmux 세션 attach」 폴백은 없앴다.
  스냅샷은 `v5`(`screen`, `closed` 추가, 옛 버전은 읽힌다). 서버는 `ui.layouts[screen]`(최대 20)과 `ui.layout`(최근)에 저장한다.
  **마이그레이션 주의:** 모바일 세션 순서 저장(`vt-workspace-v1`)은 폐기했다 — 순서는 레이아웃을 따른다. 옛 `rail.group.*`
  설정 키는 삭제됐고 레일 설정은 `rail.attention.*`, `rail.origin.*`를 쓴다.
- **음성 인식 엔진을 Qwen3-ASR 중심으로 교체했다.** 설정 「음성 및 알림」의 「음성 입력」에 이 서버가 쓸 수 있는
  모델만 카드로 보이고 환경마다 하나에 **「권장」**이 붙는다. 카드마다 특징·정확도(CER)·속도·메모리·용량·필요한 것·
  라이선스를 보여준다(측정: 합성 음성 20문장, Apple Silicon — `scripts/stt_bench.py`).
  애플 칩 맥은 Qwen3-ASR 0.6B/1.7B(MLX)·Apple 음성 인식(macOS 26+), 모든 플랫폼은 Qwen3-ASR(llama.cpp, CPU).
  **STT는 FarShell을 돌리는 서버 OS에서만 실행된다**(접속 기기는 녹음만 보낸다). `server/stt_engines/` 엔진 계층,
  `stt_service.py`(선택·구동·직렬화·카탈로그), `GET /voice/stt/catalog`·`POST /voice/stt/setup` 추가.
- **받는 것은 전부 확인 창을 거친다(승인제).** 서버·데몬·미리 적재는 이미 받은 것만 쓰고 없으면 「먼저 받아 주세요」로
  멈춘다(이전에는 첫 음성 입력이 모델을 몰래 받았다). 엔진 실행 파일(llama.cpp)은 승인 후 앱이 받고 **버전 고정·sha256
  검증**, pip 패키지는 설치 명령만 안내한다. 직접 입력(고급): 엔진 + `owner/repo`(경로·URL 거부).
- **llama.cpp 엔진은 별도 프로세스**로 뜨고 127.0.0.1에만 열리며 실행마다 임의 API 키가 걸린다. 모델을 내리면 프로세스가
  끝나 메모리가 OS로 실제로 돌아간다. 안 쓰면 자동으로 내린다(`VT_STT_IDLE_SEC` 기본 600초).
- **음성 전송 개선.** 브라우저가 지원하는 녹음 형식을 골라 쓰고(webm → mp4(AAC) iPhone Safari 대응), 마이크를 모노·노이즈
  억제·낮은 비트레이트로 열고, 전송 실패 시 두 번 재시도 후 「다시 보내기」 버튼으로 같은 녹음을 재전송한다.
  `X-Voice-Id`로 재전송 중복 입력을 막고, 요청은 엔진 단위로 직렬화(대기 상한 4)하며 단계별 시간(`timing`)을 응답과 로그에 남긴다.
- **작업 완료 알림 설정.** 알림 방식(끔/완료음/낭독)·최소 작업 시간·API 오류 응답 제외·웹 접속 중 제외. 기본은 끔.
  판정은 `server/voice_notify.py`. `GET /voice/notify/clients` 추가.



- **`fsh terminal` — 창을 열 때 쓰는 메인 터미널을 사용자가 고른다.** `VT_TERMINAL`
  (`auto` 기본 | ghostty | iterm | terminal | wezterm | warp | kitty | alacritty)을
  `fsh terminal set <앱>`으로 저장한다. 설치 안 된 앱·오타는 거부하고, 실행 중 열지
  못하면 알린 뒤 자동 선택으로 넘어간다. Ghostty는 `open -na`(매번 앱을 하나 더 실행)
  대신 이미 켜진 앱에 AppleScript(1.3+)로 창만 추가해 더 빠르다(세션 생성까지
  0.29초 → 0.15초). 실패하면 `open -na`로 폴백한다.

- **`fsh status`에 「접속 보안」 블록.** 접근 범위(all/tailscale/lan/localhost, 허용 목록),
  외부 주소(고정 도메인인지 익명 터널인지), 인증(비밀번호/토큰), OTP, 등록 기기 수를 보여준다.
  공개 접속인데 인증이 없으면 경고한다.
- **`fsh help` 전면 정리.** 빠져 있던 22개 명령(`restart`, `tunnel`, `password`, `otp`, `device`,
  `host`, `files`, `worktree`, `mcp`, `msg` 등)을 용도별 그룹으로 넣고, 토픽 목록은 `docs/help/*.md`에서
  자동으로 만든다. `fsh help <명령>`도 된다(`start`, `mobile`, `attach` …). 새 토픽 `access`(접속 범위와
  보안), `terminal`, `tunnel`. 알 수 없는 명령은 예전의 두 번째(낡은) 사용법 대신 같은 도움말을 낸다.
- **`server/code_fingerprint.py`.** 서버 코드의 AST 지문. 주석·docstring만 바꿨을 때 "서버가 옛 코드로
  돌고 있습니다"가 뜨던 오탐을 없앤다(서버 시작 때 지문을 저장해 두고 비교).
- **`server/terminal_open.py` — 터미널 창 열기의 단일 구현.** 웹의 「맥에서 열기」와 CLI(`fsh attach`,
  `fsh handoff desktop`)가 같은 코드를 쓴다. 예전엔 bash와 파이썬에 따로 있어서 웹은 `VT_TERMINAL`을
  무시하고 iTerm2를 먼저 시도했다. 명령은 임시 스크립트로 넘겨 따옴표 주입 경로가 없다.
  Ghostty는 AppleScript로 이미 켜진 앱에 창만 추가하고(`activate`는 따로 비동기로 — 같은 스크립트에 넣으면
  2초 넘게 걸린다), 실패하면 `open -na`로 폴백한다. 창 열기 0.23초. 한계: 이 방식으로 연 Ghostty 창은
  명령이 끝나도 닫히지 않는다.


- **로그인·PIN 입력 상태 표시** (`frontend/js/gate.js`, PIN 페이지). Caps Lock이 켜져
  있거나 한글이 입력되고 있으면 칸 아래에 알려 준다(사용자 지적: 한/영·Caps Lock이 안
  보여 비밀번호를 자꾸 틀림). 키를 누르기 전에는 브라우저가 알려 주지 않아 미리
  표시하지 않고, 모바일 키보드의 Caps Lock은 감지하지 못한다.

- **임시 기기 등록과 기기 정보 기록** (`server/auth/devices.py`, `server/auth/client_info.py`,
  `frontend/js/gate.js`). 처음 보는 기기는 로그인 화면에서 기억 기간(90일/24시간/1시간)을
  고른다. 등록된 기기에는 이 선택이 보이지 않고 서버도 무시한다. `fsh mobile --temp`는
  QR로 등록되는 기기를 1일짜리로 만든다. 세션은 기기보다 오래 살지 않는다. 기기마다
  OS·브라우저·등록 방식·첫/마지막 접속 IP·접속 경로(터널/Tailscale/LAN)를 표시용으로
  기록해 `fsh device list`와 설정 「보안」 탭에 보여 준다(인증에는 쓰지 않는다). 만료된
  기기는 7일간 "만료"로 남았다가 자동으로 지워지고, `fsh device prune`으로 바로 지울 수
  있다. 그동안 같은 기종이 여럿이면 목록에서 구분이 안 되던 문제(사용자 지적)에서
  시작했다.

- **코드 뷰어 자동 갱신 + 파일 뷰어 새로고침 버튼** (`server/fs_watch.py`,
  `/ws-fs-watch`, `shell/fs-watch.js`). 파일을 열어 둔 채 에이전트가 고쳐도
  화면이 그대로라 닫았다 다시 열어야 했다(사용자 지적). 이제 열린 파일(시트·
  플로트·페인), 「파일」 탭의 펼친 디렉토리, 「소스컨트롤」 탭의 변경 목록이
  디스크 변경을 따라 다시 그려진다. 스크롤·펼침·선택 행·쓰던 커밋 메시지는
  유지되고, diff·커밋 상세를 보는 중에는 목록으로 튕기지 않는다. 서버는
  "바뀌었다"만 알리고 내용은 기존 `/api/fs/*`·`/api/git/*`가 다시 읽으므로 열람
  경계는 그대로다(구독 경로도 fsguard를 거치고 `.env` 같은 거부 이름의 변경은
  알리지 않는다). 감시는 `watchfiles`(uvicorn[standard]에 이미 들어 있다)로 모든
  연결을 합쳐 두 개만 돌린다 — 연결마다 띄우면 Starlette와 같이 쓰는 스레드 풀을
  갉아먹는다. 저장소 감시는 git 작업 트리 최상위에서만 하고 `.git`은 `index`·
  `HEAD`·`refs/`만 센다(`git status` 자신이 만드는 변경에 반응해 갱신이 갱신을
  부르지 않게 — 실측 유휴 6초 동안 추가 요청 0건). 호스트 전환 중에도 중계된다.
  파일 뷰어 머리에 새로고침 버튼을 달았고, 페인 뷰어는 페인이 하나뿐이면 헤더가
  숨으므로 본문 오른쪽 위에 띄운다.

- **원격 호스트에 tmux 세션을 만들고·끝내고·이름을 바꾼다** (`server/routes/
  peer.py`의 `/api/peer/sessions/{create,kill,rename}`, `routes/hosts.py`의
  `/api/hosts/{id}/sessions` 중계, `term/remote.js`). 지금까지 원격 호스트는
  이미 떠 있는 세션을 보고 입력하는 데서 멈췄다 — 레일의 `+ 새 세션`은 원격에서
  꺼져 있었고 원격 행에는 메뉴가 없었다(사용자 지적: "m1에서 m5에 세션을 왜
  못 만드나"). 셋 다 상대가 준 **control 등급**에서만 열린다. 시작 폴더·명령은
  받지 않는다(세션 만들기가 임의 명령 실행의 다른 입구가 되지 않게). 대상은
  **정확 매칭(`-t =name`)** — 그냥 `-t name`은 정확한 이름이 없으면 접두사로도
  맞아서 `dev` 종료가 `dev-2`를 끌 수 있다(실측). 원격 행 우클릭에 열기·이름
  변경·완전 종료, 원격 호스트의 `+ 새 세션`은 그 호스트에 바로 만든다. 상대가
  이 기능이 없는 옛 버전이면 "그 맥을 업데이트하세요"로 알려 준다(501).

- **스킨 6종 → 9종. Warp · Linear · Vercel/Geist 추가** (`styles/theme/
  skins.css`, `frontend/js/theme.js`). 사용자가 설정 화면 리뉴얼 레퍼런스로
  실제 제품 셋(터미널 앱 하나 + 개발자 도구 대시보드 둘)을 골랐는데, "이
  화면만" 대신 "이 셋을 스킨으로 추가"를 요청해서 앱 전체(색 토큰 17개 +
  xterm ANSI 16색 + 모서리 반경)를 새 스킨 셋으로 완성했다. 색은 기존
  6스킨과 같은 절차 — `scripts/check_contrast.py`의 기준(본문 8.5:1·보조
  6:1·약한 보조 4.2:1·장식 3:1, 전부 bg-0/1/2 기준 + 4단 램프 간격 1.25배)
  으로 역산했다(그 스크립트가 쓰는 것과 같은 WCAG 공식으로 먼저 계산하고
  대입 — 6스킨 다 통과, `scripts/check_contrast.py`도 9개로 확장). Warp는
  보라 색조의 근흑 + 라벤더 액센트(모서리 16px, 셋 중 가장 둥글다), Linear는
  거의 무채색 근흑 + 인디고 하나(테두리 알파 .05, 다른 다크 스킨의 절반),
  Vercel/Geist는 완전한 흑백 + 파랑 신호색 하나(모서리 2px, 가장 각짐).
  `frontend/index.html`의 FOUC 방지 부팅 스크립트 허용 목록도 같이 늘렸다
  — 안 늘리면 새 스킨을 고르고 새로고침할 때마다 farshell로 튕겼을 것이다.

- **모바일 터미널을 꾹 누르면 단어를 고르고, 핸들 두 개로 범위를 늘릴 수 있다**
  (`term/touch-select.js`). 예전엔 브라우저 네이티브 선택(xterm 접근성 레이어
  위)이었는데, 그 레이어가 PTY 출력마다(스피너·tmux 상태줄 등) 보이는 행을
  통째로 다시 그리면서 선택 범위를 계속 무너뜨렸다 — 조사 결과 구조적으로
  못 고치는 결함이었다. 이제 xterm 자신의 선택 모델(`term.select`/
  `getSelection`/`clearSelection`, 데스크톱 마우스 드래그가 이미 쓰던 것과
  같은 API)만 쓴다 — 별도 렌더러가 하이라이트를 그려 그 재렌더에 영향받지
  않는다(검증: 선택 후 5초간 새 출력을 계속 흘려도 선택 텍스트가 그대로
  유지됨을 확인). 자체 손잡이(물방울 모양)를 드래그해 범위를 넓히고, 하단
  바의 「복사 · 모두 선택 · 완료」로 마무리한다. 「모두 선택」은 지금 보이는
  화면(rows×cols)만 고른다 — 안 보이는 스크롤백까지 복사되면 기대와 다르다.

- **모바일 세션 탭에 잠자는 세션이 보이고, 꾹 누르면 메뉴가 뜬다.** 데이터
  출처를 데스크톱 레일과 같은 `/api/tmux/sessions` + `allSessions()` 조합으로
  바꿔서 이 브라우저에 안 열어둔 tmux 세션도 「잠자는 중」구역에 뜬다(탭하면
  깨워서 연다). 각 행을 꾹 누르면(500ms) 바텀시트 메뉴가 뜬다 — 열린 세션은
  이름 변경·재우기·맥에서 열기·연결된 화면·완전 종료(위험, 빨강), 잠든 세션은
  깨우기·완전 종료. 데스크톱 레일의 ⋯ 메뉴와 같은 액션이다. 목록 맨 아래
  "+ 새 세션"도 상시로 붙는다(레일의 같은 버튼과 같은 액션).

- **`/api/capabilities`에 `os`/`machine`이 실렸다.** 모바일 헤더의 새 환경 칩
  ("macOS · MacBook Pro M1 Pro")이 쓰는 값이다. macOS는 `system_profiler
  SPHardwareDataType`을 서버 수명 동안 1회만 읽어 캐시하고(실측 ~170ms),
  Linux/WSL2는 대응하는 표준 조회가 없어 `machine`이 빈 문자열이다 —
  프런트는 hostname/version과 같은 "값 없으면 숨긴다" 규칙으로 처리한다.

- **설정 → MCP에서 서버를 검증할 수 있다**. 도구 항목마다 [검증] — 설정대로
  한 번 실행해 연결되는지 본다(비밀번호 확인 필요, 결과는 저장하지 않고 화면을 연 동안만).
  결과는 글자로: 「연결됨 · 도구 N개」 / 「실패 — 원인」 / 「확인 불가 — 이 서버 환경에
  없음: 변수 이름」(실패가 아니다 — 에이전트 셸에는 있을 수 있다). http/sse 서버는 먼저
  「이 주소로 요청을 보냅니다: 호스트」를 묻는다. 서버 API는 2.3에 있었지만 화면이 없었다.

- **파일 뷰어가 pane을 쪼개지 않고 열린다**. 지금까지 파일을 열면
  터미널 pane이 오른쪽으로 쪼개져 xterm이 두 번 리사이즈되고 `SIGWINCH`가
  vim·tmux·less에 전달됐다 — "잠깐 열어본다"의 비용이 작업 화면의 재그리기였다.
  이제 파일은 `#terminal-container` 안의 오버레이(상단 시트 또는 떠 있는 창)로
  열려 터미널 크기를 건드리지 않는다. 오버레이 바깥은 클릭이 통과해 코드를 띄운
  채로 터미널에 계속 입력할 수 있고, Esc는 포커스가 뷰어 안에 있을 때만 닫는다
  (터미널에서는 그대로 vim 등으로 간다). 설정 → 모양 → 「파일 뷰어 표시 방식」에서
  시트 / 떠 있는 창 / 페인(기존 동작) 중 고른다. 헤더의 「페인으로」 버튼으로 언제든
  나란히 보기로 옮길 수 있다. 폰에서는 설정과 무관하게 전체화면 시트로 열리고
  뒤로가기로 닫힌다.

- **원격 호스트 세션 목록에 origin을 싣는다** (`server/routes/peer.py`, `GET /api/peer/sessions`). 로컬 목록과 같은 `@fsh_origin` 값을 같은 `list-sessions` 호출의 네 번째 열로 읽어 추가 tmux 호출이 없다. 기록이 없거나 모르는 값은 `external`, 이쪽이 만든 원격 세션은 `peer`로 돌아온다. 필드를 모르는 옛 서버는 프런트가 `local`로 본다.

### Changed

- **터치에서 뷰 탭 ×·칸 헤더 ×의 누르는 영역을 44px로** (`styles/screens/80-dock.css`, `10-shell.css`). `@media (pointer: coarse)`에서만, 보이는 크기(18px 상자·11/13px 글리프)는 그대로 두고 투명 padding 13px로 클릭 영역만 넓혔다(hover 면은 content-box). padding이라 이웃과 겹치지 않는다. 대신 터치에서 탭과 칸 헤더가 44px 높이가 된다. 데스크톱은 그대로.
- **개입 필요 행 배경을 호박색 틴트로** (`styles/layers/components.css` `.vt-srow.is-waiting`,
  `--color-st-waiting-tint`). light 스킨에서 회색 눌림처럼 보여 비활성으로 읽히던 것을 고쳤다.
  틴트 위 글자(txt/sub)가 9개 스킨 전부 4.5:1 이상인지 `check_contrast.py`와
  `tokens-contrast.test.js`가 계산한다. 보조 글자는 muted 대신 sub, 호박색 키워드는 본문색.
- **「다른 화면 N」 배지를 웹 화면 기준으로 정확히 센다** (`server/routes/tmux.py`
  `collect_tmux_sessions`, `shell/RailRow.tsx` `ScreensMark`). 세션 목록 응답
  (`GET /api/tmux/sessions`, `/ws-workspace` `tmux_sessions`)에 `webScreens`(이 서버가 PTY를
  쥔 웹 화면 수)와 `otherClients`(웹이 아닌 attach: 맥 터미널 등)를 더했다. 배지는 이 탭을
  뺀 다른 웹 화면만 세고, 맥 터미널 등은 터미널 아이콘 + 개수로 따로 보인다. 추가 tmux
  호출은 없다.


- **세션 이동 순서를 저장되는 레이아웃 하나로 통일했다**(뷰 탭 순서 → 칸 순서). 스와이프·모바일 다음/이전 탭 키·세션 시트(`n/m` 포함)·팔레트가
  같은 목록을 쓰고, 단일 칸 뷰의 이동이 다른 뷰의 세션을 끌어와 현재 칸을 덮던 문제를 고쳤다(이동만 한다). 별도 순서 배열은 삭제.
  `Mod+Alt+Shift+←/→`는 모바일에서도 뷰 탭을 옮긴다.

- **`fsh mobile`은 이제 폰 접속 URL과 QR만 보여준다. 서버·터널 시작은 `fsh start`.** `--network`,
  `--safe`, `--force`는 `fsh start`로 옮겼다(`--e2e`는 URL 옵션이라 `mobile`에 남고, `--session <이름>` 추가).
  옛 옵션을 `mobile`에 주면 안내를 내고 `fsh start`를 대신 실행한다(호환). `fsh handoff mobile`은
  `mobile --session`으로 통합했다. 부팅 자동 시작은 `fsh start`를 쓴다.
- **`fsh start`가 공개 터널을 열기 전 인증을 확인한다.** 예전엔 이 검사가 `mobile`에만 있어서
  `fsh start`는 인증 없이도 공개 터널을 열었다. 인증이 없으면 거부하고 `--network tailscale` 등 대안과
  `--force`를 안내한다. 접근 범위는 `$PID_DIR/network_mode`에 기록돼 `restart`가 이어받는다.
- **Ghostty 창 제목이 전부 같은 아이콘(👻)이던 것.** tmux가 제목을 안 알려줘서(`set-titles off`) 창이 여러 개면
  구분이 안 됐다. fsh 전용 tmux 서버에 `set-titles on` + `set-titles-string "#S"`를 걸어 제목이 세션 이름이 된다
  (서버 시작 때 `tmux_hooks.install`, CLI는 세션을 만들거나 확인할 때). 기본 tmux·`~/.tmux.conf`는 건드리지 않는다.
- 터널 목록의 기본 라벨 "터미널 (VT)"를 "터미널 (FarShell)"로 바꿨다.
- 웹 설정 문구 "맥에서도 iTerm 열기"를 "맥 터미널에서도 열기"로 바꿨다(실제로는 메인 터미널을 쓴다).

- **작업 완료 알림이 음성 데몬 실행 여부와 무관해졌다.** 예전에는 데몬이 떠 있을 때만 낭독해서 웹만 쓰는 사람은
  받을 수 없었다. 이제 설정(`voice.notifyMode`, 기본 끔)으로만 정한다. **기존에 데몬 때문에 낭독을 받던 사람은 설정에서
  「응답 요약 낭독」을 켜야 한다.** `VT_NOTIFY_URL`(ntfy)을 둔 경우 푸시는 데몬과 무관하게 항상 나간다.


- **세션 목록 변화를 tmux 훅이 바로 알린다** (`server/tmux_hooks.py`). 레일·플릿의
  세션 목록은 서버 감시가 5초마다 tmux를 물어 push했고, 기다리지 않게 서버 코드
  9곳에서 손으로 신호를 보냈다 — 새 경로가 생길 때마다 빠졌고, 터미널에서 직접
  `tmux new` 한 것은 늘 주기만큼 늦었다. 이제 서버가 자기 tmux 소켓에
  session-created/closed/renamed·client-attached/detached 훅을 걸고(사용자 훅을
  덮지 않게 고정 칸 [77]), 훅은 `POST /api/tmux/kick`을 부른다. 인증은 로그인이
  아니라 서버가 시작할 때 만든 비밀값 — 비밀번호만 쓰는 서버에서도 닿고, 터널로
  들어온 요청은 403이다. 주기는 훅이 없는 변화(실행 중 명령·현재 폴더)만 맡아
  30초로 늘렸고 에이전트 이벤트가 오면 바로 확인한다. 실측(격리 서버): 터미널에서
  만든 세션이 42ms에 push, 서버 종료 시 훅 5개 제거. 테스트는 실제 tmux 훅을
  건드리지 않게 conftest가 막는다.

- **모바일 헤더를 세션 이름 중심으로 다시 짜고, 키바를 여닫게 했다**
  (`picker.js`, `layout/env-chip.js`, `term/keybar.js`, `10-shell.css`). 헤더는
  윗줄 세션 이름 ▾(주인공), 아랫줄 "기기 · 2/5" 캡션, 오른쪽 44px 아이콘 두 개
  (키바·검색)다. 따로 있던 기기 칩은 캡션으로 합쳤다. 실제 앱 위에 렌더링한
  후보 세 개(두 줄 제목 / 한 줄+상태점 / 좌우 넘기기) 중 사용자가 골랐다.
  키바는 기본 닫힘이고 헤더의 키보드 버튼으로만 열린다(소프트 키보드가 떠도
  저절로 열지 않는다) — 상태는 기기별 설정 `keybar.open`.

- **모바일 키바를 다시 짰다: 수식키 고정 줄 + 가로 스크롤 키 줄 | 역T자 방향키**
  (`term/keybar.js`, `lib/keyseq.js`, `index.html`). 사용자 지적 두 가지 —
  옆으로 밀려고 대면 키가 눌리고, 동시 입력이 안 돼 단축키를 못 쓴다. 키가
  `pointerdown`에 발화하던 것을 스크롤 줄에서는 **손을 뗄 때** 발화하게 바꾸고
  8px 넘게 움직이거나 브라우저가 스크롤을 시작하면(`pointercancel`) 취소한다.
  방향키는 스크롤하지 않는 고정 구역이라 지금처럼 즉시 반응한다. 수식키는
  Ctrl 하나에서 **Ctrl·Alt·Shift**로 늘었고 셋 다 탭 = 다음 한 키, 한 번 더 탭
  = 고정, 누르고 있는 동안 = 적용(다른 손가락의 키바 키·소프트 키보드와 동시
  입력). 키 목록은 소프트 키보드에 없는 것만 남겼다 — Esc Tab ⇧Tab ^C Home End
  PgUp PgDn Del tmux prefix F1~F12. 문자 키(`| / ~ - n p`)와 그 길게 누르기
  변형, 접기/펴기 토글과 `keybar.collapsed` 설정, 키바의 마이크 슬롯은 없앴다
  (마이크는 dock에만 남는다). 수식키는 스크롤 줄 밖 윗줄에 고정하고 Caps Lock
  불 같은 램프로 꺼짐·한 번·고정을 구분한다. 스크롤 줄은 더 밀 수 있는 끝을
  흐리게 하고 세로 휠을 가로로 바꾼다. 수식 조합 시퀀스는 xterm 표준
  (`CSI 1;N`, N = 1+Shift1+Alt2+Ctrl4) 한 규칙으로 만든다.

- **모바일 특수키 바가 기본 한 줄로 줄었다.** 예전엔 입력 슬롯 줄([마이크][큐]
  [업로드]+접기 토글)과 "키들" 줄(Esc·Ctrl·Tab·화살표+`| / ~ - n p`, 가로
  스크롤)이 따로였고, 접으면 둘째 줄이 통째로 사라져 자주 쓰는 화살표·Esc까지
  같이 숨었다. 이제 `[마이크] Esc Ctrl Tab ↑ ↓ ← → [펼치기]` 9개가 한 줄에
  있고(390px에서 칸당 약 38px — 정확한 치수는 나중 디자인 패스가 다듬는다),
  이 줄은 접혀도 안 사라진다. 큐·업로드 슬롯은 없앴다(하단 내비 「첨부」·
  빠른 열기 `:`가 이미 같은 곳으로 닿는다). 접으면 숨는 건 이제 `| / ~ - n p`
  뿐이고, 가로 스크롤 대신 줄바꿈 격자다. 기본값도 뒤집었다 — 자주 안 쓰는
  줄이니 처음 쓰는 기기는 접힌 채로 시작한다.

- **키바 접힘 상태 저장을 localStorage 하나에서 기기별 설정
  (`core/settings.js`의 `keybar.collapsed`, 전부터 있었지만 안 쓰이던 키)
  으로 옮겼다.** 옛 값은 자동으로 1회 이관된다.

- **특수키 바의 「텍스트 선택」 버튼을 없앴다.** 선택은 이제 터미널을 직접
  꾹 누르면 바로 시작된다 — 버튼을 한 번 더 눌러야 하는 중간 단계가 사라졌다.
  선택 도중 쓰는 복사·완료 바는 그대로 있고 「모두 선택」이 새로 붙었다.

- **모바일에서 드래그 시 자동 복사와 롱프레스 자동 붙여넣기가 사라졌다**
  (`term/selection.js`). 데스크톱 마우스 드래그는 `mouse.autocopyOnSelect`
  설정을 그대로 따르지만, 터치 기기에서는 그 설정값과 무관하게 두 경로 다
  꺼진다. 둘 다 "선택은 브라우저 네이티브 Range"라는 이제는 사라진 전제
  위에 있었다 — 아무거나 훑기만 해도 복사되고, Android 롱프레스가 클립보드
  읽기 권한 팝업을 먼저 띄우며 선택도 하기 전에 붙여넣기부터 시도했다.

- **"열려 있지 않음" 그룹 이름을 "열려 있음"으로 고쳤다** (`rail-data.ts`의
  `GROUP_LABEL.idle`). 세션 그룹 재설계 이후 이 그룹은 "agent 상태가 idle인, **열려
  있는** 세션"만 가리켜 왔다(잠든 세션은 별도 구역) — 이름이 정확히 반대로
  읽혔다. 모바일 세션 탭과 데스크톱 레일의 원격 호스트 보기가 같은 상수를
  써서 둘 다 고쳐졌다.

- **모바일 헤더가 더 이상 탭마다 달라지지 않는다.** 예전엔 작업 홈에서 워크스페이스
  칩(저장소/호스트)을, 다른 탭에선 세션 피커+검색을 보여줘서 같은 자리가 탭마다
  다른 뜻이었다. 이제 항상 세 가지뿐이다 — 환경 칩("macOS · MacBook Pro M1 Pro",
  위 Added 참고) · 현재 세션 · 빠른 열기(검색). 저장소 이름은 데스크톱 전용 정보가
  됐다 — 폰에서 화면마다 훑을 정보가 아니라는 판단.

- **모바일 하단 내비를 세션·터미널·변경·첨부·설정으로 바꿨다.** 「작업」은 「세션」이
  됐다 — 세션 이동·이름 변경·재우기·완전 종료를 이 탭 하나가 맡는 방향으로 가는
  첫 단계다(전체 기능 이관은 다음 단계). 「큐」는 뺐다 — 실사용이 적어 빠른 열기
  (`:` 모드)에서 여전히 열 수 있고, 그 자리를 업로드 진행 상황 배지를 보여주는
  「첨부」에 내줬다. 「더보기」는 「설정」이 됐다 — 예전 홈(파일/포트/사용량
  바로가기)은 설정 화면 자체의 첫 화면이 이미 대신하고 있었다.

- **설정 → MCP를 한 서버 한 줄로 줄이고 독립 섹션으로 뗐다**. 서버 12개 기준
  섹션 높이 2,961px → 약 590px. 접힌 줄은 이름 · 도구별 켬/끔 · 경고(값이 파일에 있음 ·
  로그인 필요 · 확장 안 되는 참조) · 마지막 검증 결과 · 전송 방식만 말한다. 경고와 실패는
  접혀도 보인다. 토글·검증·값 보관·복제·태그는 펼친 쪽에 있다. 「가져오기」(서버마다 칩
  5개, 대부분 비활성 — 화면 전체 60개)는 「복제」로 바꾸고 지금 누를 수 있는 대상만
  그린다. 설명 세 문단은 「적용 시점」 한 줄로 접었고, 서버 이름 검색·도구 거르기가 생겼다.
  플러그인은 개수 요약으로 접힌다. MCP는 「에이전트」 섹션에서 떨어져 설정의 독립 섹션이 됐다.

- **`fsh start`/`voice`/`mobile`이 더 이상 "dev" tmux 세션을 자동 생성하지 않는다.**
  세 명령 모두 `_ensure_tmux`를 호출해 세션이 없으면 조용히 "dev"를 만들었고,
  끝에서는 `_print_attach_guide`가 새 OS 터미널 창까지 열어 그 안에서
  `tmux new -A -s dev 'claude --resume'`를 실행했다. Voice Daemon은 애초에
  활성 pane을 동적으로 찾고(세션 0개면 로그+TTS 안내 후 조용히 리턴) 서버/웹
  UI도 세션 0개를 정상 처리(빈 rail + onboarding + "+")하므로 이 안전망은
  불필요했다. `fsh agent`/`fsh handoff`/`fsh ssh`처럼 "dev"라는 이름 자체에
  의도적으로 의존하는 명령은 이번 변경 범위 밖이다.

- **토스트가 더 이상 터미널 한가운데를 가리지 않는다.** 지금까지 모든 알림은 화면
  하단 **중앙**에 고정된 카드(`bottom:96px`)였다 — 터미널에서 하단 중앙은 프롬프트
  줄이고, 폰에서 그 자리는 keybar 대역이라 카드가 특수키 위에 그대로 앉았다. 게다가
  96px은 `keybar.js`가 실측 변수(`--kb-height`/`--kb-overlap`)로 이미 걷어낸 매직
  넘버였는데 토스트만 옛 상수를 들고 있었다. 이제 **등급에 따라 목적지를 나눈다**:
  `info`/`success`는 HUD 줄(24px 상태 띠)을 잠시 덮고 — HUD는 normal flow에 있어서
  터미널을 1px도 가리지 않는다 — `warn`/`error`만 HUD 바로 위에 카드로 뜬다. HUD가
  없는 compact(<720px)에서는 전부 카드로 떨어지되, keybar·하단 내비의 **실측** 높이
  위에 놓인다(소프트 키보드가 올라와도 따라간다). 반투명으로 "덜 가리게" 하는 길은
  택하지 않았다 — 뒤가 모노스페이스 글자라 반투명이면 양쪽 다 안 읽히고,
  `backdrop-filter`는 상시 리페인트되는 xterm 캔버스 위에서 매 프레임 다시 계산된다.

- **토스트를 탭하면 사라지고, 마우스를 올리면 기다려 준다.** 지금까지 토스트는
  `pointer-events:auto`인데 핸들러가 없어서 "누를 수도 없고 치울 수도 없는데 탭은
  먹는" 4초짜리 영역이었다. 등장·퇴장에 120ms 전환이 붙었고(`--dur-fast`), 동시에
  떠 있는 카드는 **3개**까지다 — 넘치면 가장 오래된 것부터 비우되 실패(`error`/`warn`)는
  정보보다 나중에 비운다. 기본 지속도 등급이 정한다(성공·정보 3초, 실패 6초).

- **`warn`이 실제 등급이 됐다.** `core/settings.js`가 "설정을 서버에 저장하지
  못했습니다"에 넘기던 `'warn'`은 등급 표에 없어서 조용히 `info`로 떨어졌다 —
  저장 실패가 중립색으로 떴다.

- **에이전트 도구 토스트를 걷어냈다.** 도구 이벤트마다 2.5초씩 뜨던
  "`X` 실행 중..."은 같은 정보를 레일의 에이전트 마크·탭 파비콘·세션 카드 강조가
  이미 실시간으로 말하고 있었다. 토스트는 "지나가면 다시 볼 수 없는 말"에만 쓴다.

- **화면에 증거가 남는 성공은 더 이상 말하지 않는다.** 파일 삭제(행이 사라진다),
  경로 삽입(터미널에 글자가 들어간다), 터미널 선택 복사(선택 바가 닫힌다)는
  알림을 지웠다. 클립보드 복사처럼 화면에 증거가 없는 것은 누른 **버튼의 아이콘이
  900ms 동안 체크로 바뀐다**(`ui/okflash.js`). 공유 링크 발급도 "발급됨"+"복사됨"
  두 줄에서 한 줄로 합쳤다.

- **빠른 열기(`shell/Palette.tsx`) 기본 화면에서 세션을 뺐다.** 세션 이동·관리는
  이제 세션 탭 하나가 맡고, 팔레트에서는 `@`로만 찾는다. 대신 명령이 훨씬 늘었다 —
  `settings.show`/`scm.show`/`clients.show`(감사해보니 빠져 있었다 — rail에 이
  셋과 짝지을 data-action 버튼이 없어 `isPanel`은 안 붙였다, 패리티 대상
  아님)와 `core/keymap.js`에 등록된 모든 명령(`:` 모드가 이미 보여주던 것과 같은
  목록)까지 합쳐 "모든 기능"이 한곳에서 검색된다. 기본 화면 순서는 **최근 사용
  기능 2개 → 최근 파일 2개 → 모든 기능**(종류별로 묶여 스크롤됨) — 최근은 레이블이
  아니라 action id로 추적한다(기기별 새 설정 `palette.recentCommands`, JSON
  배열·최신순·최대 10개, 레이블은 같아도 대상이 바뀌는 `__toggle:` 계열이 있어
  레이블 비교로는 못 믿는다). 검색어를 입력하면 최근/전체 구분 없이 매치되는
  걸 평평하게 보여준다. 모바일에서는 60vh 카드 대신 전체높이 바텀시트다.

### Removed

- **`fsh claude` / `fsh agent` 제거.** 웹 서비스는 쓰지 않았고(워크트리 화면의 에이전트
  표는 `server/agents.py`가 단일 정의) 문서에만 남아 있던 명령이다. 터미널에서
  직접 `tmux`로 들어가 에이전트를 실행하면 된다.

- **Whisper(faster-whisper)와 mlx-whisper 경로.** 맥에서는 CPU 전용이라 같은 정확도에서 MLX보다 약 10배 느렸고,
  새 엔진이 모든 플랫폼을 덮는다. 이전에 고른 Whisper 모델은 설정에 안내가 뜨고 새 모델을 다시 골라야 한다.
  저사양 서버(RAM 4GB 이하)에서는 llama.cpp 엔진(약 2GB)이 부담일 수 있다.
- **Kokoro TTS 분기.** 설치 목록에 없어 한 번도 선택되지 않던 죽은 경로(Paseo의 Kokoro도 영어 전용이라 한국어 대체가 못 된다).
  TTS는 edge-tts → macOS `say`. 구현이 없던 `VT_STT_BACKEND`·`VT_TTS_BACKEND` 안내도 지웠다(`VT_STT_MODEL`로 대체).


- **스크롤백 영속화(N13)를 완전히 없앴다.** 켜면 터미널 출력을
  `~/.vt/scrollback/<session>.log`에 계속 쌓아 세션 종료·서버 재시작 이후에도
  검색·「더 불러오기」로 볼 수 있게 하는 옵트인 기능이었다. 2026-09-22 실측:
  이 토글이 **한 번도 켜진 적이 없었다** — 디스크에 남은 로그 하나는 실제
  출력이 아니라 합성 픽스처였고, 비밀값 패턴 7종 전부 0건이었다. 사용자가
  0명인 기능에서 임의의 터미널 출력(`cat .env` 결과 등)이 7일간 원격 검색
  가능한 위험만 안고 있었던 셈이라, 리댁션으로 고치는 대신 삭제했다.
  **업그레이드하면 기존에 쌓인 로그도 서버 기동 시 1회 함께 삭제된다**
  (`~/.vt/scrollback/` 통째로 — 기능과 함께 7일 정리 태스크도 사라지므로
  지우지 않으면 영원히 남는다). `~` 팔레트 검색은 그대로 동작하되 범위가
  줄었다 — 이제 열려 있는 세션의 인메모리 버퍼만 본다(끝난 세션·재시작
  이전 출력은 더 이상 찾을 수 없다. 실측상 실제로 쓰인 적 없는 능력이었다).
  제거된 API: `GET /api/sessions/{id}/scrollback`, `GET /api/scrollback/usage`.
  설정 화면 「스크롤백」 절의 영속화 토글도 함께 사라졌다(줄 수 설정은 남는다).

### Fixed

- **폰에서 터미널을 한 번 탭하기만 해도 입력 대기가 풀리던 것** (`server/terminal_reports.py`). 키보드를
  올리려고 탭하면 SGR 마우스 리포트(`ESC [ < b ; x ; y M/m`)가 올라가는데 터미널 응답으로 알아보지
  못해 사람의 입력으로 읽었다. 탭·클릭·휠은 이제 포인터 이벤트로 가른다(사람 키가 섞이거나 문법이
  틀리면 여전히 사람 입력). 실제 폰 Chrome으로 attach·새로고침·두 번째 탭·회전에서 waiting 유지,
  직접 입력하면 해제되는 것을 확인했다.
- **가로 폰에서 아래쪽 행의 메뉴가 화면 밖으로 넘치던 것** (`shell/RailRow.tsx` `Menu`). 보이는 높이가
  331px라 항목에 닿을 수 없었다. 그려진 뒤 크기를 재서 보이는 영역 안으로 당기고 넘치면 스크롤한다.
- **「뷰 편집」 닫기 버튼의 접근성 라벨이 「묶음 뷰 뷰 닫기」로 단어가 겹치던 것** (`layout/session-order.js`).

- **폰 attach·새로고침 직후 waiting이 working으로 바뀌던 문제의 근본 수정**
  (`server/terminal_reports.py`, `server/deps.py` `on_terminal_input`). tmux는 attach마다
  DA1/DA2/XTVERSION/색 질의를 보내고 xterm.js의 응답이 WS 바이너리로 올라와 「사용자가
  입력했다」로 읽혔다. 터미널 응답으로만 이뤄진 입력은 해제 신호에서 제외한다(사람 키가
  섞이면 입력). 타임아웃·캡 없음. 실측과 해제 경로 표는 `docs/ref/agents.md`.

- **접힌 레일(48px)에서 「개입 필요」 세션이 아래 목록에 한 번 더 나오던 문제 수정**
  (`shell/rail-data.ts` `compactRailRows`, `Rail.tsx`). 접힌 레일은 구역 머리글이 없어
  하나의 목록으로 그린다 — 개입 필요가 위(이름순), 나머지가 아래(이름순), 각 세션은 한 번만.
  펼친 레일은 그대로다(waiting이 두 구역에 모두 나온다).
- **만료된 기기의 세션이 최대 24시간 더 살던 문제 수정** (`server/auth/__init__.py`).
  세션 검증이 기기의 존재 여부만 보고 만료는 보지 않았다. 이제 쿠키 검증과 세션
  검증이 같은 만료 판정(`auth/devices.py`의 `_alive`)을 쓰고, 열린 WS도 60초 워치독이
  닫는다.



- **`fsh doctor`/`fsh status`가 "`fsh stop && fsh start`로 재시작하세요"라고 안내하던 것.** 이 방법은 터널
  주소를 날린다(프로젝트가 스스로 금지한 방식). `fsh restart`로 바꿨다.
- **문서의 tmux 소켓 이름이 `-L vt`로 적혀 있던 것.** 실제 기본값은 `fsh`다(이름 변경 전 잔재).
- 호출되지 않는 죽은 함수 2개(`_tmux_populate`, `_tmux_attach_or_switch`) 제거.
- **`fsh handoff desktop`이 창을 못 열던 것.** 창을 열기 직전에 `_ensure_tmux`가
  빈 `dev` 세션을 먼저 만들어, "세션이 이미 있다"는 판정에 걸려 새 창을 건너뛰었다.
  이제 붙어 있는 창이 있을 때만 건너뛰고, `dev`가 없으면 창이 세션과 `claude`를
  함께 만든다.
- **문서가 `fsh voice`/`mobile`/`start`가 터미널 창을 연다고 적었으나 코드는 열지 않던
  불일치.** 문서를 실제 동작에 맞췄다.

- **‘연결된 화면’에서 웹 브라우저 탭을 각각 세고 끊을 수 있게 수정.** 같은 tmux
  세션을 연 모바일과 데스크톱이 웹 PTY 하나를 공유하던 attach 경로를 화면별 PTY로
  바꿨다. 탭 새로고침은 같은 화면을 복구하고, 탭 종료 뒤 5초면 해당 tmux
  클라이언트가 목록에서 빠진다. 다른 화면에서 끊긴 탭은 이유를 표시하고 자동
  재연결을 멈춘다. HUD 숫자는 5초마다 갱신한다.

- **말하기 전에 2초 넘게 가만히 있으면 음성이 버려지던 것.** 무음 판정이 오디오의 앞 2초만 봤다 — 이제 전체(4샘플마다)를 본다.
- **Stop 훅 낭독이 실제 트랜스크립트를 읽지 못하던 것.** `tts_hook.sh`는 줄 최상위의 `role`을 찾았지만
  Claude Code 트랜스크립트는 `{"type":"assistant","message":{"role":...}}`라 일치하는 줄이 0이었다 — 훅이
  조용히 종료해 응답 낭독이 나온 적이 없었다(실제 트랜스크립트 96개 assistant 줄 중 최상위 role 0건으로 확인).
  두 형식을 모두 읽도록 고쳤다. 마지막 턴이 도구 호출로 끝나도 직전 text를 읽는다.
- **음성 데몬 핫키 안내가 `Ctrl+Shift+V`로 남아 있던 것.** 기본값은 `ctrl+shift+m`이다(`fsh voice`·`fsh status`·
  도움말·CLI 문서 정정).
- **STT가 이벤트 루프에서 모델을 로드하던 것.** 첫 `transcribe`가 모델 로드(수 초~수십 초)를 루프에서 동기로 했다 — 스레드로 옮겼다.
- **「다운로드된 모델」의 크기가 틀리고 삭제해도 공간이 안 돌아오던 것.** 캐시의 링크를 따라가며 더해 모든 모델이
  두 배로 보였고(base 141MB → 296MB), 새 HF 캐시(xet)는 가중치가 폴더 밖 `hub/blobs/`에 있어 어떤 모델은 크기가
  거의 0으로 보이고 폴더만 지우면 고아 파일이 남았다. 실제 파일을 한 번씩만 세고, 삭제 때 폴더 밖 가중치도 함께 지운다
  (다른 모델이 같이 쓰는 파일은 남긴다). 직접 입력한 모델도 관리 목록에 보인다.


- **부팅 직후 자동 시작에서 새 터널 주소가 Notion에 게시되지 않던 것.** 훅 게시 전
  주소가 살아 있는지 보는 확인(`_tunnel_url_alive`)이 약 15초만 기다려, DNS가 늦게
  퍼진 새 quick tunnel을 죽은 주소로 판정하고 게시를 건너뛰었다(10/1 08:08). 약
  60초(20회×3초, `VT_TUNNEL_ALIVE_TRIES`)까지 기다린다. 살아 있는 주소는 첫 시도에
  통과한다.

- **상단 탭에 상태 원이 두 개씩 떴다 하나로 줄던 것.** 끝났는데 안 본 탭에
  상태 점(done)과 「읽지 않음」 점이 나란히 그려졌는데, 읽지 않음 색이 `--info`
  = `--color-st-done`이라 같은 파란 점 두 개로 보였고 탭을 보면 하나로 줄었다.
  읽지 않음을 별도 점 대신 상태 점 둘레의 링(`.status-dot.unseen`)으로 합쳤다
  (`layout/tabbar.js`) — 자리는 늘 하나다.

- **레일·플릿이 세션 목록을 5초마다, git 배지를 60초마다 다시 받아 오던 것.**
  세션 목록(`/api/tmux/sessions`)은 이제 `/ws-workspace`의 `tmux_sessions`로 바뀔
  때만 온다(서버 감시 하나, 연결이 있을 때만 5초 주기, API를 거친 생성·종료·이름
  변경·붙기는 즉시). git 배지는 이번 릴리스의 파일 감시(`/ws-fs-watch`의 `repo`)를
  받아 바뀌었을 때만 다시 센다 — 바뀌어도 30초보다 자주는 안 세고, 감시가 없거나
  거절되면(저장소 아님·경계 밖·감시 실패) 예전 60초로 돌아간다. 같은 폴더의 세션
  여럿이 같은 git status를 동시에 여러 번 부르던 것도 한 번으로 묶었다. 서버 감시는
  화면이 백그라운드라고 알리면 쉰다 — 안 그러면 예전 폴링이 `document.hidden`으로
  쉬던 숨은 탭에서 오히려 일이 는다(실측 120초 서버 CPU 0.12s → 0.88s, 고친 뒤
  0.14s). 실측(같은 기계, 옛 코드와 나란히, 실브라우저 120초): `/api` 요청 84 →
  33건(세션 목록 17 → 3, git status 8 → 2), 파일 수정 → 배지 최대 60초 → 최대 30초,
  탭 셋일 때 서버 CPU 2.44s → 1.44s. 탭 하나일 때 서버 CPU는 그대로다(1.07s →
  1.13s, 측정 오차 범위) — 줄어드는 것은 요청 수·호스트 전환 중계이고, 서버 일은
  화면 수와 무관해진다. 터미널에서 직접 `tmux new` 한 세션은 예전처럼 최대 5초.

- **레일·플릿이 에이전트 상태를 4초마다 다시 받아 오던 것.** 상태 세부(도구·
  경과·질문)는 `/ws-agent`가 이미 push하고 있었는데 화면은 그걸 안 쓰고
  `/api/agent/status`·`/api/agents`를 4초마다 따로 긁었다(86분에 1,850회, 호스트
  전환 중이면 중계까지 두 번). 이제 `agent/state.js` 저장소가 세부와 에이전트
  이름까지 들고, 레일·플릿은 거기서 읽는다. 이름은 서버가 감시 하나로 모아
  바뀔 때만 `agents_change`로 보낸다(연결이 있을 때만 5초 주기, 훅 이벤트면
  즉시). HTTP는 WS가 끊긴 동안을 위한 60초 안전망만 남았다. 실측(격리 서버·
  실브라우저 62초): 두 엔드포인트 각 15회 → 1회, 훅 상태는 즉시, CLI가 바뀌면
  5초 안에 마크가 바뀐다. 겸해서 `/api/agents`·`/ws-agent` 스냅샷이 tmux
  서브프로세스를 이벤트 루프에서 바로 돌리던 것을 스레드로 넘겼고, 스냅샷의
  에이전트 이름에 엔트리 우선 규칙이 빠져 있던 것도 맞췄다.

- **사용량 게이지가 불릴 때마다 서버 전체가 수백 ms씩 멈추던 것.** Codex 토큰이
  만료된 기계에서는 `usage/codex.py`가 실패 결과를 캐시하지 않아 `/api/usage`·
  `/api/capabilities`가 호출될 때마다 외부 HTTPS를 새로 쳤고(86분에 380회),
  `/api/usage`는 그걸 async 핸들러에서 바로 불러 그동안 터미널 입출력까지
  전부 멎었다. 실측(같은 기계, 옛 서버 → 새 서버): `/api/usage` 190~830ms →
  1~2ms(캐시 적중), 외부 요청이 실제로 나가는 순간 다른 요청의 최악 지연
  325ms → 2ms, `/api/capabilities` 90~210ms → 1~2ms. 실패도 60초 캐시하되
  auth.json이 바뀌면(재로그인) 바로 다시 보고, 동시 호출은 조회 한 번을
  같이 쓴다. `/api/usage`는 `asyncio.to_thread`로 넘기고, 블로킹 가드
  (`test_no_blocking_in_async.py`)에 codex 사용량 함수들을 올렸다.
- **Ctrl+Shift+V 붙여넣기가 다른 세션에도 한 번 더 들어가던 것.** 단축키는
  0.25초 뒤 "활성 세션"에 대체 붙여넣기를 예약하는데, 브라우저 paste 이벤트는
  이벤트를 받은 세션의 예약만 취소했다 — 둘이 다르면 다른 세션에 또 들어갔다
  (`term/keymap-actions.js`, `term/clipboard.js`). 대상은 포커스된 터미널이
  먼저이고, paste 이벤트는 모든 예약을 취소한다. 서버 로그로 요청당 1건·1세션을
  확인했다.
- **터널 로그가 섞이면 `fsh`가 "Binary file … matches"를 주소로 알던 것.** 다른
  cloudflared가 `/tmp/cloudflared.log`를 덮어쓰면 원래 프로세스가 예전 위치에
  계속 써서 중간이 NUL로 차고, BSD grep이 주소 대신 그 문구를 냈다 — 재시작이
  멈추고 주소 변경 훅이 그 문구를 Notion에 보내려 했다(400으로 실패). 로그 읽기를
  `_quick_tunnel_url_from_log`(`grep -a`, 마지막 주소) 하나로 모으고, 훅은 주소가
  실제로 응답할 때만 게시한다(000·530은 게시 안 함, 502는 살아 있음).

- **폰에서 터미널의 파일 경로·URL을 탭해도 열리지 않던 것.** 터치 탭을 캔버스로
  넘길 때 `mousedown/mouseup/click`만 합성해서, 링크를 "마우스를 올렸을 때"
  찾아 두는 xterm이 탭에서는 링크를 잡지 못했다(`term/xterm-setup.js`).
  `mousemove`를 먼저 보낸다. 데스크톱 클릭은 원래부터 정상이었다.

- **헤더 칩·레일 호스트 스위처·터미널 칸이 서로 다른 호스트를 말하던 것**
  (`term/host-view.js`, `shell/Rail.tsx`, `shell/HeaderExtras.tsx`,
  `layout/panes.js`). 스위처는 "목록 필터"라 M5로 바꿔도 칸은 M1 세션 그대로였고,
  칩은 로그인한 서버 이름을 부팅 때 한 번 읽어 고정했다. 이제 셋 다 **활성 칸의
  호스트**를 따른다: 스위처로 고르면 화면이 그 호스트의 열린 칸으로(없으면 그
  호스트 전용 빈 탭으로 — 빈 칸에 "이 호스트에 새 세션") 가고, 다른 칸을 누르면
  스위처가 따라오며, 칩은 원격이면 `M5 · M1 경유`로 적는다.

- **원격 세션이 사라져도 탭이 죽은 화면을 그대로 들고 있던 것** (`routes/
  peer.py` `peer_ws`). 상대 쪽 소켓이 브라우저 메시지만 기다려서, 세션이
  없어져도 다음 재연결 때에야 알았다. 이제 attach PTY가 끝나고 세션도 없으면
  바로 4404로 닫아 탭에 "재연결 중단"이 즉시 뜬다. 세션이 살아 있는데 이
  화면만 끊긴 경우(「이 화면만 남기기」)는 그대로 둔다.

- **원격 세션이 사라진 탭이 끝없이 재연결하던 것** (`routes/peer_proxy.py`).
  프록시가 상대의 종료 코드(4404 세션 없음·4401 인증 거부)를 버리고 1000으로
  닫아서, 브라우저가 "다시 붙으면 되는 끊김"으로 알아듣고 계속 재시도했다.
  이제 4004/4001로 옮겨 브라우저가 재시도를 멈춘다.

- **모바일 터미널에서 선택 손잡이를 드래그해도 전혀 안 움직이던 것 — 실기기로만
  잡히던 버그.** 지금까지의 검증은 전부 CDP 에뮬레이션이었는데, 실제 안드로이드
  폰 + Chrome 원격 디버깅(`chrome://inspect`)으로 진짜 `Input.dispatchTouchEvent`를
  꽂아보니 손잡이(`.vt-term-handle`)가 터치 이벤트를 하나도 못 받고 있었다.
  원인: xterm의 `AccessibilityManager`가 `.xterm-accessibility`에 인라인
  `style="pointer-events:auto"`를 직접 박는다(벤더 CSS의 `:not(.debug)` 규칙은
  `pointer-events:none`인데 인라인이 항상 이긴다) — 그 레이어의 `z-index:10`이
  손잡이 컨테이너의 `z-index:5`보다 위였다. 둘 다 `.vt-term-wrap`의 형제이고
  그 사이에 stacking context를 만드는 조상이 없어 같은 스택에서 숫자로 경합하고,
  손잡이는 시각적으로만 맨 위지 실제 히트테스트는 접근성 레이어의 숨은 행
  `<div>`가 먼저 먹었다. 꾹 눌러 선택 "시작"은 무사했다(그 리스너는 wrapper에
  달려 버블링만 타면 됐다) — 손잡이 드래그만 죽어 있었다(리스너가 손잡이 자신에
  직접 달려 버블링 경로 밖이었다). `.vt-term-select-handles`를 `z-index:11`로
  올려 고쳤다. 계측된 리스너로 확인: 고치기 전엔 손잡이에 `pointerdown`조차
  0번, 고친 뒤엔 드래그 전체 시퀀스가 정상 수신되고 화면의 파란 선택 영역도
  실제로 늘어났다.

- **설정 화면 모바일 결함 다섯 가지** (계정 및 보안·MCP·범용 컨트롤). 등록 기기
  표가 화면 밖으로 넘쳤던 것(감지 커버리지 표처럼 `.vt-set-covtable-host`로
  가로 스크롤을 씌웠다). ON/OFF 토글이 화면 폭 전체로 늘어났던 것(좁은 화면용
  `.vt-set-row{align-items:stretch}`를 그대로 받은 것 — `.vt-toggle`만
  `align-self:flex-start`로 되돌렸다). 슬라이더 손잡이가 터치에서 계속 12px
  이었던 것(호버로 커지는 데스크톱 어포던스라 터치에선 절대 안 커졌다 —
  20px로). MCP 서버 행의 한글 설명이 모노스페이스로 그려지던 것(`.vt-mcp-meta`/
  `.vt-mcp-verify`를 `--ui`로). MCP 켬/끔·검증 칩이 20px라 손가락 표적이 안
  되던 것(태그 칩은 그대로 두고 이 둘만 32px로 — 44px는 옆 태그 칩과 겹친다).

- **빠른 열기 "모든 기능" 목록이 10개인데 화면엔 3개만 보이고 스크롤도 안 되던 것.**
  결과 목록 칸(`vt-qo-body`)이 코드 뷰어의 스크롤 칸(`vt-vw-body`)과 이름만 닮았지
  실은 같은 규칙을 하나도 안 물려받고 있었다 — `flex:1 1 auto`도 `overflow:auto`도
  자기 몫이 없어 내용 높이만큼 그냥 늘어났고(실측: `getComputedStyle().overflow`가
  `visible`, `scrollHeight === clientHeight`), 바깥 카드가 `max-height` +
  `overflow:hidden`으로 덮여 있어 그 늘어난 부분이 스크롤 없이 그냥 잘렸다 —
  "스크롤이 안 됨"이 아니라 "스크롤할 대상 자체가 없어서 넘친 게 통째로 잘림"이었다.
  `.vt-qo-body{ flex:1 1 auto; min-height:0; overflow:auto; }`로 고쳤다.

- **키맵의 `viewer`(⌃⇧E 코드 뷰어)와 `paste`(⌃⇧V 붙여넣기)가 눌러도 아무 일도
  안 하던 것.** `core/keymap.js`의 `ACTIONS` 표에 레이블·기본 조합은 있었는데
  `register()`가 아예 없어 죽은 단축키였다(감사 중 전수 grep으로 발견 — 실행
  핸들러가 있는 액션은 하나도 없었다). `viewer`는 기존 `viewer.show`(빠른 열기를
  연다)로, `paste`는 `activeSessionId()`가 가리키는 세션에 `pasteFromClipboard`를
  호출하도록 연결했다(`term/keymap-actions.js` — 소유 모듈이 키보드를 몰라도 되게
  분리해 둔, 이미 있던 그 파일).

- **설정 구독 콜백이 다른 설정이 바뀔 때마다 키바 접힘 상태를 잘못 덮어쓰던 것.**
  `core/settings.js`의 `set()`은 바뀐 키 하나만(`{ [키]: 값 }`) 구독자에게
  알리는데, 새로 옮긴 키바 접힘 로직이 이걸 "항상 전체 설정 스냅샷"으로
  잘못 가정했다 — 그래서 모바일 하단 탭만 바꿔도(그 자체가 `ui.mobile.home`을
  저장한다) 알림에 `keybar.collapsed`가 없는 걸 "거짓"으로 오독해 키바가
  저절로 펼쳐지고, 그 잘못된 값이 기기 설정에 그대로 저장됐다. 알림에 그
  키가 실제로 들어 있는지 먼저 확인하도록 고쳤다.

- **모바일 헤더에 데스크톱 탭 줄(`#vt-wtabs`)이 탭 2개 이상일 때 다시 새던 것.**
  이 파일의 위 "모바일 헤더가 더 이상 탭마다 달라지지 않는다" 수정이 실은
  `80-dock.css`의 무조건 `#vt-wtabs{display:flex}`(탭 가로 스크롤 기능,
  legacy 레이어에서 더 뒤에 실려 이긴다)에 안 먹히고 있었다 — 탭이 1개일
  때는 `tabbar.js` 자신이 `hidden` 속성으로 먼저 숨겨서 우연히 안 드러났을
  뿐이다. `!important`로 확실히 이기게 했다.

- **모바일 바텀시트(세션 관리 시트 등)의 마지막 줄이 하단 내비 밑에 깔려 눌리지
  않던 것.** `.vt-session-sheet`의 아래쪽 padding이 safe-area만 보고 있어서,
  시트 내용이 화면 하단까지 닿으면 그 부분이 하단 내비(z-index가 더 높다)
  밑에 깔렸다. 세션 탭의 새 꾹 눌러 메뉴가 같은 클래스를 쓰다 "취소" 버튼이
  안 눌려서 발견했다 — 기존 세션 관리 시트도 내용이 짧아 아무도 못 봤을 뿐
  같은 결함이 있었다. 바로 위 항목과 같은 두 갈래 처방(키보드가 뜨면 원래
  padding으로).

- **모바일에서 특수키 바를 펼치면 터미널 마지막 줄(프롬프트·tmux 상태줄)이 하단
  내비 밑에 깔리던 것.** `#terminal-container`의 아래쪽 여백이 keybar 실측 높이만
  빼고 있어서, compact(<720px)에서 항상 존재하는 하단 내비 52px는 계산에서 빠져
  있었다. 소프트 키보드가 열리면 내비 자체가 사라지므로 그때는 52px를 더하지
  않는다.

- **세션이 하나도 없을 때 창 크기를 바꾸면(폰 회전) 스크립트 오류가 나던 것.** 창 크기
  핸들러가 트리 렌더와 달리 컨테이너 준비 여부를 확인하지 않았다.

- **설정 → MCP가 열 때마다 10초 멈추고, codex 플러그인이 안 보이고, codex 플러그인을
  끌 수 없던 것**. `codex plugin list --json`은 원격 마켓플레이스까지 조회해
  단독으로 19초가 걸리는데 제한이 10초라 매번 시간 초과였다. 화면은 세 요청을 한꺼번에
  기다려 섹션 전체가 10초 멈췄고, 실패는 버려져 「설치된 플러그인이 없습니다」로 보였고,
  토글할 때마다 또 10초였다. codex 플러그인 토글은 같은 조회를 파일 락을 쥔 채 부르다
  실패했다. 이제 서버 목록이 먼저 뜨고 플러그인 칸만 따로 채워진다. 설치 목록은 10분
  캐시(제한 30초, 「새로고침」으로 즉시 갱신), 켬/끔은 매번 `config.toml`에서 읽는다.
  조회 실패는 실패로 표시한다. 서버 쪽 조작은 플러그인을 다시 읽지 않는다.

- **MCP 헬스체크가 틀린 실패를 보고하던 것 셋**.
  (1) codex 설정의 리터럴 `env`를 검증 스폰에 통째로 안 넘겨, 키가 적혀 있는 서버도
  키 없이 떠서 실패로 보고됐다. (2) 값을 구하지 못한 변수가 있어도 `${…}` 글자 그대로
  띄워 "실패"라고 했다 — 이제 띄우지 않고 `unverified` + 모자란 변수 **이름**을 돌려준다
  (에이전트 셸에는 그 변수가 있을 수 있으므로 실패가 아니다). (3) codex는 서버에 자기
  환경을 통째로 주지 않는데(허용 목록 + `env_vars`만) 검증은 통째로 줘서, codex 안에서는
  실패할 서버가 검증에서는 통과할 수 있었다 — 같은 허용 목록으로 띄운다.
- **자격증명이 있는 MCP 서버를 agy로 복제하면 조용히 안 돌던 것**. agy 1.2.7은
  설정의 `${VAR}`·`$VAR`를 확장하지 않는다(격리 HOME 실측). 복제는 `${FSH_MCP_…}`를
  적었으므로 서버가 그 글자를 받았다. 이제 env·headers가 있는 서버의 agy 복제는 이유와
  함께 거절한다. 설정 화면도 agy의 `${…}`를 "확장되지 않는다"로 경고한다.

- **부팅 도중 오류가 나면 요청하지 않은 터미널 세션이 생기던 것**.
  `bootApp()`의 예외 처리가 어떤 오류든 `createSession()`으로 받아서, 부팅 중
  새로고침·터널이 잠깐 끊김·서버 재시작 직후 접속만으로 서버에 셸 세션이 하나씩
  생겼다. 다음 접속에서는 그 세션 때문에 온보딩도 안 떴다. 이제 부팅이 실패하면
  온보딩과 경고 토스트를 띄우고 세션은 사용자가 만든다. 떠나는 페이지의 부팅
  실패는 무시한다. 이 결함이 e2e 온보딩 테스트의 간헐 실패(2026-09-21 조사,
  미해결로 남아 있던 것)의 원인이었다.

- **첨부 패널 공유 목록의 [복사]·[공유 취소] 버튼이 빈 상자로 그려지던 것.**
  아이콘 이름 자리에 사람이 읽는 낱말('복사'·'지금 취소')이 들어가 있어서
  `icons.js`가 빈 문자열을 돌려주고 있었다(`console.warn`만 남았다).

- **승인 거절·ESC 뒤 working이 남던 문제와 실화면 감지 어긋남** (`server/agent_prompt_detect.py`, `agent_status.py`, `server/detect/*.toml`). Claude Code는 승인을 거절하거나 ESC로 끊어도 훅을 내지 않아 화면은 빈 입력줄인데 엔트리가 working(tool=Bash)으로 TTL까지 남았다. detect toml에 interrupt 문구(`Interrupted`)를 두고 화면이 새로 그려지는 순간 waiting/working을 done으로 마친다. 실제 TUI는 단어마다 색상 코드를 끼우고 줄 사이를 절대 커서 이동으로 잇기 때문에 원본 바이트 매칭이 선택 화면 안내줄을 못 잡았다 — 감지 윈도우를 ANSI 제거 텍스트로 바꿨다. 거절/ESC로 끝난 엔트리는 다음 화면 프롬프트를 받고, PermissionRequest 훅이 화면이 먼저 뽑은 선택지를 지우지 않는다. 실측 표는 `docs/ref/session-view-measurements.md`.

- **폰 Fleet 승인 선택지가 재그림마다 불어나던 것과 승인 버튼 터치 크기** (`server/agent_prompt_detect.py`, `styles/screens/60-mobile-hud.css`). 전체화면 TUI가 대화상자를 다시 그리면 감지 윈도우에 같은 선택지가 여러 벌 들어 Fleet 인라인 승인 버튼이 1·2·3·1·2·3으로 떴다. 같은 키는 한 번만 두고 가장 최근 라벨로 덮는다. 승인 버튼은 높이 24px였던 것을 Fleet 승인 줄에서 44px로, 간격은 8px로 키웠다(실기기 SM_A5260 실측).

- **`hidden` 속성이 컴포넌트 `display`에 지던 것** (`styles/layers/reset.css`, `components.css`). `.vt-btn`의 `inline-flex`가 UA의 `[hidden]`을 이겨 기본 hidden인 「다시 보내기」(`#mic-retry-btn`)가 폭 720px 이상 화면에 늘 떠 있었다. base 레이어에 `[hidden]{display:none !important}`를 둔다. 「연결된 화면」 시트의 닫기·끊기·이 화면만 남기기 버튼과 행은 모바일(720px 미만)에서만 44px로 키웠다.

- **모바일 세션 시트의 「맥에서 열기」 버튼이 브라우저 기본 모양이던 문제 수정** (`picker.js`, `styles/screens/10-shell.css`). 마크업에 `vt-menu-item` 클래스가 빠져 컴포넌트 스타일이 안 걸렸다. 다른 목록 행 버튼과 같은 모양(아이콘 + 왼쪽 정렬)으로 통일했다.

## [2.2.0] — 2026-09-22

### Added

- **노출 포트에 접근 제어 3모드 — `public`/`session`/`pin`.** `fsh tunnel expose`가
  지금까지 "URL 아는 사람 누구나"뿐이었다. 이제 `--mode session`(로그인한 기기만,
  **기본값**) · `--mode pin`(서버가 만들어주는 코드) · `--mode public`(기존 동작,
  명시해야 열림)을 고를 수 있다. `fsh tunnel pin <port>`로 코드만 재발급하거나
  `fsh tunnel mode <port> <mode>`로 모드만 바꿀 수 있고, 둘 다 터널·URL을 그대로
  둔다. 웹 UI(포트 대시보드의 "공개" 버튼)도 같은 3지 선택 다이얼로그를 띄운다.
  **동작 변경**: 기존에 `fsh tunnel expose`로 열던 스크립트는 이제 로그인 없이는
  못 들어온다 — 예전과 같은 공개 동작이 필요하면 `--mode public`을 명시해야 한다.
  구조: 모든 모드가 FarShell 자신의 리버스 프록시를 거친다(노출 포트마다 전용
  loopback 리스너, 라우트 3개뿐 — FarShell API는 거기 없다). 설계 근거와 폐기한
  대안: `docs/plan-2.2/00-port-access.md`.

### Changed

- **`fsh restart` — 서버만 다시 띄우고 접속 주소는 그대로 둔다.** 지금까지 코드를
  반영하려면 `fsh stop && fsh start` 말고는 방법이 없었는데, 그 `stop`이 터널까지
  죽여서 **재시작할 때마다 접속 URL이 통째로 바뀌었다.** 익명 터널은 주소가
  cloudflared 프로세스 수명에 묶여 있어서, 북마크·열어둔 탭·폰 홈화면 아이콘이 매번
  같이 죽는다. 그런데 터널을 죽일 이유가 없었다 — cloudflared를 살려 둔 채 백엔드만
  재기동하면 내려가 있는 동안 502를 내다가 저절로 복구되고 주소는 그대로다(실측).
  `fsh stop --keep-tunnel`로 입구(터널·워치독·`fsh tunnel expose`로 연 포트 터널)를
  남길 수 있고, `fsh restart`가 그것 + 시작이다. 전후 주소를 비교해 유지됐는지
  알려준다. `fsh stop`의 기본 동작은 그대로 전부 내린다.

- **터널 URL 변경 훅이 주소가 실제로 바뀌었을 때만 나간다.** 터널을 재사용하면 같은
  주소를 계속 다시 게시하게 되는데, 훅의 계약은 "URL이 바뀔 때 호출"이다(노션에
  게시한다면 블록 타임스탬프만 의미 없이 계속 바뀐다). 기존엔 ngrok 고정 도메인에만
  걸려 있던 판정을 제공자와 무관하게 적용한다. 게이트는 `start`에만 건다 —
  `expose`/`unexpose`는 메인 주소가 그대로여도 목록이 바뀌고, `fsh tunnel hook`
  (manual)은 사용자가 직접 부른 것이며, `stop`은 주소가 없다는 것 자체가 알릴
  내용이다. `stop`일 때는 `$VT_TUNNEL_MAIN_URL`도 빈 값으로 간다(이전에는 이미
  죽은 주소가 그대로 실려 나갔다).

- **서버에 닿지 못하면 화면 상단이 그렇다고 알린다.** Service Worker는 네트워크가
  실패하면 캐시해 둔 앱 껍데기를 대신 내준다 — 오프라인에서도 화면이 뜨는 건
  이점이지만, 그 바람에 **죽은 주소로 들어가도 UI가 멀쩡히 그려졌다.** 사용자에게는
  "접속은 됐는데 아무것도 안 된다"로 보이고 서버 로그에는 요청이 한 줄도 안 남아,
  양쪽 어디에서도 원인이 안 보였다. 이제 앱이 자기 요청의 실패를 세어 직접 말한다.
  주소에 아예 못 닿는 경우와(`fsh status`로 현재 주소를 확인하라고 안내) 입구는
  살아 있는데 서버가 내려간 경우(502/503/504 — 재시작 중이면 곧 복구된다고 안내)를
  구분해 문구가 다르다. **로그인이 필요한 401은 도달 불가로 치지 않는다** — 서버가
  멀쩡히 답한 것이고 로그인 화면이 처리할 일이다. wifi↔LTE 전환 같은 찰나의 끊김에
  화면이 번쩍이지 않도록 연속 실패 2회부터 띄우고, 한 번이라도 정상 응답이 오면
  즉시 사라진다.

- **큐·파일·포트·소스컨트롤·사용량 패널을 터미널 분할 칸에도 배치할 수 있다.**
  빈 칸의 선택 화면에서 패널을 열거나, **dock 탭을 칸 위로 끌어다 놓으면** 된다
  (가장자리에 놓으면 그 방향으로 분할, 가운데에 놓으면 그 칸을 교체한다). 끌어낸
  탭이 dock에 펼쳐져 있던 탭이면 dock은 접힌다 — 같은 화면이 두 곳에 동시에
  보이지 않는다. 패널 배치는 터미널·코드 뷰어와 같은 트리에 저장되며, 살아있는 세션이
  하나도 없는 패널 전용 화면도 새로고침 뒤 복원된다.

- **모바일 화면을 하나의 5개 화면 내비게이션으로 정리했다.** `작업`·`터미널`뿐
  아니라 `변경`·`큐`·`더보기`도 현재 화면 상태를 표시하고, Android/브라우저
  뒤로가기는 페이지를 떠나기 전에 열린 패널을 닫는다. 중복되던 24px 상태 줄은
  제거하고 대기 수를 `작업` 배지로 옮겼다. 작업 화면의 상단에는 워크스페이스와
  호스트만, 터미널에는 현재 세션 위치(`2/5`)와 빠른 열기만 남겼다. 빈 작업
  화면에는 tmux/일반 터미널 생성 버튼을 제공하며, 보이지 않는 작업 화면의
  폴링은 멈춘다. compact 판정은 CSS와 같은 폭 720px 기준으로 통일했다.

- **설정 화면의 정보 구조와 모바일 탐색을 다시 구성했다.** 데스크톱은 880px
  중앙 모달 안에서 7개 범주와 관련 항목 그룹을 한눈에 찾게 했고, 모바일은
  마지막 탭을 `더보기`로 바꿔 파일·포트·사용량 도구와 설정 목록을 먼저 보여준
  뒤 상세로 이동하게 했다. 각 설정에는 적용 범위(`이 기기`/`모든 기기`)와
  자동 저장 상태를 표시하고, 폼 라벨 연결·44px 터치 영역·슬라이더 숫자 입력을
  추가했다. 설정 검색, 변경된 값을 기본값으로 되돌리는 행 액션, 스크롤백의
  2천·5천·1만 줄 빠른 선택도 제공한다.

- **데스크톱에서 파일을 끌어다 놓아 올릴 수 있다.** 터미널 칸에 놓으면 올린 뒤
  그 칸의 세션에 경로를 붙여넣고, 파일 패널에 놓으면 목록만 갱신한다. 여러 개를
  한 번에 놓을 수 있고 파일 선택 대화상자도 여러 개를 받는다. 폴더는 건너뛴다.

### Fixed

- **터널을 내려도(`fsh stop`) 훅에 종료를 알리지 않아, 게시해 둔 페이지가 죽은
  URL을 계속 가리켰다.** 익명 터널은 내릴 때마다 주소가 죽는데 `VT_TUNNEL_EVENT`
  에 `stop`이 없어 그 사실을 전달할 방법이 없었다. `stop`은 stdin이 비어서
  오는 유일한 이벤트이고(URL이 없다는 게 곧 알릴 내용이다), 터널이 실제로
  떠 있었을 때만 쏜다 — 이미 꺼진 채로 `fsh stop`을 또 쳐도 훅을 다시 건드리지
  않는다.

- **레일에서 그룹으로 묶인 세션을 클릭하면 짝 세션이 사라지던 문제를 고쳤다.**
  세션 클릭이 그 세션이 있는 화면으로 이동하는 대신 지금 활성 칸에 배정돼,
  화면은 분할된 채로 남는데 짝은 트리에서 지워지고 클릭한 세션만 보였다.
  레일·팔레트·플릿·저장소 시트·원격 접속·tmux 재접속의 "이미 열려 있으면
  전환" 진입점을 전부 화면 이동으로 통일했다 — 트리는 건드리지 않는다.

- **세션 이름의 단일 진실을 tmux 세션 이름 자체로 옮겼다.** 예전엔 rename한
  뒤 tmux 밖(iTerm2·다른 기기)에서 이름이 또 바뀌어도 이 화면만 옛 이름을
  계속 보여주는 두 번째 진실이 있었다. tmux 세션의 rename은 이제 tmux
  세션명 규칙(영숫자·dash·underscore)을 따라야 하고, 어기거나 이름이
  겹치면 이유를 알려준다.

- **레일에서 세션을 다른 화면의 칸으로 끌어다 그룹을 만들면, 원래 있던
  솔로 화면이 자동으로 닫힌다.** 안 지워지면 같은 세션이 두 화면에 동시에
  남아 옛 화면이 그대로 위에 떠 있거나, 레일에서 그 세션을 클릭했을 때
  그룹이 아니라 엉뚱한 옛 화면으로 가는 문제가 있었다.

- **파일을 화면 아무 곳에나 떨어뜨리면 브라우저가 그 파일로 이동해 터미널 화면이
  통째로 날아가던 문제를 고쳤다.** 받는 자리가 아닌 곳에 놓으면 아무 일도 일어나지
  않고 어디에 놓아야 하는지만 알려준다.

- **모바일에서 터미널 텍스트를 선택하려 하면 키보드가 계속 열리던 문제를
  고쳤다.** 키바의 텍스트 선택 모드는 xterm 숨은 입력의 포커스를 해제하고
  소프트 키보드를 닫은 뒤 브라우저 선택 핸들을 사용할 수 있게 한다. 선택 중에는
  터치 스크롤과 캔버스 탭 전달을 멈추고 `복사`·`완료`를 표시한다. 키보드가 열린
  일반 입력 상태에서는 하단 내비를 숨겨 터미널·키바의 세로 공간도 회수한다.

- **CI가 2026-09-07부터 죽어 있었다 — 테스트가 러너 VM을 죽이고 있었다.**
  `server` 잡 3개가 매번 45분을 돌다 "The runner has received a shutdown
  signal"로 사라졌고, 그렇게 죽은 잡은 GitHub이 로그를 업로드하지 않아 원인이
  10일 넘게 **보이지 않았다.** 연쇄로 쌓여 있던 결함 다섯을 벗겨냈다.

  1. **`actions/setup-python`의 `cache: 'pip'`이 의존성 파일을 못 찾았다.**
     기본 탐색 대상이 `requirements.txt`/`pyproject.toml`뿐인데 이 저장소는
     `requirements-<프로필>.txt` 셋이라 하나도 안 걸렸고, 액션은 그걸 경고가
     아니라 에러로 끝낸다 — **`pip install`도 `pytest`도 실행되기 전에** 잡이
     5초 만에 죽었다. `cache-dependency-path`로 각 잡이 실제로 설치하는 파일을
     명시한다. 이 에러가 아래 넷을 전부 가리고 있었다.

  2. **`os.pathconf(fd, …)`에 음수 fd가 들어가면 리눅스에서 프로세스가 죽는다.**
     CPython은 `-1`을 "fd가 주어지지 않았다"는 센티넬로 쓰므로(`path_t.fd`)
     정수 -1을 넘기면 fd 분기가 아니라 **경로 문자열 분기**로 빠져
     `pathconf(NULL, …)`을 부른다. macOS libc는 EFAULT를 돌려줘 기존 `except
     OSError`가 받아냈지만 glibc는 NULL을 그대로 역참조해 SIGSEGV로 끝난다
     (실측: 3.11~3.13은 EFAULT, 3.14는 EBADF로 고쳐짐). 세션이 방금 죽어
     `fd = -1`인 경우는 `input_mode`가 실제로 다루는 상황이라 가정이 아니다.

  3. **가짜 `pid=1`이 `killpg(1, SIGKILL)`로 러너 VM을 죽였다 — 45분 행의 진짜
     원인.** 테스트 둘이 `PTYSession(pid=1, fd=1)`로 가짜 세션을 만들고
     `TestClient`를 썼는데, 앱 lifespan 종료의 `destroy_all()`이 거기로
     내려오면서 `os.getpgid(1)`=1이고 그게 우리 프로세스 그룹과 달라 group kill이
     "안전"으로 판정됐다. **프로세스 그룹 1에 SIGKILL**이다. `fd=1`은 덤으로
     서버 자신의 stdout을 닫았다. `destroy_session`에 불변식 둘을 세운다:
     **pid가 `None`·0·1·음수면 시그널도 `waitpid`도 보내지 않고**(POSIX에서 그
     값들은 "그 프로세스"가 아니다 — 0은 내 프로세스 그룹, -1은 닿는 모든
     프로세스, 1은 init), **fd 0·1·2는 닫지 않는다.** 진짜 자식 pid는 2 이상,
     PTY master fd는 3 이상이라 정상 경로는 그대로다. 회귀 가드 6건 추가.
     macOS(EPERM)와 컨테이너(pytest 자신이 pgid 1)에서는 재현되지 않는다 —
     그 조합이 원인을 오래 가렸다.

  4. **리눅스 전용 실측 단언 둘.** `_PC_MAX_CANON`은 리눅스에서 **255**다
     (POSIX `_POSIX_MAX_CANON`) — 주석이 "4096(N_TTY_BUF_SIZE), 미측정"이라고
     적어둔 추정은 틀렸다(한 줄 한계는 커널 버퍼 크기가 아니다). 그리고 출력
     배치 테스트가 셸 프롬프트의 도착 시점에 기대고 있었다(맥은 안 옴 ·
     컨테이너는 같은 배치 · CI는 별도 broadcast — 셋 다 정상 동작이다).

  5. **tmux 테스트 셋이 소켓 이름을 공유해 경쟁했다.** 픽스처의 `kill-server`는
     요청만 보내고 돌아오는데, 서버가 실제로 내려가기 전에 다음 테스트가 같은
     소켓에 `new-session`을 치면 죽는다. 느린 러너에서만 드러난다.
     `test_tmux_paste.py`가 이미 쓰던 uuid 소켓 관용구를 나머지에도 적용했다.

  진단 장치도 남겼다 — `timeout --signal=ABRT`로 **스텝이 스스로 끝나게** 만들고
  (잡이 밖에서 취소되면 GitHub이 로그를 통째로 버린다) `faulthandler_timeout`이
  멈춘 자리의 스레드 스택을 찍는다. 범인은 테스트 파일을 4→8묶음→**파일당 잡**
  으로 쪼개 특정했다.

- **`e2e` 잡이 추가된 이래 한 번도 실행된 적이 없었다.** 2026-09-08에 들어왔는데
  바로 위 캐시 에러에 막혀 있었고, 그 사이 화면이 세션 그룹 재설계로 크게 바뀌어 테스트만
  옛 DOM에 남았다. 12건을 되살렸다 — 대부분 낡은 선택자·API였지만(`openWorktreeTab`
  → `openGroupTab`, 스킨 칩의 설정 패널 이식, 레일 행 클래스 조합, `--vt-wgrail-w`가
  `min()` 식으로 바뀐 것 등) **진짜 결함이 하나 있었다**: `.vt-onboarding`(z 500)이
  폰의 홈 화면인 `#vt-fleet-slot`(z 90)을 통째로 덮어, 세션이 0개일 때 호스트
  스위처가 클릭을 못 받았다 — C1이 없애려던 "폰에서는 호스트를 바꿀 방법이
  아예 없다"로 되돌아가 있었다. 온보딩이 뜨는 조건과 그 화면을 여는 조건이 같아
  **항상** 겹친다. 플릿 홈이 떠 있으면 온보딩을 숨긴다(코드 뷰어 페인의
  `body.vt-has-viewer-pane` 규칙과 같은 관용구).

- **테스트가 사용자의 실제 `~/.vt/`를 읽고 썼다.** e2e의 격리 환경에
  `VT_STATE_DIR`이 빠져 있어 기기 설정이 진짜 홈에 쓰였고(서버 모듈 20여 개가
  그 값을 읽는다), `test_routes_search`는 영속 로그를 훑느라
  `~/.vt/scrollback`의 **실제 터미널 출력 9.5MB**를 읽고 있었다 — 그래서 그
  파일만 단독으로 돌리면 `truncated: True`가 나와 깨졌고, 전체 스위트에서는
  앞선 테스트가 우연히 tmp로 돌려놔 통과했다(통과 여부가 실행 순서에 달려
  있었다는 뜻이다). 둘 다 tmp로 고정했다.

- **`test_static_cache`의 `dist/` 경로 2건은 CI에서 통과한 적이 없다.**
  `dist/`는 커밋하지 않고 Vite가 만드는데 `server` 잡은 node를 쓰지
  않는다. 산출물의 존재·형태는 `frontend` 잡이 이미 게이트로 잡으므로, 빌드가
  없으면 그 두 파라미터만 건너뛴다.


- **서버가 기동조차 되지 않았다 — 없는 심볼을 import 하고 있었다.**
  `server/main.py`가 `routes.agents`에 존재하지 않는 `close_managed_codex`를
  가져오고 있었다. 관리형 Codex(App Server 직접 제어) 경로는 `API.md`에
  엔드포인트 5개(`/api/codex/managed/*`)가 적혀 있었을 뿐 구현이 없었다 —
  문서·import·레일 표시 경로(관리형 배지, `phase` 문장, `AgentDetail.phase/
  source`)를 전부 걷어냈다. 레일 쪽은 공급하는 쪽이 없어 항상 `null`이었다.

- **dock이 좁아지면 설정·마이크·접기 버튼이 통째로 사라졌다.**
  `.vt-dock-tabs`가 `overflow:hidden`이라, 최소 폭(320px) 근처에서 탭 5개 +
  버튼 3개의 합계가 넘치면 뒤쪽이 잘려 **보이지도 눌리지도** 않았다 — dock을
  좁게 쓰면 접기 버튼 자체를 잃는다. 탭 목록만 자체 스크롤로 감싸고(헤더
  `#vt-wtabs`와 같은 관용구) 액션 버튼은 그 밖에 뒀다. 곁들여: 펼친 dock의
  배지를 점에서 **수치**로 되돌렸고(점으로 내린 이유는 접힘 36px의 폭 초과인데
  펼침엔 해당이 없고, hover가 없는 터치 기기는 점 뒤의 수를 영영 못 봤다),
  줄 높이를 30 → 28px로(DESIGN.md §10의 24/28/36 세 단), 마이크를 설정 앞으로
  (접힘은 이미 그 순서였는데 펼침만 반대였다), 접기 화살표를 손으로 쓴 SVG에서
  `icons.js` 호출로 바꾸고 실제 접히는 방향(오른쪽)을 가리키게 돌렸다.

- **소스컨트롤 dock에서 저장소 이름이 "far…"로 잘렸다.** `.vt-scm-repo`/
  `.vt-scm-branch`에 `min-width`가 없었다 — 부모가 `overflow:hidden`이면
  flex item의 자동 최소폭이 0으로 떨어지므로(스펙), 같은 줄의 `flex:none`
  배지들(브랜치·업스트림·↑↓·±·파일 수)이 폭을 그대로 지키는 동안 이름만
  밀렸다. dock 기본폭 392px에서도 잘렸다. 주석이 "이름이 주인공"이라고 적어둔
  것을 실제로 지키려면 최소폭이 필요하다.

- **음성 모듈을 못 불러와도 화면은 아무 말이 없었다.** capability는 `true`인데
  산출물(`/static/dist/voice.js`)이 없거나 깨진 경우(빌드 누락 — 2026-09-18
  실사고) 콘솔 404만 남고 `.needs-voice` 버튼은 눌리는 채로 방치됐다. 사용자
  눈에는 "눌러도 반응 없음"으로만 보인다. `script.onerror`에서 토스트를 띄우고
  그 버튼들을 비활성으로 돌린다.

- **큐·사용량 dock 패널의 빈 상태가 위에 붙어 아래가 텅 비어 보였다.** 빈 상태
  문장 하나뿐인 `.vt-vw-body`만 `:has()`로 골라 세로 중앙 정렬한다 — 실제 목록이
  있는 body(코드 뷰어·파일 트리)는 이 선택자에 안 걸려 그대로 위에서부터 쌓인다.

- **워크트리 만들기·삭제·열기가 서버 전체를 멈췄다.** 세 라우트
  (`POST /api/worktrees`, `DELETE /api/worktrees/{id}`, `POST
  /api/worktrees/{id}/open`)가 `asyncio.to_thread` 없이 동기 함수를 직접
  불렀다 — `GET /api/worktrees`만 2026-09-16 사고 이후 `to_thread`를 쓰고
  있었고 나머지 셋은 빠져 있었다. `open`/`delete`는 `find_by_id(force=True)`로
  캐시를 무시한 전체 재탐색을 도는데 저장소 자체 실측이 1.0~1.7초라, 세션
  없는 워크트리 행을 한 번 클릭할 때마다 서버 전체(HTTP·WebSocket·모든
  세션의 PTY 출력)가 그만큼 멎었다. `create`는 `git worktree add` +
  (복사 모드면) `shutil.copytree`까지 포함해 수십 초도 가능했다. 회귀 가드
  (`test_no_blocking_in_async.py`)의 `BLOCKING` 목록에 `worktree.
  list_worktrees`만 있고 이 셋이 빠져 있어서 못 잡았다 — 셋 다 추가했고,
  실제로 이벤트 루프가 멎는지 심장박동으로 재는 테스트도 추가해 옛 코드에
  대고 재현·확인했다. 화면 변화 없음. 다음 재설계의 저장소 시트가
  이 세 라우트를 그대로 타므로, 화면을 옮기기 전에 먼저 고쳤다.

- **오늘(이 릴리스) 안에서만 있었던 사고: 레일 교체가 설정 메뉴 넷을 통째로
  도달 불가능하게 만들었다.** `#vt-rail`(48px 아이콘 레일)이 새 Solid 레일
  (`shell/Rail.tsx`)로 대체되며 `display:none !important`이 됐는데, 그 ⚙
  버튼이 열던 legacy 플라이아웃(`#vt-rail-panel`) 안에만 살던 네 가지 —
  기본 스킨 6종 칩, 음성 전용 모드 토글, 웹 푸시 구독 켜기/끄기, "새 세션도
  맥에서 열기" — 가 클릭으로는 닿을 수 없어졌다(새 레일의 ⚙는 다른 패널을
  열었다). 커맨드 팔레트(Mod+K)만 우연히 일부를 계속 우회 서비스했다 —
  `Palette.tsx`가 화면에 없어도 DOM에 남아있던 `.theme-chip`을 직접 스캔하고
  있었기 때문. 정식 Settings 패널(Mod+,)로 전부 이식했다: 스킨 칩·구독
  토글·음성 전용 모드는 각각 「모양」/「음성」 섹션에, "새 세션도 맥에서 열기"는
  기존 스키마 키(`session.openOnMac`)가 있었는데 UI가 없던 걸 「터미널」
  섹션에 새로 노출했다. 자동 복사 체크박스는 이미 「마우스 · 선택」에 정식
  항목이 있던 순수 중복이라 그냥 지웠다. 팔레트의 DOM 스캔도 `theme.js`의
  `vtSkins()`를 직접 읽도록 바꿔, 같은 종류의 사고(화면 요소가 없으면 팔레트도
  같이 죽는 결합)가 재발하지 않게 했다. 다 쓴 legacy 배선(`ui/settings-toggles.js`)은
  지웠다.

- **탭 아이콘이 두 개였고, 그중 하나는 아직 마이크였다.** `icon-192/512.png`가
  voice-terminal 시절 그림 그대로라, JS가 뜬 메인 탭에서만 `ui/favicon.js`의
  보라색 `>_`가 나오고 나머지 전부(`/favicon.ico` → `server/main.py:684` ·
  공유 PIN 페이지 · `/static/static/farshell-*.html` · iOS 홈 화면 · PWA 설치
  아이콘)는 마이크였다. 두 PNG를 같은 마크로 교체하고(`scripts/gen-icons.html`이
  favicon.js와 같은 좌표·같은 색으로 뽑는다 — 두 곳을 다른 코드로 그리면 반드시
  어긋난다), 아이콘 링크가 없던 세 페이지에 `<link rel="icon">`을 넣었다.
  앱 아이콘은 라운드 모서리와 상태 배지를 **일부러 뺀다**: OS가 자기 마스크를
  씌우므로 우리가 깎으면 이중이 되고, 배지는 일시적 상태인데 앱 아이콘은 설치
  시점에 고정된다. 글리프가 maskable 안전구역 안에 들어가므로(중심에서 21.3,
  안전구역 25.6) manifest에 `purpose: any maskable`을 선언했다.
  **그리고 아이콘을 `sw.js`의 network-first 경로로 옮겼다.** 두 PNG와
  `/favicon.ico`는 "vendor immutable" stale-while-revalidate 경로에 있었는데,
  브랜드 마크는 immutable이 아니다 — 바뀐다. SWR은 캐시가 먼저 답하므로 서버가
  새 바이트를 주고 있는데도 이미 방문한 브라우저에는 계속 마이크가 나왔다(실제로
  그렇게 보고됐다). `CACHE` 키를 v9 → v10으로 올리면 그 한 번은 풀리지만 다음
  교체에서 같은 일이 반복되므로 경로로 고쳤다 — 바로 위 `dist/` 주석이 app.js에
  대해 적어둔 것과 같은 종류의 사고다. `sw-push.test.js`가 이 경로를 잠근다.

- **파비콘 상태 배지가 실제 탭 크기에서 브랜드 글리프를 덮었다.** 우하단 점이
  반지름 11(지름 22)로 64 캔버스의 34%였고 중심이 `(48,48)`이라 `_` 커서
  (32~48, y=46) 위에 정확히 얹혔다 — 16px에서 글리프가 사라지고 색 덩어리만
  남았다(사용자 보고: "우측 하단에 점이 먼지를 모르겠네"). 점을 **우상단 모서리를
  접은 삼각형**으로 바꿨다. 16px에서 4px 점은 색으로만 말하는데 그 크기의 색은
  탭바·옆 탭과 섞이고, 모서리를 접으면 실루엣이 바뀌어 색을 구별하지 못해도
  "모양이 다른 아이콘"으로 먼저 읽힌다. 삼각형이 앉는 우상단은 글리프가 비어
  있는 자리라 `>`(x≤28)도 `_`(y=46)도 건드리지 않는다. 16px로 실제 다운스케일해
  픽셀을 찍어보면 코너가 순수 상태색(`#32d74b`/`#ffd60a`/`#0a84ff`)이고 판은
  `#8839ef` 그대로다. 네 안을 실제 탭바에 얹어 비교한 기록:
  `frontend/static/farshell-favicon.html`.

- **대기 중인 터미널까지 fit될 뻔했다**(표면 레이어 제거의 잔가지).
  `term/resize.js`의 "숨김이면 측정하지 않는다" 검사가
  `wrapper.style.visibility === 'hidden'`이었다 — 표면 레이어 시절엔 숨김이
  인라인 스타일이었기 때문인데, 지금은 대기실의 CSS가 숨기므로 그 값이 비어
  있다. 그대로 뒀으면 검사가 영영 통과해 대기 중 세션이 **컨테이너 크기로**
  fit되고 PTY에 엉뚱한 SIGWINCH가 갔을 것이다. 배치가 "부모가 누구인가"로
  표현되므로 검사도 `closest('.vt-pane-body')`로 바꿨다.

- **분할 화면에서 활성 pane 표시가 엉뚱한 칸을 가리켰다.** `layout/store.js`가
  설계 원칙으로 적어둔 "활성 pane은 xterm에 **focus 이벤트가 뜰 때만** 바꾼다
  (그래야 테두리는 A인데 타이핑은 B로 들어가는 상태가 안 생긴다)"는 배선이
  **한 번도 붙은 적이 없었다** — `panes.js`는 `setActivePane`을 import만 하고
  부르지 않았고, 실제 호출부는 pane 선택 시트와 compact 스와이프뿐이었다.
  터미널을 클릭해도 표시가 안 따라왔다. 이제 pane이 `focusin`을 듣는다(xterm의
  숨은 textarea가 받는 포커스가 거기까지 버블링된다). 원문은 이 배선을
  `xterm-setup.js`에 두려 했는데 그쪽은 자기가 어느 pane에 있는지 모른다 —
  터미널이 pane 안으로 들어오면서 비로소 가능해졌다. click이 아니라 focusin인
  이유도 같은 원칙이다: 클릭으로 바꾸면 뷰어 칸을 눌렀을 때 표시만 옮겨가고 키
  입력은 터미널에 남는다.

- **pane·split의 DOM id에 접두사가 두 번 붙어 있었다**(`vt-pane-pane-<uuid>` ·
  `vt-split-split-<uuid>`). `layout/store.js`의 `_genId('pane')`이 이미 종류를
  포함한 id를 만드는데 `panes.js`가 `vt-pane-`을 또 붙였다. 규칙을 아는 곳이
  만드는 쪽과 찾는 쪽(`resize-overlay.js`) 둘이라 한쪽만 고치면 조회가 조용히
  실패하므로, 의존성 없는 잎 모듈 `layout/dom-ids.js`로 규칙을 하나로 모았다
  (`panes.js`가 `resize-overlay.js`를 import하므로 반대 방향 import는 순환이 된다).

- **pane 사이에 설명 안 되는 빈 틈이 있었다.** xterm은 `cols × cellWidth`로만
  그리므로 pane 상자에 늘 잔여가 생기는데(1440px 실측: 본문 574×818 / 화면
  552×810 → 오른쪽 22px·아래 8px), pane에 테두리가 없어서 그 잔여가 "분할선
  앞의 빈 구멍"으로 읽혔다. 잔여 자체는 없앨 수 없다 — pane을 테두리 있는
  상자로 만들어 같은 22px이 그 pane의 안쪽 여백이 되게 했다.

- **dock 탭이 배지 수치에 밀려 잘렸다.** 접힌 dock은 36px 고정인데 탭 내용물이
  아이콘 16 + gap 4 + 배지 `min-width` 18 = 38px이었다. `.vt-dock-tabs`가
  `overflow:hidden`이라 넘친 3px이 그대로 잘려 나갔다(1440px 실브라우저에서
  `clientWidth` 35 / `scrollWidth` 38로 확인). 수치를 6px 액센트 점으로 바꾸고
  `position:absolute`로 흐름 밖에 두어 탭 폭에 0px 기여하게 했다 — 펼친 쪽도
  배지 둘이면 탭 행이 304px을 먹어 `MIN_W` 320px에서 16px밖에 안 남던 것이
  같이 풀렸다. 정확한 개수는 툴팁과 패널이 말한다.

- **붙여넣기가 두 번 들어갔다.** `term/selection.js`가 wrapper의 capture 단계에서
  paste를 가로채 `sendPaste`로 보낸 뒤 `preventDefault`만 했는데, xterm은 paste
  리스너를 textarea와 element에 따로 걸어두고 그 핸들러가 `defaultPrevented`를
  보지 않는다 — 같은 텍스트가 우리 경로로 한 번, xterm의 `onData`로 또 한 번 PTY에
  들어갔다. 이제 capture에서 전파까지 끊는다.
- **비-mac에서 `Ctrl+…` 표기 바인딩이 아예 안 잡혔다.** `comboFromEvent`는 비-mac의
  ctrlKey를 `mod`로 내보내는데 `normalize`가 문자열 `Ctrl`을 `ctrl`로 남겨,
  `Ctrl+Shift+V`(붙여넣기)·`Ctrl+Shift+E`(코드 뷰어)가 Windows/Linux에서 영영
  매칭되지 않았다. 우리가 못 잡으니 크롬의 "서식 없이 붙여넣기"가 그대로 발동해
  위 결함과 겹쳐 두 번 붙여넣기가 됐다.

### Added

- **받아둔 Whisper 모델을 설정에서 지운다.** 설정 → 「음성」에 「다운로드된 모델」
  행이 생겼다. 위의 「Whisper 모델」 행이 메모리 적재/해제(가볍다)라면 이쪽은
  디스크에 받아둔 가중치(수백MB) 자체를 지워 공간을 돌려받는 쪽이다 — 성격이
  달라 별개 행으로 둔다. `GET`/`DELETE /api/voice/stt/model`. 두 가지를 의도적으로
  좁혔다: HF 캐시 **전체**가 아니라 이름에 `whisper`가 든 리포만 대상으로 한다
  (같은 캐시를 사용자가 따로 받은 다른 로컬 모델과 공유할 수 있고, 그걸 지우는 건
  이 기능의 책임 밖이다), 그리고 `DELETE`는 받은 경로를 믿지 않고 직전 `GET`
  목록에 있는 것만 지운다(경로 조작으로 캐시 밖 파일을 지우는 것 차단). 지우기
  전에 먼저 언로드한다.

- **tmux 세션 이름의 "tmux:" 접두사가 실사용 화면에 계속 남아 있던 문제
  (사용자 피드백, 2026-09-19).** 서버(`routes/tmux.py`)의 접두사 생성은
  이미 지웠는데도, **예전에 생성된 세션의 `displayName`에 그 접두사
  문자열이 그대로 저장돼 있어서**(워크스페이스 스냅샷에 박혀 서버를
  고쳐도, 재시작해도 안 지워진다) "tmux:1", "tmux:2" 같은 이름이 계속
  보였다. `core/store.js`의 `sessionDisplayName()`이 이제 `displayName`이
  정확히 `tmux:<그 세션의 tmux 이름>` 꼴이면(사용자가 진짜 지은 이름일
  리 없는 옛 기본값) 무시하고 깨끗한 tmux 이름을 대신 보여준다. 사용자는
  또한 애초에 "이름 앞에 문자열을 붙여 구분하는" 방식 자체를 원치
  않았다("이름에 붙는 게 아니라 다른 방식으로 구분되게") — tmux 세션
  여부를 이제 이름 옆의 작은 아이콘 배지(`RailRow.tsx`, `plug` 아이콘,
  일반 세션엔 아예 안 그린다)로 표시한다.

- **그룹을 화면(pane 트리) 기반으로 재정의 + 세션 이름 변경 복구 + 잔여
  UX 버그 5건(사용자 피드백, 2026-09-18 후속 — 세션 그룹 재설계 이후 가장 큰 변경).**
  사용자가 "구현이 설계와 다르다"며 지적한 근본 문제: 그룹이 태그(`@fsh_grp`,
  레일에서 세션을 세션 위로 드래그)로 정의돼 있어서, 화면에 같이 떠 있지
  않아도 "그룹"으로 표시될 수 있었다. **결정**: 그룹 = 지금 한 탭(화면)의
  pane 트리에 서로 다른 세션이 2개 이상 떠 있는 것. 그 외는 전부 개인.
  - **그룹 생성**: 레일에서 세션을 세션/그룹 헤더에 끄는 옛 방식(태그를
    직접 썼다)을 없앴다. 유일한 방법은 **세션을 터미널 화면에 직접 끌어
    좌우/상하로 놓는 것**(이미 있던 `layout/dnd.js`의 분할 드롭존을 그대로
    쓴다 — 새 UI가 필요 없었다). 레일 행을 그 드롭존의 드래그 소스로 새로
    연결했다(`RailRow.tsx`/`Rail.tsx`, mime은 `layout/dnd.js`의
    `SESSION_MIME`과 같은 문자열 리터럴 — Rail.tsx는 layout 모듈을 정적
    import 못 한다).
  - **그룹 해제**: pane을 닫으면(`layout/panes.js`의 "pane 닫기" 버튼) 그
    세션이 그룹의 일원이었을 때만 재운다(웹 세션을 놓는다, tmux는 계속
    산다) — 남은 세션은 자동으로 개인이 된다(따로 "그룹에서 빼기"를 할
    필요가 없다, 그룹 자체가 계산값이므로). 드래그로 pane을 옮겨 빼면
    (기존 pane-교체 동작) 재우지 않고 둘 다 깨어있는 개인 세션으로 남는다.
  - **표시**: `layout/store.js`에 `tabGroups()`(실시간 그룹 목록)와
    `tabDisplayLabel()`(사용자가 이름을 안 지었으면 구성원 이름으로 계산)을
    새로 추가하고 `window.getTabGroups`로 노출, Rail.tsx가 매 렌더 읽어
    `groupId`(=탭 id)를 계산한다. 탭 헤더의 기본 라벨이었던 의미 없는
    "작업 공간"을 없애고 항상 실제 개인/그룹 이름을 보여준다(옛 스냅샷에
    박혀 있던 "작업 공간" 문자열도 읽을 때 무효화한다 — 그게 사용자가
    지은 이름일 리 없다).
  - **그룹 이름 짓기**: 저장 대상이 `~/.vt/groups.json`(서버 API 왕복)에서
    탭 자체의 `label`(`layout/store.js`의 `setTabLabel`, `window.vtRenameTab`)
    로 바뀌었다 — 워크스페이스 스냅샷을 통해 이미 영속화되므로 별도 API가
    필요 없다.
  - **서버 정리**: `server/group_store.py`·`server/routes/groups.py`
    삭제, `main.py`에서 라우터 등록 제거, `tmux_runner.py`/`routes/tmux.py`
    에서 `@fsh_grp` 읽기/쓰기와 `grp_id` 필드를 없앴다. `API.md`의 "Session
    Groups" 절도 지웠다.
  - **세션 이름 변경 복구**: `layout/tabbar.js`의 주석이 "닫기·이름 변경은
    레일 세션 행으로 옮겼다"고 했지만 실제 레일 컨텍스트 메뉴엔 빠져
    있었다(사용자 지적으로 발견한 회귀) — 그룹 이름과 같은 제자리 편집
    (`window.prompt` 없음)으로 추가했다(`RailRow.tsx`의 `editing` prop,
    `Rail.tsx`의 `startRenameSession`/`commitRenameSession`, 기존
    `renameSession()`을 그대로 부른다).
  - **레일 목록이 계속 흔들리던 문제**: 그룹/미묶음 세션을 `since`(최근
    활동)로 정렬하고 있어서 에이전트 상태가 바뀔 때마다(4~5초 폴링) 순서가
    바뀌어 행이 오르락내리락했다. 이름 가나다순 고정 정렬로 바꿨다(그룹
    순서도 라벨 가나다순으로 고정) — 세션 활동과 무관하게 항상 같은 순서.
  - **"새 세션" 진입점 통일**: 상단 탭 바의 `#add-btn`을 지우고 레일 하단
    "+ 새 세션" 하나로 합쳤다(`index.html`). 좁은 화면/모바일에서 레일이
    접히는 트레이드오프는 의도적으로 감수한다(모바일 레이아웃은 어차피
    다시 만들 예정).
  - **팝업이 엉뚱한 위치에서 열리던 문제**: `showAddMenu()`가 실제로 클릭된
    버튼이 아니라 `document.getElementById('add-btn')`을 하드코딩해서
    위치를 계산했다 — 그 버튼을 지운 뒤로는 폴백 좌표(화면 구석)에 뜨고
    있었다. 위임 클릭이 이미 계산해 넘기는 `el`(`core/dom.js`의
    `initActionDelegation`)을 그대로 써서 실제 눌린 버튼 기준으로 고쳤다.
  - **tmux 표시 강제 제거 + 일반 세션 번호**: `routes/tmux.py`가 tmux
    세션에 웹 세션 이름을 붙일 때 무조건 `tmux:<이름>` 접두사를 박고
    있었다 — 지웠다(이미 저장소/cwd 기반으로 의미 있는 이름이라 접두사가
    군더더기였다). 대신 일반(비-tmux) 세션은 이름이 없으면(`core/
    store.js`의 `sessionDisplayName`) 열린 순서대로 "터미널 1", "터미널
    2"…로 표시한다(옛 폴백은 세션 id를 8자로 잘라 붙인 의미 없는
    문자열이었다).
  - **레거시 `repoId` 미러 제거**: `layout/persist.js`가 워크스페이스
    스냅샷에 `repoId: t.groupId || null`을 v3 롤백 호환용으로 계속
    미러링하고 있었다 — 그 재설계가 이미 완결된 지금 이 값을 계속 쓰는 건
    사용자가 정확히 지적한 "레거시가 아직 이용되고 있다"는 문제였다.
    **쓰기**는 지우고, 옛 v3/v4 스냅샷 **읽기**(값을 그대로 버린다, 더
    이상 뭔가로 승격하지 않는다)만 과도기 코드로 남겼다.
  typecheck·테스트(524개)·프로덕션 빌드 전부 통과.

- **세션 행의 저장소 해시 색점(왼쪽 세로 막대) 제거 + 관련 레거시 일괄
  정리(사용자 피드백).** 저장소가 레일의 주어에서 내려온 뒤에도
  각 세션 행 맨 앞에 저장소 이름/소유자 해시로 색을 매기는 점(`.vt-wgrail-
  hash`, `--color-hash-1..8`)이 남아 있던 걸 사용자가 지적했다 — 상태색
  막대(`.vt-wgrail-bar`, `tone-${status}`)만으로 충분하다(행 자체가 항상
  세션이므로 상태는 항상 의미가 있다). 전체 소비 체인을 추적해 하나도
  안 남기고 지웠다: `rail-data.ts`의 `fnv1a`/`hashRepoColorIndex`/
  `repoColorKey`, `RailRow.tsx`의 `.vt-wgrail-hash` span, `Rail.tsx`의
  `gitRemote` 필드(이 색점 계산 하나만을 위해 `wtInfo`를 거쳐 흘러오고
  있었다), `tokens.css`/`skins.css`(스킨 5개 블록)의 `--color-hash-*` 토큰,
  `theme-import.js`의 동적 생성 루프. 조사 중 `remoteLabel`/`RailRemote`
  (이미 화면 어디서도 안 부르던, B단계 이전부터의 진짜 죽은 코드)와
  `.vt-wgrail-bar.kind-session { background:transparent; }`(RailRow.tsx가
  항상 `tone-${status}`를 그리게 된 뒤로 죽어 있던 규칙)도 같이 찾아
  지웠다 — 지적받은 것만 고치지 않고 같은 조사로 드러난 죽은 코드는
  그대로 제거한다는 원칙. 테스트 6개(색점/해시 관련)와 `--color-hash-*`
  참조를 검증하던 항목도 같이 지웠다(540개로 감소). isolated 서버(
  `VT_STATE_DIR` 포함 격리) + 실브라우저로 확인: 세션 행에 상태색 막대만
  남고 색점이 없는 것, 저장소 관리 시트·그룹 기능은 그대로 동작하는 것,
  콘솔 에러 없음.

- **레일 머리글·바닥의 남은 저장소 흔적 정리(사용자 피드백).** "숨긴
  저장소로 자동 묶기 제거"(바로 아래 항목) 이후에도, 레일 상단
  머리글(`.vt-wgrail-head`)이 여전히 "저장소 15 · 워크트리 1" 같은
  저장소·워크트리 개수를 세고 있었고, 목록 바닥엔 "숨긴 저장소 N개" 링크가
  남아 있었다 — 둘 다 사용자가 다시 지적해서 찾은, 행이 세션으로 바뀐 뒤에도
  안 바뀐 채 남아 있던 진짜 잔재였다(머리글 쪽은 주석 자체가 이미
  자기모순을 인정하고 있었다: "행의 정체는 세션이 됐지만 이 요약 문구가
  세는 대상은 안 바뀌었다"). 머리글은 이제 그냥 "세션"이고(그룹별 개수는
  각 그룹 헤더가 이미 보여준다), 바닥 링크는 지웠다 — 애초에 그 자리에
  둔 이유("그룹이 하나도 없으면 저장소 관리로 갈 방법이 없었다")가 머리글의
  ⚙ 버튼이 항상 떠 있게 되면서 이미 사라져 있었다.

- **그룹 자동 제안 제거 + 세션을 세션에 끌어 새 그룹 만들기 + 제자리 이름
  편집(후속, 사용자 피드백 3건).** 사용자가 세 가지를 지적했다:
  (1) "저장소로 자동 묶기"는 요청한 적 없다 — 제거. (2) 그룹 이름 변경에
  `window.prompt` 같은 "기본 컴포넌트"를 쓰지 말라 — 제자리 편집으로 교체.
  (3) 저장소 관리 시트가 3단(저장소→워크트리→세션)인데 2단(워크트리→세션)과
  뭐가 다르냐 — 평탄화.
  - **자동 제안 제거**: `Rail.tsx`의 `groupId` 계산에서 `info?.repoId` 폴백을
    지웠다 — 이제 `@fsh_grp`가 없으면 무조건 「묶지 않음」이다(`term/
    tab-worktree.js`의 탭 소속 판정도 같이 맞췄고, 이제 안 쓰는
    `repoOwnerMap`은 지웠다). 부작용: 그룹 헤더 자체가 하나도 없는 상태(아직
    아무도 안 묶었을 때)에서는 드래그로 갈 곳이 없어졌다 — **세션 행 자체도
    드롭 타깃으로 만들어** 해결했다. 세션을 세션 위에 놓으면, 대상이 이미
    그룹에 속해 있으면 합류하고, 둘 다 안 묶인 상태였으면 클라이언트가
    12자리 그룹 id를 새로 만들어(`newGroupId()`, 서버에 미리 등록할 필요
    없다 — 그룹의 존재는 세션들의 `@fsh_grp` 값 자체가 정의한다) 둘 다
    거기 넣는다.
  - **제자리 편집**: 그룹 헤더의 연필 버튼이 이제 `window.prompt` 대신 그
    자리에 `<input>`을 띄운다(Enter/블러로 저장, Escape로 취소) — 세션
    이름변경(picker.js)이나 다른 어떤 사이트도 안 쓰는 네이티브 다이얼로그를
    걷어냈다.
  - **저장소 관리 시트 평탄화**: 저장소를 접었다 펴는 계층을 없앴다.
    대부분 저장소는 워크트리가 본체 하나뿐이라 3단과 2단이 실질적으로
    같았다 — 실제로 다른 저장소 계층이 하던 일은 숨기기(저장소 단위)와
    "+ 워크트리" 진입점뿐이었다. 이제 워크트리가 곧 카드고, 본체 워크트리
    카드가 저장소 표시 체크박스와 "+ 워크트리" 버튼을 겸한다. 부가 워크트리
    카드는 체크박스 대신 소속 저장소 이름표만 붙는다.
  - **사고 하나, 즉시 복구**: 실브라우저 검증 중 isolated 서버 격리 명령에
    `VT_STATE_DIR`이 빠져 있던 걸 뒤늦게 발견 — `group_store.py`가 격리
    없이 실제 `~/.vt/groups.json`을 그대로 썼다. 테스트 라벨 2개가 실제
    파일에 남아 있던 걸 발견 즉시 백업 후 빈 상태로 되돌렸다(이 기능
    자체가 오늘 새로 생긴 거라 복구할 원래 값이 없었다 — 빈 상태가 정답).
  isolated 서버(이번엔 `VT_STATE_DIR`도 격리) + 실브라우저로 확인: 자동 묶기
  없이 「묶지 않음」에 남는 것, 세션을 세션에 끌어 새 그룹(임의 id)이
  생기는 것, 연필 버튼이 제자리 입력을 띄우고 Enter로 저장하는 것, 저장소
  관리 시트가 접기 없이 평평한 워크트리 카드 목록으로 뜨는 것(본체는
  체크박스+"+워크트리", 부가는 저장소 이름표+삭제).

- **그룹 이름 짓기 UI(후속).** `PATCH /api/groups/{id}`는 A에서
  만들고 아무 화면도 안 부르던 라우트였다 — 그룹 헤더(저장소 자동 제안이든
  드래그로 만든 다저장소 그룹이든, 「묶지 않음」·「개입 필요」는 제외)에
  연필 아이콘을 달아 처음 연결했다. 클릭하면 `window.prompt`(세션
  이름변경과 같은 관용구)로 이름을 받아 `renameGroup()`(`shell/rail-fetch.ts`)이
  저장하고, 성공하면 `refreshGroups()`로 반영한다. 이름을 지으면
  `groupDisplayLabel()`의 "첫 멤버 저장소 이름" 폴백을 덮어써서, E에서
  기록해 둔 다저장소 그룹 라벨 흠도 실질적으로 없어진다(폴백 로직 자체를
  고친 게 아니라 우회할 방법이 생긴 것 — 이름을 안 지으면 흠은 그대로다).
  isolated 서버 + 실브라우저로 확인: 이름을 지으면 그룹 헤더가 즉시 바뀌고
  `/api/groups`에 저장되며, 취소하면 아무 요청도 안 나간다.

- **드래그로 그룹 재편성 + 옛 팝업 둘 제거(마무리).** 세션
  행을 끌어 그룹 헤더에 놓으면 `POST /api/tmux/{name}/group`(A에서 만들고
  아무도 안 부르던 라우트)을 불러 `@fsh_grp`를 바꾼다 — 「묶지 않음」
  헤더에 놓으면 그룹에서 뺀다. 「개입 필요」·「잠자는 중」은 드롭 타깃이
  아니다(전자는 필터링된 보기일 뿐 실제 그룹이 아니고, 후자는 재편성이
  깨어있을 때만 의미가 있다). isolated 서버로 실제 드래그 이벤트(dragstart→
  dragover→drop)를 흉내 내 확인: 다른 저장소 세션을 끌어다 놓으면
  `grp_id`가 그 그룹의 저장소 id로 바뀌고 레일이 즉시 하나로 묶어 보여준다.
  **알려진 흠**: 이렇게 저장소가 다른 세션들이 한 그룹에 섞이면, 그룹
  이름이 사용자가 직접 안 지었을 때 아무 멤버의 저장소 이름으로나
  떨어질 수 있다(`groupDisplayLabel`이 "첫 번째로 찾은 저장소 이름"을
  쓰기 때문 — 이 폴백은 그룹이 원래 저장소 하나에서만 자동 제안되던 B
  시절에 만들어져 다저장소 그룹을 구분하지 못한다). 이름을 직접 지으면
  (`PATCH /api/groups/{id}`, A에서 이미 있다) 정확해지지만 그걸 하는 UI는
  아직 없다 — 다음에 그룹 이름 짓기 화면을 붙일 때 같이 봐야 한다.

  이 김에 그 재설계가 처음부터 목표로 했던 정리 둘도 끝냈다. **`layout/rail.js`**
  (48px 아이콘 레일 + 사이드 플라이아웃 B/설정 이식으로 이미
  대체돼 있었다) — 등록하는 액션 중 아직 살아 있던 건 `clients.show`
  (HUD "연결된 화면" 칩, 레일 세션 메뉴) 하나뿐이라, 그 하나만
  `layout/connected-screens.js`(새 파일, backdrop+card 모양은 다른 시트와
  같다)로 옮기고 파일 자체와 그 검증 스위트(`rail.test.js`, 13개 — 전부
  삭제된 UI를 보던 것)를 지웠다. **`term/tmux-panel.js`**의 tmux 목록
  팝업(`showTmuxSessions`) — 삭제 전에 확인해 보니 데스크톱이 아니라
  모바일 세션 관리 시트(`picker.js`)와 헤더 chevron(`session.tmux-list`
  액션)이 여전히 쓰고 있었다(사용자 확인 후 모바일도 같이 정리하기로
  결정). `picker.js`의 시트가 그 일(잠든 tmux 세션 보기·깨우기·완전
  종료)을 직접 흡수하도록 넓히고 — 웹 세션이 없는 tmux 세션을
  `/api/tmux/sessions`에서 추가로 받아 흐리게(`.sleeping`) 그리고,
  깨어있는 tmux 행에도 완전 종료 버튼을 새로 달았다(지금까지 모바일에서
  이 동작에 닿는 유일한 길이 이 팝업이었다) — 헤더 chevron은
  `session.manager`(같은 시트)를 열도록 바꿨다. `attachTmux`/
  `createTmuxSession`(팝업 말고 진짜 동작)은 `term/session.js`의
  `createPlainSession` 옆으로 옮겨 tmux-panel.js를 완전히 지웠다(그
  둘의 순환 import 관계도 이걸로 없어졌다). isolated 서버 + 실브라우저로
  「연결된 화면」 다이얼로그와 모바일 시트의 잠든 세션 깨우기·완전 종료를
  확인했다.

- **탭의 정체성이 그룹이 됐고, 닫기가 재우기가 됐다.** B가 레일
  행을 세션으로 되돌리면서 세션을 열 때 탭을 옮기는 동작이 조용히
  빠져 있었다 — `switchTo`/`attachTmux`는 항상 **지금 활성 탭**에 배정하는데
  (`addSession` 마지막 줄), B의 `openRow`는 탭을 바꾸는 호출을 아예 안 했다.
  그래서 다른 저장소의 세션을 열어도 지금 보던 탭 위에 얹혀, 방금 전
  터미널이 사라진 것처럼 보였다(실제로는 살아있고 다른 탭에도 없다 —
  isolated 서버로 재현·확인). 고치는 김에 D4의 저장소 정체성(`repoId`)을
  한 단 더 일반화해 **그룹**(`groupId`)으로 올렸다 — 커스텀 그룹(E, 아직
  미구현)이 생기기 전까진 모든 groupId가 그대로 저장소 id이므로 화면상
  차이는 없다. `layout/store.js`의 탭 레코드·`layout/tabbar.js`의 소속
  판정(`sessionBelongsToTab`)·`layout/persist.js`의 스냅샷이 전부
  `groupId`를 쓰고, 스냅샷은 v4로 올라간다(v3 `repoId`는 롤백용으로 계속
  적고, v3 이하를 읽을 때는 `repoId` 값을 그대로 `groupId`로 승격한다 —
  두 값이 지금은 항상 같아서 손실이 없다). `term/tab-worktree.js`가 먹이는
  소속 지도도 저장소 **경로**가 아니라 저장소 **id**로 바뀌었고
  (`/api/repos` 기반), `@fsh_grp`(`grp_id`)가 있으면 저장소 자동 제안보다
  우선한다 — 레일의 groupId 계산과 항상 같은 답을 내도록.
  레일·저장소 시트가 세션을 열기 전에 `openGroupTab()`(구
  `openWorktreeTab`)을 먼저 불러 탭을 맞춘다(⌘클릭 분할과 묶지 않은
  세션은 예외 — 지금 활성 탭에 그대로 얹힌다, D4 이전과 같은 규칙).
  탭의 ×도 뜻이 바뀌었다: 탭 하나가 이제 세션 하나가 아니라 **그룹**을
  담으므로, 탭을 닫는 것은 자연스럽게 "그 탭에 있던 세션을 전부 놓는다"가
  됐다 — 이게 레일이 이미 쓰는 잠들다/깨우다 어휘와 같은 동작이라
  ×의 라벨과 툴팁을 "재우기"로 바꾸고(`sleepTab`, tmux는 안 죽는다, 레일의
  「잠자는 중」 구역에서 다시 깨울 수 있다), 세션 컨텍스트 메뉴·모바일
  세션 시트의 "세션 놓기"도 같은 낱말로 통일했다(동작은 그대로,
  `detachSession`). isolated 서버 + 실브라우저로 확인: 서로 다른 저장소의
  두 세션을 열면 탭이 갈라지고, 탭의 재우기를 누르면 tmux는 살아있는 채로
  레일의 「잠자는 중」에 다시 나타나며, 거기서 클릭하면 자기 탭으로 다시
  깨어난다.

- **저장소→워크트리→세션 3단 관리 시트.** B가 레일 행을 세션으로
  되돌리면서 워크트리 만들기·삭제·열기가 레일에서 설 자리를 잃었다 — 이
  셋을 「저장소 표시」였던 시트(`RepoVisibility.tsx`)로 옮기고 이름도
  「저장소 관리」로 바꿨다. 데이터 출처가 `/api/worktrees`(평면)에서
  `/api/repos`(A에서 만들고 아무도 안 부르던 라우트, 저장소별로 이미
  묶여 있다)로 바뀌었다. 화면은 저장소 목록(펼치기 화살표 + 표시 체크박스,
  기존 그대로) → 펼치면 그 저장소의 워크트리 카드들(브랜치, "+ 새 세션",
  메인이 아니면 "삭제") → 각 카드 안에 그 워크트리의 tmux 세션 칩(클릭하면
  열거나 깨운다, 레일의 openRow와 같은 두 갈래). 레일 footer의 "+ 워크트리
  만들기"는 "+ 새 세션"으로 바뀌어 기존 전역 새 세션 메뉴(`session.add-menu`,
  `#add-btn`과 같은 액션)를 그대로 부른다 — 워크트리를 만드는 것과 세션을
  여는 것이 레일 안에서 하나의 버튼으로 뭉뚱그려져 있던 것을 갈랐다. 키맵
  `worktreeNew`(Alt+Shift+N)는 이제 이 시트를 연다(예전엔 다이얼로그를
  바로 열었다 — 다이얼로그가 저장소를 고르고 나서야 뜨는 지금 흐름에서는
  시트를 여는 것이 그 자리를 잇는다). isolated 서버 + 실브라우저로 저장소
  펼치기·워크트리 안 세션 열기(신규 tmux 생성 확인)·워크트리 만들기 다이얼로그
  (저장소 사전 채움) 흐름을 확인했다.

- **레일의 행이 다시 세션이 됐다.** 2.1.1부터
  행은 워크트리였다 — 한 워크트리에 세션이 여러 개면 그중 하나만 열 수
  있는 게 그 모델의 근본 결함이었다(같은 저장소에서 세션 2개 이상 여는
  일이 흔한데도). D2가 이미 각 세션에 `@fsh_wt`를 심어 두고 있었으므로
  (`cd`해도 행이 안 흔들린다는 원래 반대 이유가 이미 해소돼
  있었다), 행을 세션으로 되돌리는 데 새 인프라가 필요 없었다. 로컬
  호스트는 이제 **깨어있음/잠듦**을 1축으로 쓴다 — 이 브라우저 탭에 열려
  있으면 깨어있음, tmux는 살아 있는데 이 탭에 없으면 잠듦(완전 종료와는
  다르다, 그건 계속 별도 동작). 그룹은 깨어있는 세션에만 걸리는 2축이다 —
  `@fsh_grp`가 있으면 그 이름, 없으면 세션의 저장소를 자동 제안, 둘 다
  없으면 "묶지 않음". 잠자는 세션은 그룹 안에 끼어들지 않는다 — 그룹째
  잠들면 레일 아래 "잠자는 중" 구역에 덩어리 하나로(클릭 한 번에 멤버
  전원 깨움), 낱개로 잠들면 그 구역의 솔로 행으로(클릭하면 그 하나만
  깨움). `GET /api/repos`(A에서 미사용이던 라우트)가 새 데이터 출처가 돼
  워크트리→저장소 매핑을 준다. 세션 컨텍스트 메뉴에 "완전 종료"를
  처음으로 연결했다(지금까지 `tmux-panel.js` 팝업에만 있었다). 원격
  호스트는 그대로(2.2 범위 — 개입 필요/작업 중/열려 있지 않음 3버킷).
  isolated 서버 + 실브라우저로 확인: 저장소 소속 세션은 그 저장소 이름으로
  자동 묶이고, 소속 없는 세션은 "묶지 않음"에, 새로 만든 tmux 세션(이
  브라우저에 아직 안 연 것)은 "잠자는 중"에 낱개로 뜨고 클릭하면 정상
  attach된다.

- **세션 그룹 저장 뼈대 — 화면 변화 없음.** 세션 소속을 `@fsh_wt`로
  tmux에 적었던 D2와 같은 방식으로, 세션이 어느 **그룹**에 속하는지도
  `@fsh_grp` 커스텀 옵션에 적는다. 읽기는 이미 배치 호출인 `list-panes -a`·
  `list-sessions`에 필드 하나씩 추가하는 것뿐이라 subprocess 증가는 0회다.
  그룹의 이름·순서(사용자가 지은 것만)는 `server/group_store.py` →
  `~/.vt/repos.json`과 같은 규칙의 `~/.vt/groups.json`에 저장한다 — 소속
  자체는 저장하지 않는다, 그건 tmux 세션 자신이 들고 있어서 세션이 죽으면
  같이 사라지고 정리할 게 없다. 새 라우트 셋: `GET /api/groups`,
  `PATCH /api/groups/{id}`(이름 짓기/바꾸기, 처음 만지는 그룹이면 그때
  레코드가 생긴다), `POST /api/groups/reorder`, `POST /api/tmux/{name}/group`
  (세션 하나를 그룹에 넣거나 `groupId: null`로 뺀다). **지금은 어느 화면도
  이 라우트를 안 부른다** — B/C/D단계가 레일 행·탭·드래그를 세션 단위로
  바꿀 때 이 위에 얹인다. `@fsh_grp`가 없는 세션은 아직 아무 의미가 없고,
  B단계부터 "이 세션의 `@fsh_wt`(저장소)를 그룹으로 자동 제안"하는 폴백이
  붙는다 — 그래야 한 번도 안 만진 화면이 지금과 같은(저장소별로 묶인)
  모습으로 보인다.

### Changed

- **포트 행의 「외부」 태그를 없앴다.** 모든 인터페이스에 열린 포트(`*`)에 경고색
  pill을 붙이고 있었는데, 개발 중 서버는 대부분 그 상태라 거의 모든 행이 상시
  경고처럼 보였다 — 경고가 기본값이면 경고가 아니다. 같은 정보는 행의 부제가
  이미 말한다.

- **파일 행의 삭제 아이콘을 hover 전까지 숨긴다.** 행마다 아이콘 5개(다운로드·
  경로 복사·삽입·링크·삭제)가 같은 무게로 늘어서 있어 파괴적 동작이 구분되지
  않았다. 포트 패널의 종료 버튼과 같은 관용구다 — hover가 없는 터치 기기는
  영영 못 찾으므로 그대로 상시 노출한다.

- **세션이 어느 워크트리 소속인지, 이제 tmux 자신에게 물어본다("저장소 1급화" 1단계).**
  지금까지는 매 조회마다 모든 pane의 cwd를 워크트리 경로와 비교해서 추론했다
  (`worktree._sessions_for_path`) — 서버를 재시작해도 이 값을 어디 저장해 둘
  수 없었던 이유는 `session_store.py`가 메모리 전용이라 PTY와 함께 죽기
  때문이다. 이제 `_open_agent`/`open_worktree`가 새 세션에
  `tmux set-option -t <sess> @fsh_wt <워크트리id>`로 소속을 심어 두고, 조회는
  그 태그를 1차로 읽는다(기존 `list-panes -a` 호출에 필드 하나 추가 —
  subprocess 호출 수는 그대로). 태그가 없는 옛 세션은 여전히 cwd로 찾아내고,
  찾아낸 자리에서 태그를 심어 다음 조회부터는 태그만으로 끝난다(self-healing).
  화면상 변화는 없다 — 2.2에서 저장소를 1급 개체로 올릴 때 필요한 기반 작업.

- **저장소가 1급 개체가 되는 2단계 — `repo_store.py` + `GET /api/repos`.**
  `rail_repos_store.py`(`~/.vt/rail-repos.json`, 숨김 목록 하나만 들던 파일)를
  `repo_store.py`(`~/.vt/repos.json`)로 흡수했다. 옛 파일이 있고 새 파일이
  없으면 첫 읽기에서 1회 이관하고 원본은 `.bak`으로 남긴다. 레코드 키가
  `sha1(host+path)`로 바뀌어 `host`가 이제 id의 일부다(지금은 항상
  `"local"`이지만 2.2 원격 저장소가 같은 경로를 가져도 안 부딪히게 하는
  선점). `GET /api/repos`는 `/api/worktrees`가 내놓는 평평한 목록을 저장소
  단위로 묶어 `{id, host, path, name, remote, hidden, worktrees}` 모양으로
  돌려준다 — 아직 어느 화면도 이 라우트를 쓰지 않는다("저장소 표시" 시트와
  레일은 그대로 `/api/worktrees`를 본다). 개발 중 `set_hidden`의 멱등
  분기가 이미 쥔 락을 `list_hidden()`으로 다시 잠그려다 자기 자신을 기다리는
  결함을 발견해 고쳤다(flock은 프로세스가 아니라 open file description
  단위라 같은 프로세스라도 재진입이 안 된다).

- **"닫기"가 화면마다 다른 뜻이던 것을 이름 셋으로 갈랐다(3단계).** 워크트리
  탭의 ×, 레일 컨텍스트 메뉴의 "닫기", 모바일 세션 시트의 "닫기", tmux
  패널의 "완전 종료"가 각자 자기 구현을 갖고 있었다. 이제 `frontend/js/term/
  session-actions.js` 하나가 **배치에서 빼기**(탭만 치움, tmux·웹 세션 다
  안 건드림) · **세션 놓기**(웹 세션만 놓음, tmux는 계속 삶) · **완전
  종료**(tmux kill, 되돌릴 수 없음)를 구현하고, 네 화면 전부 이걸 부른다.
  레일의 "닫기"는 실제로 세션 놓기였으므로 이름을 "세션 놓기"로 고쳤다(동작은
  그대로). tmux 패널의 2단계 인라인 확인 UI는 유지하되, 무는 순간의 툴팁에
  대상이 `waiting`/`working`이면 그 사실을 적는다 — 개입을 기다리는 세션을
  실수로 완전 종료하는 사고를 막기 위해서다. 데이터 모델은 안 건드렸다(웹
  세션과 tmux 세션은 여전히 별개다) — 합친 건 어휘와 구현이지 그 둘이 아니다.

- **탭의 정체성이 워크트리에서 저장소로 바뀌었다(4단계, 스냅샷 v3).**
  2.1.6까지는 저장소 하나에 워크트리가 둘이면 탭도 둘이었다(`repo`+`branch`
  단위로 탭을 열었다). 이제 탭은 **저장소 단위**다 — `layout/store.js`의
  `findTabByWorktree`가 `findTabByRepo`로 바뀌었고, 같은 저장소의 다른
  워크트리를 레일에서 열면 새 탭이 아니라 **그 탭이 지금 보는 워크트리만
  갱신**된다(`setTabWorktree`). 대신 pane 헤더 옆에 작은 **브랜치 칩**이
  생겼다(`layout/panes.js` + `term/tab-worktree.js`의 `branchChipMap`) —
  단, 그 저장소에 워크트리가 **둘 이상일 때만** 보인다(하나뿐이면 구분할 게
  없다). 받아들인 대가: 같은 저장소의 두 워크트리를 탭 두 개로 나란히 열
  수는 없다 — 분할 pane을 쓴다. 영속화는 `v3`(`{id,repoId,worktreeId,
  hostId,label,tree}`)로 올랐고, `v1`/`v2` 스냅샷도 계속 읽는다(`v2` 탭은
  `repoId`가 없어 `null`로 시작하고, 레일에서 한 번 다시 열면 채워진다).
  겸사겸사 찾은 결함 하나도 고쳤다: 원격(`/api/workspace`) 복원 분기가
  `remote.v === 1`만 봤는데 저장은 2.1.2부터 이미 v2 이상으로만 나가서,
  기기를 바꿔도 서버 정본이 사실상 한 번도 안 먹혔다.
  **⚙(저장소 표시 설정) 버튼 실종 버그도 같이 고쳤다** — 그 버튼이 「열려
  있지 않음」 그룹 머리 안에만 있었는데, 그 그룹은 세션 없는 저장소가 하나도
  없으면 통째로 사라지는 그룹이었다. 그러면 숨긴 저장소도 0개라 밑단의
  "숨긴 저장소 N개" 링크도 안 뜨고, 설정에 닿을 방법이 아예 없었다. 레일
  헤더줄(섹션 유무와 무관하게 항상 그려짐)로 옮겼다.

- **세션 카드 라이브 미리보기 제거 + 워크트리 삭제 UI 연결(5단계).**
  pane-picker 시트와 팔레트의 세션 카드는 각각 `/ws-preview` 소켓을 열어
  ANSI 터미널 화면을 실시간으로 그렸다 — 두 화면이 동시에 떠 있으면 세션
  하나에 소켓이 여러 개 붙었다. 이제 그 자리엔 `/api/tmux/sessions` 응답에
  이미 있는 cwd 한 줄만 정적으로 채운다(소켓 0개). `/ws-preview` **서버
  엔드포인트는 그대로 둔다**. 완전히 죽어 있던 `refreshGrid()`(컨테이너
  `#grid-cards`가 이미 사라진 지 오래)와 그 전용 테스트 파일도 같이 지웠다.
  서버에 있었지만 어느 화면도 안 부르던 `DELETE /api/worktrees/{id}`를 레일
  컨텍스트 메뉴("워크트리 삭제", 메인 워크트리는 제외)에 처음 연결했다 —
  확인 없이는 안 지우고, 서버가 409(변경사항 있음)로 거절하면 한 번 더
  물어본 뒤 `force`로 재시도한다.
  **계획과 달라진 점:** 원래 이 단계는 "죽은 `layout/rail.js` 삭제"였다.
  조사해보니 그 파일 전체가 죽은 게 아니었다 — 화면(`#vt-rail`)은
  `display:none!important`로 숨어 있지만, 같은 파일이 "연결된 화면"(HUD
  칩·레일 컨텍스트 메뉴의 "연결된 화면"이 부르는 `clients.show` 액션의
  **유일한 구현**)과 데스크톱 마이크 버튼의 부팅 중 임시 자리
  (`#vt-rail-mic-slot`, Rail.tsx가 마운트되기 전 한 순간)까지 같이 들고
  있었다 — 파일째 지우면 그 둘이 깨진다. 그래서 파일은 그대로 두고, 그
  파일이 쓰던 `buildSessionCard`/`updateSessionCard`(→위의 정적 텍스트
  카드)만 같이 바뀌는 선에서 멈췄다. 세션 목록·카드 렌더링 자체(진짜
  화면 어디서도 안 보이는 부분)를 걷어내는 건 이번 라운드에서 안 했다 —
  "연결된 화면"과 얽힌 부분을 안전하게 가르는 데 이 세션에서 확보한
  것보다 더 깊은 조사가 필요해 보류했다.

- **터미널이 자기 pane 안으로 돌아왔다 — 표면 레이어(N16)를 걷어냈다.** 2.1.0
  이후 xterm wrapper는 전부 `#vt-surface`라는 별도 절대좌표 레이어에 살면서,
  pane은 빈 상자만 그리고 둘을 `transform`으로만 이어 붙였다. 그 구조를 정당화하던
  실측 근거 4건 중 셋(크롬 DOM 전체 교체·보이는 전 세션 fit·활성 전환 재fit)은
  이미 다른 방식으로 해결돼 있었고(panes.js의 id 재사용 + refit 게이트, 둘 다
  유지), 남은 하나인 "DOM 이동은 WebGL 컨텍스트를 잃는다"는 실측으로 반증됐다:
  WebGL2 렌더러가 붙은 wrapper를 `.vt-pane-body`로 옮겨도 `isContextLost()`는
  false, `webglcontextlost`는 0건, 캔버스 버퍼(1128×828)도 그대로였고 이동 뒤
  강제한 GL 드로우도 정상이었다. 분리를 유지하는 대가가 더 컸다 — 터미널이
  pane의 후손이 아니라서 pane의 `overflow:hidden`·`border-radius`가 안 먹었고,
  활성 표시를 1px outline 말고는 쓸 수 없었으며(면을 깔면 터미널이 덮는다),
  좌표계 둘을 ResizeObserver로 영원히 동기화해야 했다. 지금 구조는
  `.vt-pane > .vt-pane-body > .vt-term-wrap`이고, `#vt-term-stage`는 **아직
  어느 pane에도 안 올라간 세션**의 대기실로만 남는다. `layout/surface.js`에
  남은 로직은 refit 게이트 하나다.

- **pane 사이의 빈 띠를 실제로 없앴다 — 원인이 둘이었다.**
  1. **유령 스크롤바 15px.** FitAddon은 `부모폭 − padding − viewport.scrollBarWidth`로
     칸 수를 세는데, xterm의 Viewport 생성자가 그 값을
     `viewportEl.offsetWidth − scrollAreaEl.offsetWidth || 15`로 잡는다. 우리는
     스크롤바를 CSS로 숨기므로 저 뺄셈이 **정확히 0**이 되고, 자바스크립트의
     `0 || 15`는 15다 — 숨겼기 **때문에** 15px짜리 유령이 생겼다. 실측(1440×900,
     2분할)에서 보이던 잔여 16px 중 15px이 이것이었다. `term.open()` 직후
     `scrollBarWidth`를 0으로 되돌린다(생성자에서 한 번만 계산되는 값이라 유지된다).
  2. **셀 배수가 아닌 pane 폭.** 분할선이 1px을 먹어 반반이 575.5px 같은 소수가
     되고, 그건 거의 항상 셀(8px) 배수가 아니다. `layout/snap.js`를 추가해
     **분할의 첫째 칸을 셀 배수로 못박고 둘째 칸이 나머지를 먹게** 했다
     (`flex: 0 0 568px` / `flex: 1 1 0`). 둘을 동시에 배수로 만들 수는 없다 —
     `배수 + 1 + 배수`는 배수가 아니다. 대신 남는 px이 경계마다 생기던 것이
     트리 전체에서 **바깥 가장자리 한 군데**로 밀려난다. 세로는 pane 헤더를 빼고
     재서 `헤더 + k × cellHeight`로 떨어뜨린다.

  실측 결과: 가로 잔여 16px → **0px**(분할선이 마지막 글자 칸에 붙는다), 세로
  분할도 `24 + 22×18 = 420`으로 정확히 떨어진다. 남는 건 창 오른쪽 7px·아래
  10px뿐이고 pane 사이에는 없다. 분할선 드래그도 셀 단위로 물린다(3px씩 끌어도
  576 → 584 → 592로 8의 배수만 지난다 — iTerm2와 같은 감각).

- **pane을 iTerm2처럼 딱 붙였다.** 여백이 없다 — pane 사이 `gap` 0,
  테두리·라운드 없음, `#terminal-container`의 padding도 0. 경계는 1px
  `--color-line` 분할선 하나뿐이다.
  같은 날 그 반대(테두리 상자 + 2px 고랑)를 먼저 해봤다. xterm의 셀 양자화
  잔여를 "pane의 안쪽 여백"으로 읽히게 하려는 의도였는데, 결과는 설명하려던
  빈 틈에 고랑 5px을 **더한** 것이었다. 잔여는 여백을 붙여서 해결되는 종류가
  아니다.
  **활성 pane은 헤더가 말한다**: 10% 액센트 면 + 2px 액센트 밑줄 + `--color-txt`
  이름(비활성 `--color-sub`). pane 자체에는 못 건다 — 고랑이 없어서 양옆이 각자
  테두리를 그리면 분할선 자리에 선이 셋 겹친다. 밑줄을 `border-bottom`이 아니라
  inset `box-shadow`로 넣는 이유는 그만큼 터미널 높이가 줄면 활성 전환마다 fit이
  돌고 PTY에 SIGWINCH가 가기 때문이다.
  헤더 높이는 22 → 24px(디자인 시스템의 행 높이 24/28/36 중 어디에도 없던
  값이었다)이고, 분할·닫기 버튼은 호버·활성·키보드 포커스에서만 올라온다
  (거친 포인터에서는 상시 노출).

- **분할 비율을 되돌릴 수 있다.** 지금까지 비율은 드래그로만 바뀌고 되돌릴
  경로가 없었다. 분할선을 **더블클릭**하면 그 분할만 반반으로, 「분할 균등
  정렬」 액션(`paneEven`, 기본 `Mod+Alt+D` · 비-mac `Ctrl+Alt+D`, 팔레트 `:`
  모드)은 트리 전체를 반반으로 돌린다. 분할선을 끄는 동안 리사이즈 오버레이가
  "분할선 두 번 누르면 반반" 한 줄을 띄운다.


- **호버 툴팁을 네이티브 `title`에서 공용 툴팁 레이어로 바꿨다**
  (`frontend/js/ui/tooltip.js`, `.vt-tip`). `title`은 지연이 브라우저 고정값(약
  1초)이라 아이콘만 있는 접힌 dock·레일에서 제때 답을 못 했고, 6스킨을 만들어
  놓고도 툴팁만 OS 기본 상자였으며, 터치에서는 아무 일도 안 했다. 이제
  `data-tip`(이름) + `data-tip-sub`(수치·단축키·사유, mono/tabular-nums) 두 단으로
  그리고, `data-tip-side`가 안 들어가면 반대편으로 뒤집는다. 400ms 뒤 열리고,
  직전 툴팁이 닫힌 지 300ms 안이면 지연 없이 바로 뜬다.
  dock·워크트리 레일·헤더·키바·pane 헤더·상태 dot·에이전트 마크 등 상시 표면
  38곳을 옮겼다(패널 내부는 다음 차례). CSS `::after` 툴팁을 안 쓴 이유는
  `.vt-dock-tabs` 같은 `overflow:hidden` 컨테이너가 그대로 잘라내기 때문이다.
  아이콘 전용 버튼의 이름은 계속 `aria-label`이 맡는다 — 툴팁은 설명이지
  이름이 아니고, 터치 기기가 받는 유일한 라벨이 그쪽이다.

- **음성 데몬 전역 핫키 기본값이 `ctrl+shift+m`이다**(이전 `ctrl+shift+v`). 웹 UI의
  붙여넣기 단축키와 같은 조합이라, 데몬을 켜면 한 번 누를 때 붙여넣기와 녹음 토글이
  동시에 일어났다. OS 전역인 쪽을 옮긴다 — `VT_HOTKEY_VOICE`로 바꿔 둔 값은 그대로다.
- **키맵 기본값을 플랫폼별로 나눴다**(`defNonMac`). 비-mac의 `Mod`는 Ctrl이라
  `Mod+F`·`Mod+K`·`Mod+D`·`Mod+B`가 각각 셸의 forward-char·kill-line·EOF와 tmux
  prefix를 뺏고 있었다. 비-mac은 `Ctrl+Shift+…`를 1순위로, 그 자리가 찼거나 브라우저
  예약(창 닫기·시크릿 창·북마크바)이면 `Alt+Shift+…`로 간다. 사용자가 바꾼 값은
  플랫폼과 무관하게 이긴다.
- **`pane 닫기`·`워크트리 만들기`는 mac에서도 옮겼다**(`Ctrl+Shift+W`/`Ctrl+Shift+N`).
  각각 `Cmd+Shift+W`(창 닫기)·`Cmd+Shift+N`(시크릿 창)이라 일반 탭에서는 브라우저가
  먼저 먹어 우리에게 오지 않았다 — 기존 `Mod+W` 회피가 한 칸 모자랐던 셈이다.
  예약 목록에 Shift 변형을 넣고, 비교를 **정규형**으로 바꿨다: 설정 화면의 재바인딩은
  'mod+shift+w' 같은 표기를 저장하는데 원문 비교라 그것만 검사를 빠져나갔다.

## [2.1.6] — 2026-09-18

> 2.1.5 이후 커밋 37개. 성격이 셋으로 갈린다 — **보안·경계값 정리**(홈 전체가
> 읽히던 것, 토큰이 비밀번호 노릇을 하던 것, 낡은 export가 설정 파일을 이기던 것),
> **화면 다시 깔기**(글꼴·토큰·컴포넌트 레이어 → 화면), 그리고 **레일이 사실을
> 말하게 만들기**(저장소 절반 누락·그룹 이름·소유자 표시).

### Security

- **코드 뷰어가 홈 전체를 공개 터널로 내보내고 있었다.** `VT_BROWSE_ROOTS`를 홈으로
  넓혀 둔 설정에서 `GET /api/fs/file`이 `~/.config/gh/hosts.yml`(GitHub PAT)·
  `~/.codex/auth.json`·`~/.claude.json`·셸 히스토리·`~/.vt/hosts.json`(피어 시크릿)을
  전부 200으로 내줬다(실측). 경계를 좁히는 건 설정의 몫이지만, 거부 목록이 그 이름들을
  몰랐던 것은 결함이다 — `fsguard`의 `DENY_*`에 에이전트 CLI 자격증명·셸 히스토리·
  `~/.vt`·`~/.claude`·`~/.codex` 등을 추가했다.
- **기계 토큰이 둘째 비밀번호였다.** `credential_kind()`가 비밀번호 검증 실패 시
  `VT_AUTH_TOKEN`과 한 번 더 비교해서, 그 값을 비밀번호 칸에 쳐도 로그인이 됐다.
  `fsh password`로 바뀌지도 만료되지도 않는 사람용 자격증명이 하나 더 있던 셈이다.
  이제 로그인 폼은 비밀번호만 받는다(데몬·훅의 Bearer/`?token=` 경로는 그대로).
- **보안 경계값은 낡은 환경변수가 아니라 설정 파일을 믿는다.** 경계를 좁히고 서버를
  재시작해도, `fsh`를 실행한 셸이 옛 값을 export하고 있으면 그게 이겼다. `BOUNDARY_KEYS`는
  부팅 때 파일 값으로 정규화하고(`import auth`보다 **먼저**), 설정에서 지운 키
  (`FILE_CLEARED_KEYS`, 현재 `VT_TUNNEL_HOOK`)는 꺼진 것으로 본다. 자격증명은 그
  "지우기"에서 의도적으로 제외했다 — 방향이 "인증 없이 열림"이라 위험하다.
- **포트 대시보드에서 ngrok을 죽일 수 있었다.** cloudflared·tailscaled·sshd는 막혀
  있었는데 ngrok만 뚫려 있어서, 폰에서 누르면 그 명령을 내리는 화면 자체가 끊겼다.
- 로그인 화면이 **잠금(429)을 "비밀번호가 올바르지 않습니다"로** 표시하고 있었다.
  잠긴 10분 동안 정답을 쳐도 틀렸다고 나와서, 맞는 비밀번호를 두고 새로 바꾸게 만들었다.
- `fsh password`가 비ASCII를 거부한다. 웹 로그인 폼만 한글 IME를 영문으로 되돌리므로,
  한/영이 켜진 채 설정하면 **웹에서는 영원히 로그인할 수 없는** 비밀번호가 조용히 저장됐다.
- 훅이 토큰을 **설정 파일 우선**으로 읽는다. 토큰을 재발급하자 옛 값을 환경에 들고
  기동해 있던 에이전트 세션들의 훅이 전부 401이 됐다(490건, 아무 표시 없이).

### Added

- **터널 제공자 전환** — `VT_TUNNEL_PROVIDER=cloudflare|ngrok|none`. `start`·`stop`·
  `status`·`mobile`·`handoff`·`tunnel expose`가 전부 이 값을 따른다. 미설정이면
  기존과 완전히 같다. ngrok은 `VT_NGROK_DOMAIN`으로 주소가 고정된다. 워치독은
  cloudflare 전용으로 남기고(좀비 재연결은 그쪽 특유의 증상이다), URL 변경 훅은
  ngrok에서 주소가 실제로 바뀔 때만 발사한다.
- `fsh status`·`fsh doctor`가 낡은 환경변수를 바로잡았을 때 그 사실을 보고하고,
  `doctor`는 **돌고 있는 서버**의 경계값도 설정 파일과 대조한다(N28은 옛 *코드*만 봤다).
- **레일 그룹을 접을 수 있다.** 그룹 헤더가 「캐럿 + 이름 + 개수」 버튼이 됐고,
  접힘은 기기별로 기억한다(폰에서 접은 것이 맥까지 접히지 않는다). 「열려 있지 않음」만
  기본 접힘이고 「개입 필요」는 접기 버튼이 없다 — 승인 대기가 접힌 채 숨으면 그 그룹이
  존재할 이유가 사라진다.
- **레일에서 저장소를 숨길 수 있다.** 그룹 헤더의 ⚙ → 「저장소 표시」 시트. 지금까지는
  `VT_BROWSE_ROOTS`로 탐색 경계를 통째로 좁히는 것 말고 방법이 없어서, zsh 테마 저장소
  하나를 빼려다 진짜 프로젝트까지 같이 잃었다. 설정은 서버(`~/.vt/rail-repos.json`)에
  두므로 폰에서 숨긴 것이 맥에서도 숨는다. 시트 바닥에 현재 탐색 경계를 읽기 전용으로
  보여준다 — "왜 이것들이 목록에 있나"의 답이 화면 어디에도 없었다.
- **레일 행이 저장소의 git 소유자를 말한다.** 둘째 줄에 `github/acme`. `.git/config`를
  직접 읽으므로 저장소마다 git 서브프로세스가 늘지 않는다(URL에 박힌 자격증명은 제거).
- **MCP 관리 2~4단계(97번 설계)** — 그룹 태그(「앱개발용」·「검증용」을 한 번에 켜고
  끈다. 태그는 **각 CLI 설정 파일에 기록하지 않는다** — 도구가 설정을 다시 써도
  사라지지 않고, 도구가 모르는 키를 남기지도 않는다), 자격증명 분리, 설정 가져오기,
  opencode 어댑터, 플러그인 관리. 그룹 버튼은 뒤집기가 아니라 **목표 상태 지정**이라
  이미 맞은 항목은 남의 설정 파일을 아예 열지 않는다.
- **웹에서 로그아웃할 수 있다.** `POST /api/auth/logout`은 서버에 있었는데 화면에서
  아무도 부르지 않았다 — 공용 맥에서 한 번 열면 쿠키 24시간을 끊을 방법이 터미널의
  `fsh device revoke`(내 폰까지 OTP를 다시 치게 된다)뿐이었다. 설정 「보안」이
  읽기 전용인 규칙의 근거는 "그 인증으로 들어온 사람이 그 인증을 풀 수 있으면 안
  된다"인데, 로그아웃은 방향이 반대라(권한을 늘리지 않고 자기 세션만 끊는다)
  이 하나만 쓰기 조작으로 둔다. 기기 등록은 유지한다.

### Changed

- **`CLAUDE.md`를 색인으로 줄였다** — 496줄 56.0k자 → 98줄 4.9k자(≈18.6k → ≈1.6k 토큰).
  그 파일은 세션마다 자동 로드되므로, 만지지도 않는 영역의 설명을 매번 지불하고 있었다.
  상세는 `docs/ref/{auth,terminal,agents,files,tunnel,worktree,multihost,voice,dev}.md`로
  한 글자도 버리지 않고 옮겼다.
- **한국어본 정리** — 사람이 읽는 문서(`README`·`CLI`)만 한국어본을 둔다.
  `CLAUDE.ko.md`·`DESIGN.ko.md`·`API.ko.md`·`ARCHITECTURE.ko.md` 삭제(1,746줄).
  이미 어긋나 있었다 — 지운 `CLAUDE.ko.md`에는 `fsh host` 명령이 아예 없었다.
- **레일 색 막대가 소유자를 뜻한다.** 저장소 **이름** 해시로 8색을 뿌리던 자리를
  **소유자** 해시로 바꿨다 — 같은 조직의 저장소가 같은 색이 되어 그 막대가 처음으로
  정보를 갖는다(이름 해시는 상태도 조직도 아닌 글자에서 나온 장식이었다). 원격이 없는
  저장소는 예전처럼 이름 해시로 떨어진다.
- **「유휴」 그룹의 이름이 「열려 있지 않음」이 됐고, 「완료」는 「작업 중」으로 옮겼다.**
  그 그룹의 행들은 "세션은 있는데 노는 중"이 아니라 **세션이 아예 없는 것**이었다 —
  라벨이 사실과 달라서 "유휴가 뭐냐"는 질문이 반복됐다.
- **글꼴·토큰·컴포넌트 레이어를 다시 깔고 화면을 그 위에 얹었다.** "docs의 디자인보다
  허접하다"는 지적에서 출발해 실브라우저(1600/1024/390)에서 DOM으로 실측했더니 원인이
  취향이 아니라 구조였다: 번들된 IBM Plex Sans는 라틴 서브셋이라 **한글 글리프가
  0개**였고(화면 글자의 대부분이 OS 기본 글꼴로 떨어지고 있었다), `--font-mono`
  1순위 JetBrains Mono는 번들도 `@font-face`도 없어 한 번도 쓰인 적이 없었다.
  Wanted Sans Variable(OFL)을 번들하고 토큰·컴포넌트 레이어를 세운 뒤, 버튼 69벌 →
  20, 입력 6벌·태그 7벌, 아이콘 버튼·메뉴 행·패널 컨트롤·세션 행·사이드 패널 프레임을
  컴포넌트로 모았다.
- **`legacy.css` 2927줄을 화면 9개로 쪼개고 캐스케이드를 명시했다.** 그 파일은
  **레이어 밖**이라 어떤 `@layer`보다도 항상 이겼는데 그 사실이 코드 어디에도 없어서
  같은 함정에 두 번 빠졌다(`* { padding:0 }`이 컴포넌트의 모든 padding을 이겨 셀렉트가
  24×24로 찌그러진 것, 팔레트 폭이 `.vt-viewer-card`를 못 이긴 것).
- **타입 스케일을 앱 전체로 넓혔다**(UI 텍스트 12px / 수치·경로·시간만 mono 10.5~11px,
  `20-design-system.md` §3). 조작 요소가 메타데이터 크기에 앉아 있던 자리를 고쳤다 —
  패널 머리말 버튼과 필터 칩이 pid·용량과 같은 11px이었고, 폰에서 화면을 바꾸는 유일한
  수단(하단 내비 라벨)이 화면에서 가장 작은 글씨였다. 헤더는 32px로 줄였다.
- **`⋯ 더보기`를 없앴다**("⋯ 폐지 → 레일 + 팔레트"의 마지막 조각). 그 메뉴의
  6개 항목을 추적하니 마이크 하나 빼고 전부 다른 입구가 이미 있었다 — 마이크를 레일
  바닥으로 꺼내고 메뉴를 지웠다. 설정 ⚙도 레일 바닥에 다시 꺼냈다(2.1.0에서 48px
  아이콘 레일이 대체되며 사라져, 입구가 메뉴 두 단계 안이나 `Mod+,`뿐이었다).
- **`auth.py` 774줄을 패키지 8파일로 갈랐다.** 미룬 이유가 줄 수가 아니라 **조용히
  틀리는 함정**이었다: 하위 모듈이 `from auth import DEVICES_PATH`로 값을 굳히면
  테스트 픽스처의 격리가 안 먹는데 **테스트는 통과한다** — 대신 사용자의 실제 파일에
  기기가 등록된다(가설이 아니라 재현했다). 격리가 성립하는지 보는 테스트를 같이 넣었다.
- **원격(peer) 표면에 관문을 세웠다.** 2.2 이월이 전부 원격 축이라 `@capability`로
  등급·응답 필드 정리를 한 곳에 모았다. 그 김에 `peer_file`이 B의 저장소 키(`id`)와
  절대 경로를 A에게 그대로 내려보내던 것을 지웠다 — 모양이 A의 것과 똑같아서, 그 `id`로
  `/api/files/{id}`를 부르면 오류 없이 **다른 파일이 열린다**.
- `scripts/check_docs.py`에 검사 5종 추가: 개인 값(실제 도메인·tailnet 이름·개인 홈
  경로·공인 IP), `CLAUDE.md` 예산과 색인 링크, 전역 스킬 사본 동기화, 코드가 읽는
  설정 키가 `config/vt.defaults.env`에 있는지. 마지막 검사로 누락 21개를 찾아 채웠다.

### Fixed

- **레일에 저장소 절반이 안 보였다.** 탐색 깊이 상한(3)과 넓힌 탐색 경계(`$HOME`)가
  곱해져 `~/GitHub/work/proj`처럼 한 칸 더 들어간 것이 통째로 빠졌다
  (실측 13 → 28개). 깊이는 이제 루트마다 다르다 — `GitHub`·`projects`·`src` 같은
  컨테이너 이름 밑에서만 한 단계를 더 준다. 대신 `Library`·`Downloads` 등은 **탐색
  전용** 제외 목록에 넣었고(파일 브라우저의 열람 경계는 건드리지 않는다), 저장소가
  200개를 넘으면 멈추고 레일이 "일부만 표시"라고 말한다.

- **지연 청크가 지연이 아니었다 — 초기 페이로드 379KB → 233KB.** `app.js`가
  `panels.js`를 **정적 import**하고 있어서 "지연 청크"가 부팅 때 무조건 받아졌고,
  크기 게이트는 `app.js`만 재서 그걸 못 봤다. 원인은 `manualChunks`가 화이트리스트라
  지연 청크가 공유 모듈 하나를 import하는 순간 그 모듈과 딸린 그래프가 청크로 승격되고,
  그러면 entry가 청크를 정적으로 끌어가는데 **빌드도 크기 게이트도 통과한다**는 것이다
  (app.js는 오히려 작아지니까). 규칙을 뒤집어 지연 대상만 열거한다.
- **숨은 탭에서 패널 폴링이 계속 돌던 것**과 **접힌 레일이 정체 없는 색 막대 기둥이던
  것**을 고쳤다(48px 접힘에서 에이전트 마크가 `row-main`과 함께 숨어 4px 막대 둘만
  남아 있었다 — 마크를 접힘 전용으로 다시 그리고 이름·상태는 툴팁으로 돌려줬다).
- **터미널 타이핑이 멎었다가 한 번에 쏟아지던 것.** 동기 파일시스템·subprocess
  작업이 **이벤트 루프 위에서** 돌고 있었다. 그 시간 동안 서버 전체가 멈춘다 —
  HTTP도, WebSocket도, PTY 입출력 브로드캐스트도. 웹 터미널에서는 키 입력이
  소켓 버퍼에 쌓였다가 한꺼번에 처리되는 모습으로 나타난다.
  - 실측(폴링 부하 + 초당 12타 타이핑 28초): 키 입력 왕복 p90 **829ms → 9.4ms**,
    1초 넘게 멈춘 키 **25개 → 0개**, 한 번에 몰려 온 최대 글자 수 **20 → 0**.
    이벤트 루프가 막힌 시간은 40초 중 **16.4초 → 0.6초**.
  - 최대 블로커는 `/api/worktrees`였다. 저장소마다 git 서브프로세스를 도는
    1~2초짜리 동기 작업인데 `to_thread` 없이 async 핸들러에서 불렸고, TTL 5초
    캐시에 폴링이 8초라 **적중률이 0**이었으며, single-flight가 없어 동시 요청이
    각자 전체 탐색을 직렬 반복했다(1.3초가 15~20초로 불어난 경로).
  - 같은 결함을 `tmux`·`pty`·`peer`·`git`·`voice` 라우트 13곳에서 더 찾아 고쳤다.
    `voice.py`의 `_cancel_tts_playback`은 `pkill`을 최대 3번 timeout 2초로 돌아
    **최악 6초** 루프를 막고 있었다. `git`의 3건은 `_resolve_repo_top →
    _git_toplevel → _git → subprocess`로 **3겹 아래** 숨어 있었다.
  - `/api/capabilities`도 **99ms → 2.3ms**. `tailscale status --json`(53.6ms)과
    터널 상태 조회(32.9ms)가 캐시 없이 매 호출 서브프로세스를 띄우고 있었다.

- **레일에 행이 하나만 보이던 것.** `Rail.tsx`가 `rail-fetch.ts`의 모듈 전용
  변수 `_gitCache`·`GIT_CACHE_MS`를 참조해 `ReferenceError`를 던졌고, 그게 스토어
  구독자 안에서 나는 바람에 뒤따르는 행 조립이 통째로 중단됐다. 행 **1개 → 14개**.
  캐시를 복제하지 않고 `cachedDiffCount`/`diffCountStale` 접근자만 열었다.

- **QR 온보딩이 "등록 링크가 만료되었습니다"로 끝나던 것.** 티켓은 1회용이라
  같은 티켓이 두 번 제출되면 두 번째는 반드시 401인데, 첫 제출이 이미 성공해
  기기 등록과 세션 쿠키까지 받은 뒤라면 그 401은 실패가 아니라 "이미 됐다"는
  뜻이다. 구분하지 않아 **로그인에 성공한 사용자에게 에러가 떴다.** 이제 401을
  받으면 `/api/capabilities`로 인증 여부를 먼저 확인하고 통과시킨다.
  (이번에 관측된 이중 제출 자체는 테스트 도구가 URL을 두 번 로드한 탓이었지만,
  뒤로가기·새로고침·프리렌더로도 같은 일이 생길 수 있어 방어는 그대로 둔다.)

- **레일 행이 키보드로 열리지 않던 것.** `role="button"` + `tabindex="0"`만 있고
  `onKeyDown`이 없어 Enter·Space가 아무 일도 안 했다. div에 버튼 역할만 붙이면
  브라우저가 키보드 활성화를 대신 해주지 않는다. 활성 행에 `aria-current`도 없어
  스크린리더가 선택을 알 수 없었다.

- **Claude Code 훅이 서버에 닿지 못하고 있었다.** `agent_hook.sh`가 인증을 보내지
  않아 `VT_AUTH_TOKEN`이 설정된 서버에서 `POST /api/agent/event`가 **1,440번 전부
  401**이었다(성공 0건). `main.py`의 설계 주석은 이미 *"기계: clipboard_daemon·tui·
  hook은 Bearer/query로 VT_TOKEN 직접 전달"*이라고 적고 있었는데 훅에만 그 구현이
  빠져 있었다. 그동안 **에이전트 상태**(idle/working/waiting/done — 레일 dot·파비콘
  배지·워크트리 탭 마크)와 **프롬프트 큐 자동 투입**(stop 훅이 유일한 트리거),
  감지 커버리지의 `trust: high`가 전부 죽어 있었다.
  `clipboard_daemon.py`와 같은 방식으로 `~/.vt.env`에서 토큰을 읽어 Bearer로 보낸다.

- **그 실패가 보이지 않던 것.** 훅은 Claude를 막으면 안 되므로 조용히 넘어가는 것
  자체는 옳지만, 예전 코드는 `except Exception: pass` 한 줄이라 **아무 흔적도 남기지
  않았다** — 그래서 1,440번이 눈에 안 띄었다. 이제 마지막 실패만 한 줄로
  `~/.vt/hook-last-error`(0600)에 남기고 성공하면 지운다(무한히 자라지 않는다).
  `fsh hooks status`가 그 줄을 읽어 **"등록은 됐지만 서버에 닿지 못합니다"**를
  띄우고 401이면 `VT_AUTH_TOKEN`을, 연결 실패면 `fsh status`를 가리킨다.
  등록 여부와 동작 여부는 다른 질문인데 지금까지 앞쪽만 답하고 있었다.

### Changed

- **TTS 요약이 음성 데몬이 떠 있을 때만 울린다**(원래 설계로 되돌림).
  그 전에는 조건 없이 위임해서, 음성을 안 쓰는 동안에도 Claude가 멈출 때마다
  `afplay`/`say`가 응답 끝 200자를 읽었다. 판정은 `fsh`의 `_is_running voice`와
  **같은 기준**(PID 파일 + `kill -0`)이다 — `pgrep` 같은 이름 매칭을 쓰면 한
  머신에서 인스턴스를 둘 돌릴 때 남의 데몬을 자기 것으로 오인한다(`bin/fsh`가
  `pkill`을 버린 것과 같은 이유).
  ⚠ **`POST /api/agent/event`는 이 조건에 걸지 않는다.** 그건 상태 배지·프롬프트
  큐 자동 투입·감지 커버리지의 전제라, 음성으로 게이팅하면 음성을 안 켠 사람에게서
  그 기능들이 통째로 죽는다. 소리를 내는 부분만 잠갔다.
  (참고: 이 훅은 LLM을 부르지 않는다 — transcript 파일에서 마지막 text 블록을
  잘라낼 뿐이라 토큰 비용은 0이다. 바꾼 이유는 비용이 아니라 "듣지 않는 소리".)

- **이모지를 UI에서 전부 걷어냈다.** `DESIGN.md §0`이 "No emoji as a UI asset"을
  이미 규칙으로 두고 있었는데 키바·파일 패널·큐·설정·경고·캐럿이 그 밖에 있었다.
  이모지는 OS·폰트마다 모양이 갈리고 `currentColor`를 안 따라 스킨 전환에서 혼자
  튄다. `js/ui/icons.js`에 15종을 추가해 교체했다. 방향 아이콘은 하나(`chevron-down`)를
  CSS로 돌려 쓰고, 「실행 중」 점은 이미 있던 `.status-dot` 컴포넌트를 재사용한다.
  **맥 단축키 표기(`⌘⇧⌥⌃`)와 타이포그래피 기호(`→ ← ↑ ↓`)는 그대로 둔다** —
  그건 아이콘이 아니라 글자다.

- **접힌 dock이 아이콘을 보여준다.** `writing-mode: vertical-rl`로 한글 라벨을
  세우던 것을 아이콘으로 바꿨다. 세로쓰기는 글자가 눕는 라틴 문자를 전제한
  패턴이라 한글에는 성립하지 않는다 — 음절이 쌓여 「소/스/컨/트/롤」이 됐다.
  탭 높이 **83px → 37px**, 전체 이름은 `title` 툴팁으로 남는다.

- **레일 활성 행이 선택으로 읽힌다.** 밝은 notepad 스킨만 `--color-surface-active`가
  검정 오버레이(`rgb(0 0 0 / .18)`)였다 — 어두운 스킨 5종은 흰색이라 "떠오름"인데
  종이 위에서 어둡게 덮으면 **"흐려짐 = 비활성"**으로 읽힌다. 대비 크기가 아니라
  방향이 뒤집힌 것이었다. 공유 토큰(hover 대비 1.35:1로 튜닝됨)은 그대로 두고,
  레일 행에서 `--color-bg-3` + `--shadow-e1`로 스킨과 무관하게 "떠 있음"을 만들고
  이름에 `--color-acc`와 굵기 600을 준다. 액센트를 **채움이 아니라 글자색**으로
  써서 "화면당 solid 액센트 1개" 규칙과 충돌하지 않는다.

- **레일에서 같은 단어가 14번 반복되던 것.** 그룹 헤더가 이미 「유휴」라고 말하는데
  행마다 또 「유휴」를 적어 목록 전체가 같은 단어로 덮여 있었다. 계획서가 상태
  dot에 대해 정한 규칙("idle이면 dot을 안 그린다 — 상시로 붙은 회색 점은 정보가
  아니라 노이즈다")을 글자에도 적용했다. 행에는 그룹 헤더가 말해주지 않는
  마지막 활동 시각만 남는다.

- **레일 헤더가 세는 것을 사실대로 말한다.** 「워크트리 · 13」이라고 했지만 13개가
  전부 각 저장소의 **본체 체크아웃**(`isMain`)이었고 `git worktree add`로 만든 것은
  0개였다. 「저장소 N」을 기본으로 하고 부가 워크트리가 있을 때만 그 수를 덧붙인다.
  행이 워크트리 단위라는 구조는 그대로다 — 바꾼 것은 요약 문구뿐이다.

- **워크트리 목록이 `stale-while-revalidate`로 바뀌었다.** TTL 20초(폴링 주기보다
  길게) + single-flight 잠금 + 낡은 값 즉시 반환. 프런트 폴링은 60초로 늦추고
  서버가 이미 쏘고 있던 `/ws-workspace`의 `worktrees_changed` push를 **처음으로
  구독한다**(그 채널에 클라이언트가 한 곳도 없었다). 변경은 오히려 더 빨리 반영된다.

### Added

- **`npm test`가 타입 검사를 먼저 돈다**(`npm run typecheck` = `tsc --noEmit`).
  Vite는 트랜스파일만 하고 타입을 보지 않아서, 정의되지 않은 이름을 참조하는
  `.tsx`가 빌드도 테스트도 통과해 배포됐다 — 위의 레일 `ReferenceError`가 그렇게
  새어나갔다. 이 검사 한 번에 그 버그와 타입 오류 하나가 같이 잡혔다.

- **`server/tests/test_no_blocking_in_async.py`** — async 핸들러가 (직접이든 동기
  헬퍼를 3겹까지 경유하든) 이벤트 루프에서 동기 블로킹을 부르면 실패하는 AST 가드.
  중첩 함수가 `to_thread`로 실려 가는 경우는 안전으로 판정한다. 가드 자신이 실제로
  위반을 잡는지 확인하는 테스트도 함께 둔다 — 분석기가 조용히 아무것도 안 잡는
  상태로 썩는 것을 막는다.

- **`server/tests/test_worktree_cache.py`** — 위 캐시 계층의 회귀 방지 7건
  (이벤트 루프 비차단·TTL이 폴링 주기보다 김·single-flight·SWR·배경 갱신 중복 방지).

## [2.1.5] — 2026-09-16

### Added

- **붙여넣기가 서버 결정으로 바뀌었다(N24·N25·N26·N29).** 지금까지 브라우저가
  "괄호 붙여넣기를 쓸지"를 추측해 마커를 붙였다. 브라우저는 pane 안쪽 앱이
  괄호 모드를 켰는지 알 수 없어서, vim이 아닌 곳에 `200~`가 그대로 찍히거나
  반대로 자동 들여쓰기가 계단처럼 망가지는 일이 있었다. 이제 **서버가 pane의
  입력 모드를 직접 읽어**(termios의 ICANON, 출력 스트림에서 본 DECSET 2004)
  결정한다. 새 경로: WS `paste` 메시지와 `POST /api/sessions/{id}/paste`.
  - **tmux 세션은 tmux 자신에게 위임한다** — `paste-buffer -p`가 pane의 실제
    모드를 보고 괄호 여부를 정한다. 우리가 한 번 더 추측하지 않는다.
    tmux 3.7+에서는 `-S`로 tmux 쪽 정제도 끈다(우리가 이미 정제했다).
  - **제어문자는 iTerm2 규칙으로 화이트리스트**한다(tab·LF·FF·CR·^V만 통과).
    ESC는 괄호 붙여넣기일 때만 `␛`로 무력화한다 — 괄호가 아니면 아예 제거된다.
  - **정규 모드에서 한 줄이 한도를 넘으면 조용히 사라지던 것을 거절로 바꿨다.**
    macOS `PC_MAX_CANON`은 1024바이트인데, 넘기면 잘리는 게 아니라 **그 줄이
    통째로 증발한다**(실제 PTY로 확인). 이제 보내기 전에 막고 이유를 알린다.
  - `fsh doctor paste` — 지금 이 터미널이 무엇을 보내는지 그대로 보여준다.

- **Codex 사용량이 자동으로 잡힌다(96).** clauth와 같은 한도형 provider로
  추가했다. 로그 파싱이 아니라 **Codex CLI 자신이 쓰는 OAuth 사용량 API를
  직접 부른다**(`~/.codex/auth.json`의 토큰을 매 호출마다 읽어 그 자리에서만
  쓰고 저장하지 않는다). 원격 API라 60초 TTL 캐시를 쓰고, 429나 네트워크
  오류면 이전 값을 `stale`로 표시해 계속 보여준다(끄는 것보다 낫다).
  응답은 화이트리스트로만 정규화해 `credits`·`model_usage` 같은 건 정규화
  함수를 나가는 순간부터 존재하지 않는다. 사용량 패널은 **한 줄도 안 고쳤다** —
  프로필 카드가 이미 provider를 가리지 않아서 그대로 그려진다.

- **MCP 서버 관리(97, 1단계).** 설정 →「MCP」. Claude Code·Codex·agy에 정의된
  MCP 서버를 **전역과 지금 워크트리 기준으로 한 화면에서** 보고 켜고 끈다.
  세 CLI 모두 스코프와 on/off를 공식으로 지원하지만 각자 "지금 이 프로젝트"만
  알아서, 프로젝트를 오가며 쓰는 사람에게는 전체를 보는 화면이 없었다.
  - **아무것도 저장하지 않는다.** 화면을 열 때마다 실제 설정 파일을 읽고,
    토글하면 그 파일에 바로 쓴다 — 그래서 터미널에서 직접 고친 것도 항상
    최신으로 보이고, "우리 기록과 실제 파일이 어긋나는" 상태가 없다.
  - **값은 절대 내보내지 않는다.** `~/.claude.json` 하나를 읽으면 거기 적힌
    다른 모든 서버의 키까지 올라오는데 이 UI는 터널 너머에 노출된다. env·헤더는
    **키 이름과 "값이 박혀 있다/참조다"** 까지만 내려간다.
  - **정직하게 말한다.** 세 CLI 다 설정을 세션 시작 시 한 번만 읽으므로 "껐다"가
    "지금 안 불린다"를 뜻하지 않는다. 반영 시점을 항상 같이 보여주고, 확인하지
    못한 것은 **모른다고 쓴다**(agy의 반영 시점이 그렇다). 쓰기 결과가
    "확인 실패"면 켠 것처럼 보이지 않는다.
  - 덤으로 두 가지를 진단한다: 저장소에 커밋되는 `.mcp.json`에 평문 키가 있으면
    경고하고, Codex가 확장하지 않는 `${VAR}` 표기가 보이면 알려준다(조용히
    깨지는 종류다).
  - 토글은 **승격 세션이 필요하다** — MCP를 켜고 끄는 건 에이전트가 부를 수 있는
    도구를 바꾸는 일이다.

### Changed

- **큰 파일 둘을 쪼갰다(순수 이동, 동작 변화 없음).**
  - `server/routes/files.py` 961줄에 파일 탐색·git·파일 저장소 세 도메인이
    같이 있었다 → git을 `routes/git.py`로 분리(467 + 536).
  - `frontend/js/panels/settings.js` 870줄에 섹션 아홉 개가 나열돼 있었다 →
    `panels/settings/`로 분해(140줄 껍데기 + 공유 컨트롤 + 섹션 7개).
- **프롬프트 큐 화면이 지연 청크가 됐다.** 큐를 한 번도 안 여는 세션이 11KB를
  미리 받을 이유가 없다. 이 과정에서 규칙 하나가 실측으로 확정됐다 — 지연
  청크는 `core/store`·`layout/store`·`term/session`을 import하면 안 된다(하나만
  끌어도 공유 싱글톤이 청크로 옮겨가 지연이 지연이 아니게 된다).

---

## [2.1.4] — 2026-09-14

### Changed

- **세션 탭 줄(`#tabs`)이 사라졌다(N37, 10 §4 3단계 완료).** 상단 바의 탭은
  이제 **워크트리 탭 하나뿐**이다. 탭 줄이 하던 일은 전부 옮겨졌다:
  - **이름과 순서의 출처가 세션 레코드다.** 2.1.3까지 좌우 순환(Mod+Shift+←/→)도
    워크스페이스 스냅샷 저장도 `#tabs .tab`의 **DOM 순서**를 읽었다. 이제
    `core/store.js`가 명시적 순서 배열을 갖는다. 재정렬은 `Mod+Alt+Shift+←/→` —
    레일 목록은 긴급도로 정렬되므로 그 자리에 드래그 재정렬을 달 수 없다.
  - **세션을 pane으로 끌어다 놓는 드래그 소스가 레일 세션 행으로** 옮겨졌다
    (마우스·터치 공통). 닫기·이름 변경은 레일 행과 세션 시트에 이미 있었다.
  - 에이전트 마크·상태 dot·「읽지 않음」은 2.1.3에서 워크트리 탭이 이미 받았다.
  - 부수 효과로 app.js가 6.6KB 줄었다.

### Added

- **kitty 키보드 프로토콜 1·2층(N12).** `Ctrl+Shift+문자` · `Shift+Enter` ·
  `Ctrl+Enter` · `Ctrl+Tab`은 레거시 터미널 인코딩에 자리가 없어 웹 터미널에서
  **아예 전달되지 않던** 조합이다. 이제 CSI u로 보낸다. **앱이 모드를 켰을
  때만** 인코딩한다(`CSI > flags u` 협상) — 안 그러면 모드를 안 켠 셸에
  `\x1b[97;6u`가 그대로 찍힌다. 우리 UI 단축키를 먼저 판정하므로 앱이 모드를
  켠 동안에도 `Mod+K`가 PTY로 새지 않는다.
  ⚠ tmux 3.3+에서 `extended-keys`가 꺼져 있으면 tmux가 막아 안쪽 앱까지 못
  간다(직접 켜려면 `set -s extended-keys on`). 사용자 tmux 서버 옵션을 코드가
  바꾸는 3층은 **의도적으로 넣지 않았다.**
- **Ghostty/Warp 테마 가져오기(N14).** 설정 →「모양」에 원문을 붙여넣으면 터미널
  팔레트와 **UI 토큰까지 추론해** 7번째 스킨(`imported`)으로 추가한다. 형식은
  내용으로 판별한다(사용자에게 묻지 않는다). 임의의 테마 파일에는 "흰 배경 +
  노란 전경" 같은 조합이 실제로 들어오므로, 본문 4.5:1 · 상태색 3:1 · 채움 버튼
  글자 4.5:1을 넘을 때까지 자동 보정하고 그래도 모자라면 무엇이 모자라는지
  화면에 적는다. 파서·추론은 지연 청크라 번들 본체가 커지지 않는다.
- **자기보고가 감지 커버리지에 반영된다(N9).** `trust: high`는 지금까지
  `path == "hook"`일 때만 나왔고 그 값은 claude일 때만 세워졌다 —
  codex/aider/gemini는 패턴을 아무리 넣어도 영원히 「보통」이었다(TODOS에 적힌
  "패턴이 얕아서"는 사실이 아니었다). `fsh pane report --agent <이름>`을 쓴
  CLI는 「자기보고 · 높음」이 된다. 훅과 같은 1차 정보이기 때문이다.
- **`fsh doctor`·`fsh status`가 "서버가 옛 코드로 돌고 있음"을 경고한다(N28).**
  파이썬은 import 시점에 모듈을 올리므로 재시작 없이는 수정이 반영되지 않는다 —
  2026-09-09에 붙여넣기 잘림을 코드 버그로 몇 시간 쫓았는데 원인이 이것이었다.
  `server/*.py`의 최신 mtime과 서버 프로세스 시작 시각을 비교한다.

### Fixed

- **붙여넣기 페이로드가 키 입력용 필터를 타고 있었다(N27).** `pty_manager`의 두
  방어선은 **사용자가 친 키**를 위한 것인데 bracketed paste 내용에도 적용됐다:
  붙여넣는 텍스트 안의 `ESC[...c`/`ESC[...R`가 조용히 삭제됐고, bracketed paste는
  ESC로 시작하므로 세션이 붙자마자 붙여넣으면 부팅 grace(0.5초)에 걸려 **통째로**
  사라졌다. 이제 입력을 붙여넣기/키 입력 조각으로 갈라 키 입력에만 필터를
  태운다(마커가 WS 프레임 경계에서 갈라져도 이어서 판정한다).
- **감지 커버리지 테스트가 개발자 실제 홈의 상태 파일을 읽고 있었다.** fixture에
  `VT_STATE_DIR` 격리 추가.

---

## [2.1.3] — 2026-09-14

### Fixed

- **clauth 사용량이 몇 주째 조용히 꺼져 있었다(U1).** 피드(`~/.clauth/status.json`)가
  schema 2로 올라갔는데 어댑터가 `schema == 1`만 받아 `available:false`를 냈고,
  게이팅 규칙상 사용량 탭도 HUD 칩도 통째로 사라졌다 — 에러는 어디에도 안 떠서
  아무도 몰랐다(온보딩 버그를 쫓다 우연히 발견). 이제 schema 1·2를 모두 받고,
  **모르는 버전은 계속 조용히 끄되 그 사실이 설정 →「정보」에 보인다**(본 schema
  값 + 지원 범위까지). 토큰류는 기존 화이트리스트 원칙대로 응답에 안 실린다.

### Added

- **폰에서 호스트를 바꿀 수 있다(C1).** 호스트 칩은 좌측 레일에만 있었는데
  compact(<720px)에서는 레일이 통째로 숨어, 멀티호스트를 켜 둔 채 폰을 열면
  로컬에 갇혔다. 플릿 홈 상단에 sticky 호스트 헤더를 뒀다 — 좌표 팝업이 아니라
  목록 위로 펼치는 시트라 화면 밖으로 나가지 않는다. 레일과 **같은 설정 키**를
  쓰고 서로의 변경을 구독하므로 창 폭을 오가도 갈라지지 않는다.
- **원격 세션의 「연결된 화면」과 스크롤백 검색(C1).** 둘 다 원격에서 꺼져 있던
  기능이다 — 로컬 API는 요청을 받은 맥의 tmux·버퍼만 보기 때문. 이제 **PTY를
  소유한 호스트**에게 물어본다(`/api/peer/clients{,/detach,/solo}` ·
  `/api/peer/search`, 프록시는 `/api/hosts/{id}/…`). 등급 경계가 그대로 UI가
  된다: **보는 건 view, 끊는 건 control** — view뿐이면 목록만 보이고 끊기
  버튼은 감춘 뒤 이유를 적는다. 「이게 내 화면인가」는 브라우저가 만든 화면
  토큰으로 판정하고, 그 토큰은 `peer-<상대 id>-` 접두사 안에 갇혀 있어 남의
  화면을 자기 것이라 주장할 수 없다. 팔레트 `~` 검색은 호스트 스위처가 가리키는
  호스트를 뒤진다.
- **워크트리 탭이 에이전트 마크·상태 dot·읽지 않음을 갖는다(N37, 10 §4 3단계
  진행 중).** 세션이 여럿이면 가장 급한 것 하나로 접는다(레일 워크트리 행과 같은
  규칙). idle이면 dot을 안 그린다 — 상시로 붙은 회색 점은 정보가 아니라 노이즈다.
- **인라인 이미지 미리보기(T3).** 지금까지 이미지는 "바이너리 파일 — 미리보기를
  지원하지 않습니다"였다. 뷰어 페인이 `<img>`로 그리고 바이트는 새 엔드포인트
  `GET /api/fs/raw`가 준다. 열람 경계는 fsguard 하나 그대로이고, 그 위에 타입
  화이트리스트를 얹었다 — png·jpeg·gif·webp·bmp·ico만, **확장자와 매직 바이트가
  둘 다 일치할 때만**. **SVG·HTML·PDF는 제외한다**: 같은 오리진으로 나가는
  스크립트 가능 문서라 그 자체가 XSS다(SVG는 텍스트라 뷰어가 소스로 보여준다).
- **롱프레스 키 변형(M4).** R4가 n/p에만 만든 동작을 아무 키에나 붙일 수 있게
  일반화했다 — `-`↔`_` · `/`↔`?` · `~`↔`` ` `` · `|`↔`\`. 폰 키바는 자리가
  12칸뿐이라 그 기호들을 새 버튼으로 넣을 수 없다.

### Changed

- **"맥에서도 열기" 계열 이름 구분(U7).** 상시 토글과 1회 동작의 이름이 거의
  같아 어느 쪽이 지금 이 세션을 여는 건지 알 수 없었다 — 「새 세션을 맥에서도
  열기」(토글) / 「지금 이 세션 맥에서 열기」(동작)로 갈랐다.
- **세션 이름의 출처가 탭 DOM에서 세션 레코드로 옮겨갔다(N37 준비).** 지금까지
  "이 세션의 이름"은 `tabEl.querySelector('.tab-name').textContent`였고 그 표현이
  10개 파일에 흩어져 있었다 — 세션 탭 줄을 워크트리 탭 안으로 흡수하려면 그 DOM이
  사라져야 하는데, 그러면 이름도 같이 사라진다. 화면은 안 바뀐다.
- **xterm `smoothScrollDuration: 0`을 명시한다(P8).** 기본값이지만 적어 둔다 —
  터미널 스크롤은 "읽던 자리를 찾는" 조작이라 미끄러지는 동안 글자가 흐르면 눈이
  못 따라가고, 터널 너머에서는 입력 지연처럼 보인다.

---

## [2.1.2] — 2026-09-13

### ⚠️ Breaking changes

- **구 CLI 명령어 `vt` 제거.** `bin/vt`(심링크)와 `bin/vt.ps1`을 지웠다. 2026-08에
  `vt` → `fsh`로 개명하면서 하위 호환으로 남겨둔 것인데, 2.1 작업 전 정리했다.
  `install.sh`가 예전 설치본이 남긴 끊어진 `~/.local/bin/vt` 심링크를 지운다.
  **환경변수 `VT_*`·설정 파일 `~/.vt.env`·런타임 경로 `~/.vt/`·`/tmp/vt-*`는 그대로다**
  — 이건 CLI 이름이 아니라 런타임 계약이라 건드리지 않았다.

### Added

- **2.1.0 「새 셸」 골격(진행 중, docs/plan-2.1/).** 표면 레이어(N16, xterm을 페인
  트리 밖 절대좌표 레이어로) 위에 Solid + TypeScript(N17/18) 크롬을 새로 얹었다.
  - **헤더·레일·dock·HUD.** 반응형 4구간(compact/regular/wide/xwide, N34) ·
    워크스페이스 칩 + 연결된 화면(N37) · 48px 아이콘 레일을 대체한 252px
    워크트리 레일(N36, 2.1.1 전까지는 세션을 그 자리에 그린다) · 큐·포트·
    사용량·소스컨트롤을 모달에서 dock 탭으로 옮긴 392px dock(N35, 소스컨트롤은
    2.1.1까지 읽기 전용) · 상태바 HUD 24px(N34) · 분할선 드래그 중 px+칸 수
    오버레이(N43).
  - **코드뷰어를 페인으로.** 1230줄 모달 코드뷰어를 없애고, 파일은 pane 트리의
    리프(`kind: 'viewer'`)로 연다(N35). 진입점은 팔레트 최근 파일 목록 +
    실제 fuzzy 파일 검색(`GET /api/fs/search`, N5/N40 일부 — 스크롤백 검색(`~`)과
    나머지 접두사(`@`워크트리·`#`큐·`!`포트)는 아직).
  - **디자인 시스템.** 모서리 6→5px/14→10px 한 단계로, `--shadow-e1` 삭제,
    4단 배경 순서 재조정(D1) · 6스킨 값 재조정(windows가 VS Code 아류에서
    벗어남) · SVG 에이전트 마크 5종이 이모지를 대체(D3, N33).
  - **기기 스코프 설정(N3).** `terminal.fontSize`·rail/dock 폭·keybar 접힘처럼
    "이 기기에서만" 이어야 하는 값이 전역 워크스페이스와 분리된 저장소
    (`/api/device-settings`, `vt_device` 쿠키로 기기 식별)로 옮겨갔다 — 폰에서
    키운 폰트가 맥 터미널까지 커지던 문제.
  - **포트 탭.** 같은 pid의 포트를 대표 행 아래 들여써서 병합, 행 높이 24px,
    폴링 2초(U4/D4).
  - **설정 → 음성 탭.** 웹 푸시·작업 완료 알림·Whisper 모델·맥 로컬 음성·
    연결된 화면 5항목을 실 API로 배선(N42).
  - **큐 대상 칩 + 스니펫 스코프.** 큐 항목에 대상 세션 표시, 스니펫이
    프로젝트/전체 스코프 탭 + "새 섹션에서 실행"(분할 + 같은 cwd로 새 세션)을
    지원(N6/U8).
  - **모바일 플릿 홈.** compact(<720px) 하단 내비 5탭(플릿|터미널|변경|큐|설정) +
    상단 상태 바, 개입 필요한 세션의 승인 질문에 인라인 버튼으로 응답
    (`POST /api/sessions/{id}/keys`, N38).
  - 2.1.0 게이트(대비 검사 6스킨·app.js ≤300KB·doc drift) 통과 상태. 남은 것:
    사용량 카운터 프로바이더(N10/N41), 팔레트 나머지 접두사 + Solid 통합,
    `DESIGN.md` 재작성(N15).

- **2.1.1 「워크트리 · 감지 커버리지 · dock 쓰기」(진행 중, docs/plan-2.1/).**
  - **워크트리(N8/N44).** 좌측 레일과 `fsh worktree`에서 git 워크트리를 발견·
    생성·삭제·열기. 발견은 fsguard 루트를 깊이 3까지 훑어(`.git`을 만나면 멈춤)
    저장소마다 `git worktree list --porcelain`을 읽고 ahead/behind·변경 파일 수·
    그 안에서 돌고 있는 tmux 세션·포트 대역을 붙인다(5초 캐시).
    생성은 `~/.worktrees/<저장소>/<이름>`·`feat/<이름>` 고정에 네 가지 선택 단계
    — node_modules 심링크(기본, 재설치 없이 바로 쓴다) · `.env` 상속(있는
    `PORT`류 줄만 배정 대역으로 치환, 없는 키는 안 만든다) · 포트 대역(5200,
    +100) · 에이전트를 `wt-<저장소>-<브랜치>` 세션에서 시작.
    **`git worktree add` 이후 단계는 실패 시 전부 롤백한다** — 반쯤 만들어진
    워크트리를 남기지 않는다. 삭제는 메인 워크트리를 거부하고, 변경이 있으면
    `force` 없이는 409(`dirty:true`)다.
    심링크한 node_modules가 `base`가 아니라 메인 저장소의 **현재** 트리를
    비추므로, 생성 전에 package.json+락파일 해시를 비교해 `lockfile_mismatch`를
    경고한다(`GET /api/worktrees/precheck`).
    `~/.worktrees`는 존재하면 fsguard 루트에 자동 추가된다 — 안 그러면 방금 만든
    워크트리가 열람 경계 밖이라 자기 목록에서 사라진다.
  - **감지 커버리지 표(N9/N45).** `GET /api/agents/coverage` + 설정 → 에이전트 탭.
    패턴이 없는 CLI는 승인 대기 감지가 조용히 아무것도 안 하는데 그걸 볼 방법이
    없었다 — CLI별 `path`(`hook`/`pty`/`none`)·toml 줄 수·상태·`trust`를 드러낸다.
    codex/gemini/aider의 `enter`/`exit`를 **추측 없이** 각 프로젝트 공식 저장소
    소스에서 리터럴을 확인해 채웠다(출처·upstream 커밋 해시는 각 toml 주석에).
    소스를 읽은 것이지 실제 터미널 렌더를 검증한 게 아니라서 `trust: "mid"`로
    보고한다. `aider`는 상시 상태줄이 없어 안전한 `exit` 리터럴을 못 찾아
    enter만 채웠다. 배경: `docs/help/agent-detect.md`.
  - **dock 소스컨트롤 쓰기.** 2.1.0에서 읽기 전용이던 탭의 stage/unstage/commit을
    `POST /api/git/{stage,unstage,commit}`에 연결하고, 파일 행에서 그 파일을
    pane 뷰어로 여는 버튼을 붙였다.
  - **push·PR/MR은 만들지 않았다.** 빠진 게 아니라 **안 만들기로 결정한
    것이다** — 비활성 버튼조차 렌더링하지 않으므로 버그로 오해하지 말 것.
    FarShell은 샌드박스가 아니라 사용자 자신의 맥 터미널을 그대로 돌리는 도구고,
    push·PR 생성은 이미 그 터미널에서 하고 있으며, 계정을 여럿 쓰는 사람은
    저장소별 git config로 이미 해결해뒀다. 그래서 dock 커밋은 **ambient git
    자격증명**으로 나간다.
    이 결정의 여파로 **git 계정 저장소·승격 세션(N30/N31)은 구현·병합됐지만
    현재 어디에도 연결되지 않은 미사용 상태다** — push/PR을 위해 만든 층인데
    그 기능을 접었다. 그 자체로 위험한 코드가 아니라 되돌리지 않고 남겼고,
    2.2에서 다른 용도가 생기면 다시 쓴다. 접근 경로는 `fsh git-account`뿐이다.

- **2.1.2 「파일·공유 · 멀티호스트 · 영속 스크롤백」(docs/plan-2.1/).**
  - **파일 저장소와 공유 링크(N19~N23).** 업로드가 경로 기반 `/tmp/vt-uploads`에서
    id 기반 `~/.vt/files/`로 옮겨갔다(기존 파일은 기동 시 자동 이전). dock에 「파일」
    탭이 생겨 다운로드 / 경로 복사 / 터미널 삽입 / 링크 발급 / 삭제 다섯 가지를
    한다. 공유 링크는 **내 기기만**(등록 기기 + 로그인)과 **PIN**(5회 틀리면 링크
    소멸) 두 모드뿐이다 — 「누구나 열기」는 화면에 비활성으로 남겨 두되 제공하지
    않는다. 발급은 **승격(비밀번호 재확인)**을 요구하는 첫 UI 경로이고, 취소하면
    서명이 아직 유효해도 그 즉시 404다.
    공유 토큰은 목록 API로 내려주지 않는다(목록은 승격 없이 읽히므로 토큰이 거기
    실리면 승격 관문을 우회하는 셈) — 그래서 [복사]는 방금 발급한 링크에만 열린다.
    같은 이유로 **목록이 PIN 해시를 함께 흘리던 것을 막았다**(해시가 새면 4자리
    PIN은 오프라인에서 그냥 맞춰볼 수 있다). CLI는 `fsh files`.
  - **멀티호스트(N7/N39) — SSH가 아니라 서버-서버.** 계획서의 SSH attach 안을
    2026-09-12에 뒤집었다: SSH로는 ①연결 하나만 취소하거나 ②읽기 전용으로 시작하거나
    ③감사 로그를 남기는 것 중 무엇도 못 한다.
    1회용 티켓으로 페어링하고(secret은 선로에 안 실린다 — 요청은 `id+ts+nonce+HMAC`
    뿐, 60초 창·1회용 nonce·서명이 method+path에 묶임), peer는 `/api/peer/*`
    네임스페이스에만 닿는다(토큰 하나가 새도 서버 전체가 열리지 않는다).
    기본 등급은 **읽기 전용 `view`**, 입력은 `fsh host allow-control <id>`로만 켠다.
    레일 상단 호스트 스위처로 호스트를 고르고(기기 스코프 — 폰에서 바꿔도 맥 화면은
    그대로), 원격 tmux 세션은 WS 프록시를 거쳐 평범한 탭/pane으로 열린다.
    브라우저 WebSocket이 서명 헤더를 못 보내는 것이 이 구조가 서버-서버인 이유다.
    **알리고 기록하는 건 PTY를 소유한 호스트뿐이다** — 프록시는 출력 감시도
    스크롤백 영속화도 하지 않는다(이중 알림 방지).
  - **오프라인 호스트 레이아웃(C3).** 원격 호스트의 세션을 복원 때 못 찾아도 그
    칸을 빈 pane으로 강등하지 않는다. 잠깐 꺼진 호스트와 죽은 세션은 다르고, 둘을
    같이 강등하면 호스트를 다시 켜도 배치가 영영 사라진다.
  - **스크롤백 영속화(N13)와 `~` 검색 확장(N40).** 옵트인으로 PTY **출력만**
    디스크에 쌓고(입력은 절대 아니다 — 비밀번호가 남지 않게), 팔레트 `~` 검색이
    그 로그까지 읽는다. 세션당 소스는 하나(로그가 있으면 로그, 없으면 링버퍼)라
    같은 줄이 두 번 나오지 않으며, 덕분에 **이미 끝난 세션이나 서버 재시작 이전의
    출력**도 찾힌다.
  - **노출 포트 섹션(N22)·헤더 탭 워크트리 라벨(10 §4 1단계).** 포트 탭 하단에서
    열려 있는 터널을 보고 끊는다. 탭 이름은 워크트리 단위가 됐다(개수·수명은
    여전히 세션 단위 — 진짜 다중 세션 탭은 2.2로 이월).

- **`VT_RUN_DIR`** — 로그·PID·터널 레지스트리·업로드의 뿌리(기본 `/tmp`). 기존 경로는
  그대로다. 이걸 `VT_PORT`·`VT_TMUX_SOCKET`·`VT_STATE_DIR`·`VT_CONFIG`·
  `VT_WORKSPACE_PATH` 와 함께 바꾸면 **한 머신에서 두 인스턴스를 동시에** 돌릴 수 있다.
  예전엔 PID 파일이 공유돼서 다른 트리에서 `fsh stop` 을 치면 돌아가던 서버가 죽었다.

### Removed

- `requirements.txt` — 참조 0건이었다. `install.sh`는 `requirements-core.txt`/
  `requirements-voice.txt`를, CI는 거기에 `requirements-dev.txt`를 쓴다.

### Changed

- `.gitignore` — 두 구멍을 메웠다.
  - `release.yml`이 저장소 루트에 만드는 산출물(`RELEASE_NOTES.md`,
    `farshell-*.tar.gz`)이 무시되지 않고 있었다. 로컬에서 릴리스 절차를
    시험하면 그대로 미추적 파일로 남는다.
  - Claude Code 하네스의 런타임 상태 10종이 `.git/info/exclude`에만 있었다.
    그건 **clone 시 공유되지 않는다** — 다른 사람이 받으면 미추적 파일로
    쏟아진다. `.gitignore`로 옮겼다(`.claude/skills/`와 `settings.json`은
    저장소의 일부라 계속 추적한다).

### Fixed

- **24시간 세션이 만료돼도 이미 열려 있는 WebSocket은 무제한으로 살아 있었다.**
  HTTP는 요청마다 `TokenAuthMiddleware`가 다시 검사하지만 WebSocket은 그
  미들웨어를 타지 않아서, 핸드셰이크 때 한 번 인증한 뒤로는 연결을 영원히
  신뢰했다. 탭을 한 번도 새로고침하지 않으면 REST는 401인데 터미널만 계속
  붙어 있는 상태가 됐고, 결국 `SESSION_TTL` 24시간이 사실상 무제한이었다.
  `auth.spawn_session_watchdog()`가 60초마다 세션을 재검사해 만료되면
  `4001 session_expired`로 닫는다(핸드셰이크 실패와 같은 코드라 프런트는
  이미 재연결 금지로 처리하고 있었다 — 프런트 변경 없음). 적용 대상은
  `/ws/{id}`·`/ws-notify`·`/ws-agent`·`/ws-preview/{name}`·`/ws-workspace`
  다섯 곳. 인증이 꺼진 로컬 환경에서는 워치독이 즉시 종료돼 재검사하지 않는다.
- `requirements-dev.txt` 주석이 없는 파일(`server/tests/test_e2e_smoke.py`)을
  가리키고 있었다 → 실제 경로 `tests/e2e/test_smoke.py`.
- `run_server.sh` 주석 2곳이 `bin/vt`를 가리키고 있었다 → `bin/fsh`.

## [2.0.0] — 2026-09-08

**UI 전면 개편.** 그리드 뷰와 ⋯ 메뉴가 사라지고 3단 레이아웃(좌측 rail · 분할 pane ·
우측 사용량 레일)이 들어왔다. 서버가 에이전트 상태를 판정하기 시작했고, 설정·키맵이
기기 간에 따라온다.

### ⚠️ Breaking changes

- **그리드 뷰 제거.** 세션을 카드로 훑던 화면은 좌측 rail의 세션 목록과 커맨드
  팔레트(`Mod+K`)로 대체됐다. 프리뷰 자체는 남아 있다(rail 세션 카드·pane 선택 시트).
- **⋯ 메뉴 제거.** 그 안에 있던 항목은 전부 rail 또는 팔레트로 옮겨졌다 — 두 표면의
  내용이 같아서 어느 쪽을 익혀도 된다.
- **프런트엔드에 빌드 단계가 생겼다(Vite + Tailwind).** 소스에서 설치하면 Node.js가
  필요하다. **릴리스 tarball로 설치하면 필요 없다**(빌드가 이미 들어 있다).
- **`pane 닫기` 기본 키는 `Mod+Shift+W`** — `Mod+W`는 브라우저가 먼저 먹어 일반 탭에서
  가로챌 수 없다. 설정에서 바꿀 수 있고, 못 쓰는 조합은 그 사실이 화면에 표시된다.
- **Claude Code 훅 등록이 사실상 필수가 됐다.** 상태 배지·프롬프트 큐 자동 투입·TTS
  요약이 전부 훅에 의존한다. `fsh hooks install`로 등록한다(멱등, 기존 훅 보존).
  등록 전에는 조용히 아무 일도 일어나지 않으므로 `fsh doctor`가 상태를 알려준다.

### Added

- **분할 pane** — pane 헤더 버튼 또는 탭을 pane 가장자리에 드롭(5구역)해 분할, 구분선
  드래그. 폭 구간별 상한(compact 2 / regular 4 / wide 6)을 넘으면 분할 버튼이 비활성
  되고 이유가 툴팁에 뜬다. 레이아웃은 서버에 저장돼 새로고침·기기 전환에도 복원된다.
- **좌측 rail + 커맨드 팔레트(`Mod+K`)** — 세션·파일·큐·포트·사용량·설정.
- **에이전트 4상태**(`idle`/`working`/`waiting`/`done`) — 서버가 판정하고 탭·pane 헤더·
  rail 목록·파비콘·앱 아이콘 배지가 그걸 표시한다. rail 목록은 개입이 필요한 것이 위로
  정렬된다(탭 순서는 사용자 의도라 건드리지 않는다).
- **승인 대기 감지** — PTY 출력 패턴(`server/detect/*.toml`)으로 `waiting`을 잡고,
  **그 pane에는 프롬프트 큐를 투입하지 않는다**(큐 텍스트가 승인 답변으로 소비되는 것을 막는다).
- **pane 자기보고** — 훅이 `$TMUX_PANE`을 실어 보내 같은 디렉토리에 세션이 둘이어도
  정확히 한쪽만 표시된다. 훅이 없는 에이전트는 `fsh pane report`로 알린다.
- **설정 화면(`Mod+,`)** — 터미널·마우스/선택·접근성·키맵·정보. 값은 서버에 저장돼
  폰에서 바꾸면 맥에 반영된다. `screenReaderMode`가 처음으로 UI에 노출됐다.
- **키맵 재지정 + `passthrough`** — `Mod+F` 같은 셸 키를 터미널에 돌려줄 수 있다.
- **「앱에 마우스 이벤트 전달」 끄기** — vim/tmux가 마우스를 잡아도 드래그 선택이 항상 된다
  (iTerm2 기본 동작).
- **사용량 게이지** — clauth 피드를 읽어 프로필별 창(5h/7d)·리셋까지 남은 시간·폴백 체인을
  표시한다. 소스가 없으면 UI가 통째로 사라진다(`VT_USAGE_PROVIDER`).
- **연결된 화면 관리** — 세션에 붙은 클라이언트 목록과 "이 화면만 남기기"(맥 iTerm2 창 포함).
- **`fsh hooks` · `fsh pane report` · `fsh clauth`** CLI, `fsh help agent-state|clauth` 토픽.
- **CI에 문서 일관성 검사**(`scripts/check_docs.py`) + **릴리스 워크플로**(태그 → tarball
  → GitHub Releases).

### Changed

- 설정이 각 모듈의 `localStorage` 직접 접근에서 **설정 스토어**로 모였다. 기존 값
  (폰트 크기·스킨·자동 복사·`vt-a11y`·keybar 접힘)은 첫 실행에 자동 이관되고 원본 키는
  남는다.
- 상태 판정이 프런트에서 **서버로** 옮겨졌다. `/api/agent/status`·`/ws-agent`에 `status`가
  추가됐고 기존 필드는 그대로다.
- 파비콘 색이 디자인 토큰과 정렬됐다(작업중=그린, 대기=앰버, 완료=블루).

### Fixed

- 훅이 애초에 등록돼 있지 않아 **상태 배지·큐 자동 투입·TTS가 전부 동작하지 않던 문제**
  (`fsh hooks install`).
- 마지막으로 attach한 tmux 세션의 `tmuxName`이 워크스페이스 스냅샷에 안 남아, 다음 부팅에서
  "tmux 아님"으로 오판되던 문제.
- TTL 만료가 클라이언트에 전파되지 않아 화면과 서버 상태가 어긋나던 문제.
- 분할·닫기 후 pane 헤더 상태 dot이 stale로 남던 문제.
- 레이아웃 복원 시 살아있는 세션이 있는데도 빈 pane만 보이던 문제.
- 캐시가 없는 기기에서 서버 설정이 터미널에 적용되지 않던 문제.
- `/api/git/log`·`/api/git/show`·`/api/snippets` 등 문서에 없던 엔드포인트 7건 문서화.



### 상세 기록 (개발 사이클)

> 위 요약이 2.0.0의 핵심이고, 아래는 그 과정에서 남긴 상세 기록이다.
> 2.0 개발 사이클 동안 `[Unreleased]`에 쌓였던 항목들로 **전부 이 릴리스에 포함된다.**

### Changed
- **밀린 릴리스 태그 소급 정리 (2026-09-08).** `v1.4.0`·`v1.5.1`·`v1.6.0`·`v1.7.0`을
  각 버전의 `VERSION` 파일이 올라간 커밋에 annotated 태그로 달았다. `v1.3.0`과
  `v1.5.0`은 전용 릴리스 커밋이 없어 **일부러 달지 않았다**(각 절의 각주 참고) —
  태그는 "이 트리가 그 릴리스다"라는 사실 진술이라, 없는 트리를 가리키면 거짓 기록이 된다.

### Fixed
- **`fsh start`/`voice`/`mobile`을 반복 실행할 때마다 새 macOS 터미널 창이 계속 열리던 문제 수정.**
  `_tmux_already_open`(`bin/fsh`)이 "그 세션에 지금 붙어있는 클라이언트가 있는가"(`tmux
  list-clients`)만 확인하고 "세션 자체가 존재하는가"(`has-session`)는 확인하지 않아서,
  `dev` 세션이 tmux 서버에 계속 떠 있어도 창을 닫아 클라이언트가 0개가 되면 다음 호출부터
  매번 새 창을 또 열었다. `has-session`을 마지막 방어선으로 추가해 **세션이 하나도 없을
  때만** 새 창을 열도록 수정. 이에 따라 `_open_tmux_terminal_with`의 반환값도
  0(새로 열림)/2(이미 있어 안 엶)/1(실패) 3종으로 나눠 호출부(`_print_attach_guide`,
  `cmd_attach`)가 "새로 열렸다"는 메시지를 이미-존재 케이스에도 잘못 출력하던 것도 함께 고침.
- **새로고침 시 tmux 탭이 순간적으로 중복 표시되던 레이스 컨디션 수정.**
  `POST /api/tmux/attach`가 "기존 세션 확인 → 없으면 생성"을 원자적으로 하지 않아서,
  새로고침 도중 이전 페이지의 attach 요청이 아직 처리 중일 때 새 페이지가 같은
  tmux 세션에 대해 또 attach를 요청하면 둘 다 "없음"으로 보고 각자 새 PTY를
  만들어버렸다(같은 tmux 세션인데 탭 2개). 다음 새로고침에선 서버 내부 저장소가
  마지막 등록만 남기며 저절로 정상화돼 재현이 간헐적으로만 보였다.
  `server/routes/tmux.py`에 tmux_name 단위 `asyncio.Lock`을 추가해 같은 이름에 대한
  attach 요청을 직렬화(`open-on-mac`의 기존 `_mac_open_locks` 패턴과 동일한 방식).

### Changed
- **표시용 프로젝트명을 `farshell`에서 `FarShell`로 변경(캐멀케이스).** GitHub·YouTube·
  PayPal처럼 두 단어(far+shell) 합성 브랜드명은 각 단어를 대문자로 시작하는 표기가
  관례다. README 제목·HTML `<title>`/로그인 화면·PWA manifest(`name`/`short_name`)·
  TUI(`fsh manage`) 창 제목·데스크톱/푸시 알림 타이틀·TOTP 인증 앱 issuer·
  `package.json`의 `name`(최신 npm은 로컬/비공개 패키지에서 대문자 이름도 install/test를
  그대로 통과시킴을 직접 확인 후 변경) 등 표시 텍스트를 바꿨다.
  **의도적으로 안 바꾼 것** (GitHub 저장소 슬러그 `Brit-juho/farshell`, 로컬 디렉토리
  이름 `~/farshell`) — 살아있는 서버 프로세스·`~/.local/bin/fsh` 심링크가 이 경로를
  직접 참조하고, GitHub 저장소 rename은 외부에 공개된 저장소를 건드리는 일이라 사용자
  확인 후 보류로 결정됨.
  **바꾼 것 중 마이그레이션이 필요했던 것:**
  - **tmux 격리 소켓 기본값**을 `vt`→`fsh`로 변경(`VT_TMUX_SOCKET` 기본값, 4곳:
    `bin/fsh`/`tmux_target.py`/`tmux_runner.py`/`tui/helpers.py`/`voice/config.py`).
    기존에 `-L vt` 소켓에 떠 있던 세션은 새 기본값에서 안 보이게 된다는 걸 알고도
    사용자가 명시적으로 선택함 — 기존 세션은 그대로 살아있고 `tmux -L vt attach`로
    계속 접근 가능하다.
  - **iTerm2 Dynamic Profile**: 파일명 `vt.json`→`fsh.json`, Guid `vt-farshell`→
    `fsh-farshell`로 변경하면서 구 파일을 삭제해 중복 프로필이 안 남게 처리.
  - **Ghostty 자동 attach 마커**: 새 설치는 `# fsh (FarShell) — auto-attach`를 쓰되,
    이미 등록된 사용자 설정의 구 마커(`vt`/`farshell` 변형)도 인식해 중복 등록을
    방지(기존 파일은 소급 수정하지 않음 — 사람이 안 읽는 주석이라 무해).
  - **개인 Notion 훅**(`~/.config/vt/hooks/notion_publish.py`, 레포 밖 개인 설정):
    self-healing 블록 마커를 `VT 접속 URL`→`FarShell 접속 URL`로 바꾸고, 실제
    Notion 페이지의 기존 콜아웃/제목도 같이 이관해 중복 블록이 안 생기게 처리 후
    `fsh tunnel hook`으로 재검증(`갱신` 응답 확인, `생성`이었다면 중복 실패).
  - **부수 발견 버그**: 앞선 vt→fsh 자동 치환 스크립트의 보호 규칙이 `.vt/`(슬래시
    포함)만 걸렀는데 `"$HOME/.vt"`(슬래시 없이 따옴표로 끝남)는 안 걸려서, `bin/fsh`의
    onboarding/voice-target 코드 2곳이 실제 상태 디렉토리(`~/.vt/`) 대신 엉뚱한
    `~/.fsh/`를 만들고 있었다 — 실제 상태 파일(`devices.json` 등)은 여전히 `~/.vt/`를
    보므로 방치했으면 조용히 있으나 마나 한 빈 디렉토리가 됐을 상황. `ARCHITECTURE.md`/
    `DESIGN.md`도 원래 sweep에서 빠져 있던 걸 발견해 함께 정리.
- **Claude Code 전역 스킬을 `/vt`에서 `/fsh`로 변경.** 스킬 디렉터리
  `.claude/skills/vt/` → `.claude/skills/fsh/`(프로젝트 스킬 `vt-start`/`vt-mobile`/
  `vt-voice`도 `fsh-*`로 함께 리네임). 이 과정에서 전역 심링크(`~/.claude/skills/vt`)가
  `voice-terminal` → `farshell` 디렉터리 리네임 이후로 존재하지 않는 경로를 가리키는
  **끊어진 심링크였다는 걸 발견**했다 — `/vt`가 그동안 아예 동작하지 않았던 원인.
  `~/.claude/skills/fsh`로 새로 걸어 고침.
- **CLI 명령어를 `vt`에서 `fsh`로 변경.** `bin/vt`는 이제 `bin/fsh`를 가리키는
  심링크라 `vt`도 그대로 계속 동작한다(하위 호환 — 기존 dotfiles/tmux 키바인딩/
  스크립트가 안 깨짐). 새로 설치하거나 문서를 참고할 땐 `fsh`를 쓰면 된다.
- **`fsh start`(구 `vt start`)가 더 이상 Voice Daemon을 자동으로 켜지 않음(breaking).**
  지금까지는 전체 시작을 실행하면 서버·터널과 함께 음성 핫키까지 항상 켜져서, 음성을
  안 쓰는 사용자도 매번 마이크 리스너가 백그라운드에서 도는 걸 몰랐거나 끌 방법이
  없었다. 이제 기본은 서버+터널만 켜고, 음성까지 원하면 `fsh start --voice`를 쓰거나
  기존처럼 `fsh voice`를 따로 실행한다. 인자 없는 `start`를 스크립트/dotfiles에서
  쓰고 있었다면 음성이 더 이상 자동으로 켜지지 않는다는 점 참고.
- **그리드 카드 라이브 프리뷰의 ANSI→HTML 변환(`ansiToHtml`)을 `frontend/js/ansilex.js`로
  분리.** keyseq.js/difflex.js와 같은 이유 — 이 함수가 그리드 프리뷰의 유일한 XSS
  방어선인데 지금까지 회귀 감지 테스트가 없었다. 프로젝트 최초로 jsdom을
  devDependency로 추가해(`package.json`) theme.js/grid.js/terminal.js에 대한
  DOM 단위 테스트 78종을 새로 붙였다(`frontend/tests/`) — 동작은 그대로다.
- **프로젝트명을 voice-terminal에서 farshell로 변경.** 초기엔 음성 입력이 핵심
  셀링포인트였지만, 인증/기기관리, 코드 뷰어, 포트 대시보드, 프롬프트 큐, Web Push,
  Tailscale SSH 등으로 기능이 늘면서 음성은 여러 접근 경로 중 하나가 됐다 —
  "원격 셸에 닿는다(far + shell)"는 지금의 정체성에 맞게 이름을 바꿨다. GitHub
  저장소도 `Brit-juho/farshell`로 rename(GitHub이 구 URL을 자동 리다이렉트한다).
  `vt` CLI 명령어·설정 키(`~/.vt.env`, `VT_*`)는 하위 호환을 위해 그대로 유지.
  이전에도 "ralphton" → "voice-terminal" 리네이밍이 한 번 있었는데(v1.1.0)
  당시 남아있던 잔여 문자열(PWA manifest, 알림 타이틀 등)도 이번에 함께 정리.

### Fixed
- **로그인 화면에서 Chrome 자동완성 드롭다운이 뜨고, 한/영 전환을 깜빡하면 비밀번호가
  한글로 조합되던 문제.**
  - `#login-pass`에 `readonly` + `onfocus`에서 해제하는 방식을 적용했다. Chrome은
    로그인성 필드에서 `autocomplete="off"`를 종종 무시하고 자동완성 후보 드롭다운을
    띄우는데, 포커스 전까지 `readonly`로 막아두면 Chrome이 애초에 자동완성 대상으로
    인식하지 못한다(포커스 즉시 해제되므로 실제 타이핑에는 영향 없음).
  - 한글 IME가 켜진 채로 입력하면 실제 눌린 물리 키와 다른 완성형 한글이 조합된다.
    두벌식 표준 자판 매핑표로 `compositionend` 시점에 조합된 한글(완성형 음절 +
    조합 안 끝난 홑자모)을 자모로 분해해 원래 눌렀을 영문 키로 역변환한다
    (겹받침·쌍자음 받침·이중모음까지 포함). 조합 중간(`input`)에는 건드리지 않는다 —
    IME 조합 상태 자체가 깨진다. 폼 `submit` 시점에도 한 번 더 안전망으로 변환한다.
  - 서버로 전송되는 값(`payload.token`)에는 영향 없음 — 브라우저 쪽에서만 원래
    입력 의도(영문)로 되돌리는 것이고, 실제 비밀번호 검증은 그대로 서버가 한다.

- **Web Push 가 한 건도 발송되지 않던 문제 (VAPID 키 형식).**
  `pywebpush(vapid_private_key=...)` 에 **PEM 원문 문자열**을 넘기고 있었다.
  pywebpush 는 문자열을 받으면 (1) 파일 경로인지 확인하고 (2) 아니면
  `Vapid.from_string()`(base64 DER 기대)으로 넘긴다. PEM 본문은 둘 다 아니라서
  `Could not deserialize key data ... ASN.1 parsing error` 로 죽었다.
  응답은 `{"sent": 0}` 이고 예외는 warning 으로만 남아 **조용히 실패**했다.
  이제 `Vapid01.from_pem()` 으로 만든 인스턴스를 넘긴다(파싱 결과는 캐시).
  - **단위 테스트가 못 잡은 이유**: 기존 테스트가 `pywebpush.webpush` 를 모킹해서
    실제 서명 경로를 아예 타지 않았다. Android 실기기(Chrome)에서 처음 드러났다.
    모킹 없이 진짜 키로 서명까지 확인하는 테스트 2개를 추가했다.

- **모바일에서 터미널 화면을 위아래로 스크롤할 수 없던 문제.**
  tmux 가 `set -g mouse on`(`config/vt-tmux.conf`)이라 터미널이 마우스 트래킹 모드로
  들어간다(`term.modes.mouseTrackingMode == "drag"`). 그러면 xterm.js 는 포인터 입력을
  뷰포트 스크롤이 아니라 **앱(tmux)으로 넘긴다.** 데스크톱은 휠이 있어서 tmux 가 그걸
  copy-mode 스크롤로 번역해주지만, **터치에는 휠이 없다** → 폰에서 스크롤이 죽었다.
  `terminal.js` 에는 터치 처리가 아예 없었고 keybar 에도 스크롤 키가 없었다.
  - 세로 드래그를 감지해 휠 이벤트를 합성한다(`wireTouchScroll`). 인코딩은 xterm.js 가
    하던 대로 맡기므로 **데스크톱 휠과 경로가 완전히 같다** — tmux copy-mode 진입 → 스크롤.
  - 마우스 트래킹이 꺼진 세션(일반 셸)에서는 보낼 앱이 없으므로 `term.scrollLines()` 로
    xterm 자체 스크롤백을 직접 움직인다.
  - 탭(8px 미만 이동)과 가로 드래그는 가로채지 않는다 — 포커스/키보드와 선택을 살린다.

- **앱 코드(js/css)가 브라우저에 옛 버전으로 캐시되던 문제.**
  `StaticFiles` 가 ETag/Last-Modified 만 보내고 `Cache-Control` 이 없었다. 그러면
  브라우저는 **휴리스틱 캐싱**(Last-Modified 경과 시간의 10%)으로 마음대로 캐시한다 →
  코드를 고치고 새로고침해도 옛 js 가 계속 돈다. 실제로 물렸다: `terminal.js` 를 고쳤는데
  브라우저가 51KB 짜리 구버전을 들고 있었다. `sw.js` 의 network-first 가 평소엔
  가려주지만, SW 가 활성화되기 전이나 SW 가 없는 상황(http 접속 등)에서는 그대로 노출된다.
  `/static/js/`·`/static/css/`·`voice.js` 에 `Cache-Control: no-cache` 를 붙였다
  ("캐시하되 매번 재검증" — ETag 가 같으면 304 라 비용은 거의 없다).
  `vendor/*` 는 immutable 전제라 예외로 뒀다(SWR 캐시 이득 유지).

- **`POST /api/agent/event` 가 모든 요청을 422로 거부하던 문제.**
  `async def agent_event(request):` 처럼 타입 annotation이 없어서 FastAPI가
  `request` 를 **필수 쿼리 파라미터**로 해석했다. 함수 본문 안의
  `from fastapi import Request` 는 시그니처에 아무 영향이 없다.
  그래서 `agent_hook.sh` 가 보내는 pre/post/stop 이벤트가 줄곧 실패했고 —
  훅은 실패해도 조용하다 — 웹 UI의 에이전트 뱃지(`/ws-agent`)가 채워지지 않았다.
  P4 자동 드레인이 이 경로 위에 얹히면서 드러났다.
  회귀 테스트 `server/tests/test_agent_event.py` 추가.

### Added
- **음성 입력 시작 시 타깃 tmux pane을 발화 전에 데스크톱 알림으로 안내.** OS
  포커스가 브라우저·노션 등 다른 앱에 있어도 Voice Daemon은 계속 동작하는데,
  어느 pane으로 명령이 들어갈지 모른 채 말하면 엉뚱한 곳에서 실행될 위험이
  있었다 — 녹음 시작 순간 "🎙 음성 입력 → dev:0.0"(lock된 타깃이면 🔒)을 띄워
  "확인이 사전"이 되도록 했다. `VT_VOICE_TARGET_NOTIFY=off`로 끌 수 있음.
- **비밀번호 로그인에도 OTP와 동일한 재시도 잠금 추가, 잠금 범위는 IP 단위로 축소.**
  기존엔 OTP만 5회 실패 시 10분 잠기고 비밀번호는 무제한 재시도가 가능했다 — 같은
  파일 안에서 자격증명 종류별로 다른 위협모델을 적용하던 비일관성을 없앴다. 동시에
  OTP 잠금이 프로세스 전역 리스트 하나로 추적되던 문제도 함께 고쳤다(한 클라이언트의
  실패한 시도가 다른 모든 클라이언트의 신규 기기 등록까지 막던 가용성 버그) — 이제
  잠금은 클라이언트 IP별로 격리된다.
- **코드 뷰어에 Git stage/commit 추가.** `/api/git/stage`·`/api/git/unstage`·
  `/api/git/commit`. diff를 보다가 커밋하려면 터미널로 돌아가야 했던 "보기 전용"의
  반쪽짜리 가치를 메운다. push·브랜치 조작은 의도적으로 범위 밖 — 코드 뷰어의
  "쓰기 API가 없다"는 방어 전제를 stage/commit만큼만 최소로 깨고, 인증/CSRF는 기존
  전역 미들웨어를 그대로 상속받으며 경로 검증은 diff와 동일한 로직을 재사용한다.
- **Web Push — 앱이 닫혀 있어도 알림 (P5).** ⋯ 메뉴 → "푸시 알림".
  기존 알림(`/ws-notify` → Notification API)은 **PWA 탭이 살아 있어야만** 동작해서,
  폰 화면을 끄면 "Claude가 승인 대기 중"을 놓쳤다. 그 마지막 격차를 메운다.
  - **중복 알림을 막는다.** WS 클라이언트가 하나라도 붙어 있으면 푸시를 보내지 않는다.
    붙은 게 없을 때만(= 앱이 닫혀 있다는 뜻) 로컬 TTS + 푸시로 넘어간다.
  - **성립 조건 2가지.** ① https — 평문 http 에서는 Service Worker 가 등록되지 않아
    기능 전체가 죽는다. ② iOS 는 홈 화면에 PWA 로 추가해야 한다(16.4+). 사파리 탭에서는
    구독이 아예 안 만들어지고 우회 방법이 없어서, UI가 그 이유를 그대로 안내한다.
  - **구독은 origin 에 묶인다.** trycloudflare quick tunnel 은 URL 이 임시라서 터널이
    재시작되면 기존 구독이 전부 무효가 된다. 구독마다 origin 을 저장해 현재 origin 과
    다른 것은 발송에서 제외하고, 푸시 서버가 404/410 을 주면 그 자리에서 삭제한다
    (일시적 오류인 500 에는 지우지 않는다).
  - 알림 본문에 명령·파일 경로·코드를 넣지 않는다 — 잠금화면에 뜨는 내용이다.
    작업 요약을 그대로 싣지 않고 "작업 완료" 수준의 사실만 보낸다.
  - `userVisibleOnly:true` 계약을 지킨다. 페이로드가 비었거나 깨졌어도 반드시 알림을
    하나 띄운다 — 안 띄우면 브라우저가 "조용한 푸시"로 보고 **구독을 폐기한다.**
  - VAPID 키는 `~/.vt/vapid.json`(0600)에 자동 생성. 지우면 기존 구독이 전부 무효가
    되므로 백업 대상이다.
  - 새 엔드포인트: `GET /api/push/{status,key}` · `POST|DELETE /api/push/subscribe` ·
    `POST /api/push/test`. `/api/capabilities` 에 `push` 플래그.
  - 의존성 추가: `pywebpush>=1.14` (requirements-core).
  - 회귀 테스트: `server/tests/test_push.py`(13),
    `server/tests/test_notify_fallback.py`(5), `frontend/tests/sw-push.test.js`(9).

### Changed
- **Service Worker 등록을 `voice.js` → `frontend/js/swreg.js` 로 이동.**
  `voice.js` 는 음성 미설치 환경에서 아예 로드되지 않는다(grid.js가 `/api/capabilities`
  를 보고 결정). 그래서 **PWA 오프라인 캐시도, 알림도 음성 설치 여부에 인질로 잡혀
  있었다.** 항상 로드되는 파일로 옮겨 분리했다. `sw.js` 캐시 키 `vt-static-v6` bump.

- **프롬프트 큐 (P4).** ⋯ 메뉴 → "프롬프트 큐", 또는 `vt queue`.
  에이전트가 작업 중일 때 지시를 쌓아뒀다 순차 투입한다. **음성 모드와 짝이다** —
  지금은 작업 중에 말해도 그냥 씹히는데, 큐가 있으면 걸어가면서 3개를 던져놓고
  순서대로 실행시킬 수 있다.
  - **자동 투입은 Claude Code의 stop 훅에서만 걸린다.** codex/aider/gemini 는 훅이
    없어 `vt queue run` / "지금 실행"이 유일한 경로다. 출력 유휴(idle)로 추측해
    투입하는 방식은 검토했다가 뺐다 — 빌드 로그가 잠깐 끊긴 것과 작업 완료를
    구분할 수 없어서, 남의 입력 중간에 프롬프트를 끼워 넣는 사고가 난다.
    조용히 틀리느니 안 하는 편이 낫다.
  - 투입 전 관문 4개: ① 유예 시간(`VT_QUEUE_GRACE_SEC`, 기본 3초 — 사용자가 곧바로
    직접 타이핑을 시작했을 수 있다) ② safe_mode ③ 타깃 pane 생존 확인
    ④ 한 번에 한 건(연속 투입하면 에이전트가 두 지시를 한 입력으로 붙여 읽는다).
  - **지시를 임의로 버리지 않는다.** safe_mode 차단·타깃 없음·전송 실패는 전부
    큐에 `blocked` 로 남고 이유를 표시한다. 상한(50) 초과도 조용히 버리지 않고
    거부한다 — 넣은 줄 알았는데 없는 것이 최악이다.
  - 동시 쓰기는 flock 으로 직렬화한다. 웹·CLI·음성이 동시에 add 할 수 있는데
    atomic replace 만으로는 read-modify-write 사이에 lost update 가 난다
    (별도 프로세스 4개 × 10건 = 40건 무손실을 테스트로 고정).
  - 타깃 결정은 음성과 같은 규칙을 쓴다. 이를 위해 `voice/tmux_target.py` 의 구현을
    `server/tmux_target.py` 로 옮겼다 — `voice/config.py` 가 pynput 을 import 해서
    **음성 미설치 환경에서는 voice 경유 import 자체가 실패**하기 때문이다.
    기존 경로는 재export 껍데기로 남아 그대로 동작한다.
  - 저장은 `~/.vt/queue.json`(0700 디렉토리 + 0600 파일 + atomic replace).
    파일이 깨져도 서버가 죽지 않고 빈 큐로 시작한다.
  - 새 엔드포인트: `GET|POST /api/queue` · `DELETE /api/queue/{id}`(`all` 지원) ·
    `POST /api/queue/{id}/unblock` · `POST /api/queue/run`.
    CLI: `vt queue [list|add|run|rm|unblock|clear]` (서버 없이도 동작).
  - 회귀 테스트: `server/tests/test_queue.py`(19).

- **포트 대시보드 (P3).** ⋯ 메뉴 → "포트". 맥 앞에 없을 때 "지금 뭐가 떠 있지,
  3000번 죽여줘"가 안 되던 문제를 푼다. 포트·PID·가동시간·CPU·메모리를 보여주고
  원클릭으로 종료한다. Ports.app이 메뉴바에서 하는 일을 원격에서 하는 셈이다.
  - **자기 발밑을 못 파게 막는다.** VT 서버 자신(`VT_PORT`)과
    cloudflared/tailscaled/sshd는 종료 버튼이 아예 없다 — 죽이면 이 화면이 끊긴다.
    다른 사용자의 프로세스도 막는다(sudo는 쓰지 않는다).
  - **PID 재사용 방어.** 조회와 종료 사이에 프로세스가 죽고 다른 프로세스가 같은 PID를
    받으면 엉뚱한 것을 죽인다. 종료 직전 `port→pid`를 캐시 없이 재확인하고 불일치면 409.
  - 종료는 SIGTERM → 3초 대기 → SIGKILL. UI에 어느 신호로 끝났는지 표시한다.
  - `lsof`의 함정 2가지를 처리한다: COMMAND가 9자에서 잘리므로(`ControlCe`,
    `redis-ser`) `+c 0`으로 받고, 같은 프로세스가 IPv4/IPv6로 두 줄 나오므로
    `(port, pid)`로 dedup한다(실측 27줄 → 22행).
  - `expose`는 로컬 서버를 **공개 인터넷**에 연다. 본문에 `confirm:true`가 없으면 428이고,
    `VT_NETWORK_MODE`가 `all`이 아니면 거부한다 — 접근 범위를 tailnet으로 좁혀놓고
    여기서 다시 뚫으면 의미가 없다.
  - lsof/ps/종료 대기는 전부 `asyncio.to_thread`로 offload(실측 fresh 130ms,
    캐시 히트 2.6ms). 동기로 부르면 그동안 터미널 WS가 멈춘다.
  - 새 엔드포인트: `GET /api/ports` · `DELETE /api/ports/{port}` ·
    `POST|DELETE /api/ports/{port}/expose`. `/api/capabilities`에 `ports` 플래그
    (lsof 없으면 프론트가 `.needs-ports` 진입점을 숨긴다).
  - 회귀 테스트: `server/tests/test_portscan.py`(12).

- **코드 뷰어 / diff 패널 (P2).** ⋯ 메뉴 → "코드 뷰어". CLI만으로 원격 개발할 때
  코드를 눈으로 확인할 수 없던 문제를 푼다. 파일 트리 탐색, 문법 하이라이팅,
  `git diff` 렌더링을 웹 UI 안에서 처리한다 — 맥 앞이든 폰이든 같은 화면.
  - **읽기 전용이다.** 쓰기 엔드포인트를 의도적으로 만들지 않았다. 수정은 기존대로
    터미널/에이전트가 한다. 터널이 뚫려도 유출 위험만 있고 변조 위험은 없다.
  - 경로 판정은 `server/fsguard.py` 한 곳에 모았다. 방어는 3중:
    ① 루트 확정(`VT_BROWSE_ROOTS`, 기본 `~/GitHub`) — 기본값을 `$HOME`으로 두면
    `~/.ssh`·`~/.aws`가 그대로 사정권에 들어오므로 절대 그렇게 하지 않는다.
    ② `Path.resolve()` + `is_relative_to` — `startswith`는 쓰지 않는다(형제 디렉토리
    `<root>-evil/`이 통과한다. `/api/download`가 예전에 같은 방식으로 뚫렸다).
    `resolve()`가 심링크를 펼치므로 루트 안에서 밖을 가리키는 링크도 함께 걸린다.
    ③ 거부 목록 — 루트 안이어도 `.env*`/`*.pem`/`id_rsa`/`.ssh/`/`.aws/` 등은 거부하고,
    마지막 파일명만이 아니라 경로의 **모든 구성요소**를 검사한다(`x/.ssh/config`).
  - 512KB 초과 파일은 앞부분만 보내고 `truncated:true`로 알린다(묵시적 절단 금지).
    바이너리는 선두 8KB의 NUL로 판정해 내용을 아예 싣지 않는다.
  - `lsof`/`git`/파일 읽기 같은 blocking I/O는 전부 `asyncio.to_thread`로 offload한다 —
    동기 호출 하나가 터미널 WS 전체를 멈춘다(`preview.py:91-93`의 교훈).
  - 새 엔드포인트: `GET /api/fs/roots` · `/api/fs/tree` · `/api/fs/file` ·
    `/api/git/status` · `/api/git/diff`. `/api/capabilities`에 `fs` 플래그 추가 —
    루트가 없으면 프론트가 `.needs-fs` 진입점을 숨긴다.
  - 프론트: `frontend/js/viewer.js`(패널) + `frontend/js/difflex.js`(unified diff 파싱
    순수 로직, `node --test` 대상). 하이라이터는 highlight.js v11.11.1 common 번들을
    vendor로 자체 호스팅(36개 언어). **테마 CSS는 쓰지 않는다** — 색을 스킨 토큰으로
    직접 매핑해야 라이트 스킨(notepad)에서 대비가 무너지지 않는다.
  - 회귀 테스트: `server/tests/test_fsguard.py`(14), `frontend/tests/difflex.test.js`(12).
  - `sw.js` 캐시 키 `vt-static-v5`로 bump (vendor는 SWR 캐시라 필수).

- **코드 뷰어 IDE화 — 표시 모드(sheet/dock/full) + 계층 트리 + 리사이저.**
  CLI만으로 원격 개발할 때 코드 뷰어가 전체화면 모달 하나뿐이라 터미널과 동시에 쓸 수
  없고, 트리도 매번 통째로 갈아끼우는 평면 목록이라 가독성이 떨어졌다.
  - 표시 모드 3종: sheet(폰 기본) / dock(우측 도킹, 배경 `pointer-events:none`으로 터미널
    클릭 통과) / full(전체화면). `localStorage`에 저장해 다음 접속 시 복원.
    상단바 토글 버튼 + `Ctrl+Shift+E` 단축키.
  - 도킹 폭 리사이저 — 드래그 중엔 CSS 변수만 갱신하고 `pointerup` 시 한 번만
    `fitAndResize`(xterm 문자 아틀라스 재생성 비용 때문에 매 프레임 `fit()` 금지).
  - 트리를 계층형으로 재작성 — 펼친 디렉토리는 그 행 뒤에 자식 행을 삽입하고 DOM에
    남겨둔 채 접었다 편다(재요청 없음). dock/full은 좌측 트리 + 우측 코드 2단 분할,
    sheet는 기존처럼 트리↔코드 전환.
  - 파일/diff 렌더링을 문자열 조립(`out+=`)에서 DOM 조립(`createElement`/`textContent`)
    으로 전환 — `innerHTML`은 `hljs.highlight()` 결과에만 남긴다.
  - 패널이 X/배경클릭/Esc로 닫힐 때도 정리 콜백이 빠짐없이 돌도록 `panel.js` 보강.

- **코드 뷰어 상위 탐색 — `~/GitHub` 밖(홈까지)으로도 이동 가능.**
  지금까지는 `VT_BROWSE_ROOTS`(기본 `~/GitHub`) 밖 경로가 전부 403이라 트리에서 위로
  올라갈 방법이 없었다. 보안 경계(`get_roots`)와 UI 시작점(`get_start_roots`)을 분리해
  기본 시작 화면은 `~/GitHub` 그대로 두고, 경계만 홈 전체로 넓혔다.
  - `fsguard`: `VT_BROWSE_ROOTS` 미설정 시 경계=홈, 시작점=`~/GitHub`. 사용자가
    `VT_BROWSE_ROOTS`를 직접 설정했으면 그 경계를 그대로 쓴다(자동으로 안 넓힘).
    `.ssh`/`.aws` 등 거부 목록은 경계와 무관하게 계속 차단.
  - `/api/fs/roots`는 시작점을 반환하도록 변경. 트리 최상단에 ".." 행 추가 — 클릭하면
    root를 부모로 재설정. 서버가 경계 밖이라고 거부하면 토스트만 띄우고 상태는 유지.
  - 회귀 테스트 4개 추가: 기본 경계=홈, 기본 시작점≠홈, 경계가 넓어져도 시크릿은 계속
    거부, 커스텀 `VT_BROWSE_ROOTS`는 자동으로 안 넓어짐.

- **라이브 프리뷰 그리드 뷰 개선 — 에이전트 배지·반응형·여백.**
  카드에 에이전트 배지(🟣Claude 등)와 작업중/완료 강조를 추가했다. Claude Code 훅은
  tmux pane을 직접 알려주지 않아 hook payload의 `cwd`를 `/api/tmux/sessions`의
  `pane_current_path`와 매칭해 카드를 특정한다(`server/agent_status.py` — stop 이벤트가
  상태를 지우기 직전에 `cwd`만은 돌려주도록 수정). 같은 디렉토리를 공유하는 세션이
  여럿이면 `cwd`가 유일하지 않은데, 이때는 아무 카드나 강조하는 대신 **아무 것도 강조하지
  않는다**(틀린 카드를 확신 있게 켜는 것보다 안전). 이미 웹 탭으로 열려 있는 세션은 왼쪽
  테두리로 구분(`web_session_id`) — 클릭 결과(전환 vs attach)를 미리 예측할 수 있다.
  - 반응형은 화면 폭과 무관하게 항상 최대 2열로 고정하고 카드 자체 폭만 넓어지게 했다.
    그 과정에서 실제로 재현한 버그 3개를 고쳤다: `auto-fill`이 빈 트랙까지 공간을 차지해
    세션이 적으면 카드가 좁게 몰리던 것(`auto-fit`으로 교체), `auto-fit` + `%`(`max()`)
    조합이 크롬에서 트랙을 엉뚱한 값으로 계산하던 것(px 고정값으로 교체), grid item의
    암묵적 `min-width:auto`가 프리뷰의 안 끊기는 긴 줄 때문에 트랙을 밀어내던 것.

### Changed (internal)
- **코드뷰어/포트/큐 패널 공용 뼈대 추출.** viewer/ports/queue 세 패널이 복붙해서 갖고
  있던 fetch 래퍼(`_api`/`_ptApi`/`_qApi`)와 backdrop 생성·닫기·Esc·자가정리 폴링을
  `vtapi.js`(`vtFetch`/`vtEsc`)와 `panel.js`(`openPanel`/`closePanel`/`setPanelPoll`)로
  통합했다. `ports.js`/`queue.js`가 서버 에러 메시지를 이스케이프 없이 `innerHTML`에
  넣던 것도 `viewer.js`와 동일한 규칙(`textContent` 경유 이스케이프)으로 맞췄다.

## [1.7.0] — 2026-08-04

### Security
- **기기 화이트리스트 + OTP 관문 (`vt otp`, `vt device`).** 로그인은 계속 비밀번호로 하되,
  "처음 보는 기기"를 등록할 때만 TOTP 6자리를 요구한다. 등록된 기기는 `vt_device`
  장기 쿠키(90일)를 갖고 이후 비밀번호만으로 통과한다 — IP가 아니라 기기 단위로 신뢰하므로
  폰이 LTE↔wifi를 오가도 재인증이 필요 없다.
  - **`vt otp setup` 전까지 OTP는 완전 비활성**이고 기기 등록만 조용히 쌓인다. 그래서 나중에
    연동해도 쓰던 맥/폰은 이미 목록에 있어 잠기지 않는다(연동 시점부터 '새' 기기에만 적용).
  - TOTP는 외부 의존성 없이 stdlib(`hmac`+`struct`)로 구현. ±1 스텝 허용 + **마지막 성공
    카운터를 저장해 같은 코드 재사용을 거부**(어깨너머로 본 코드 리플레이 차단),
    5회 실패 시 10분 잠금(6자리는 무제한 시도면 실제로 뚫린다).
  - 저장은 `~/.vt/devices.json`(0600)에 **sha256 해시만** — 파일이 새도 쿠키를 만들 수 없다.
  - 세션 쿠키를 `v2.<exp>.<device>.<hmac>`로 확장. `vt device revoke <id>`로 기기를 폐기하면
    그 기기의 세션까지 즉시 무효가 된다(별도 세션 저장소 없이 얻는 revocation). v1 쿠키는 호환 유지.
- **QR/URL의 상시 토큰을 1회용 등록 티켓으로 교체.** `vt mobile`/`vt handoff`가 `?token=`
  대신 5분짜리 `?ticket=`을 싣는다. QR을 띄우는 시점에 맥 물리 접근이 이미 증명되므로
  스캔을 기기 등록 승인으로 본다. 상시 토큰을 URL에 박던 방식은 그 값이 서버 access log,
  브라우저 히스토리, QR 이미지에 영구히 남아 사실상 만능키가 됐다.
- **access log 자격증명 마스킹.** uvicorn access log가 요청 라인을 그대로 남겨
  `?token=...`이 `/tmp/vt-server.log`에 평문으로 쌓이고 있었다(실제 유출 확인). 포맷 인자
  단위로 `token`/`ticket`/`otp` 값을 `***`로 치환 — 기동 방식과 무관하게 항상 적용된다.
- **크로스 사이트 접근 차단 (`OriginGuardMiddleware`).** Origin이 자기 자신이 아니면
  HTTP·WebSocket 모두 403. 비밀번호나 OTP로는 막을 수 없는 유일한 경로다 — 사용자가 아무
  웹사이트나 방문하면 그 페이지의 JS가 localhost:7777(주소가 뻔하다)로 붙어 명령을 실행할 수
  있고, 브라우저에 세션 쿠키가 있으면 인증은 그대로 통과한다. WS는 CORS가 적용되지 않아
  별도 검사가 필수. 비브라우저 클라이언트(curl·clipboard_daemon·훅)는 Origin이 없어 통과.
- **CORS 와일드카드 제거.** `allow_origins=["*"]`라 임의 사이트가 응답 본문까지 읽을 수
  있었다. 프론트엔드는 동일 출처라 CORS가 애초에 불필요 — `VT_ALLOWED_ORIGINS` 옵트인으로 전환.
- **`VT_NETWORK_MODE`를 실제 bind 주소에 반영.** `resolve_bind_host()`가 있는데도 기동은
  무조건 `--host 0.0.0.0`이라, localhost 모드로 설정해도 포트 자체는 모든 인터페이스(카페
  wifi 포함)에 열려 있었고 미들웨어 403만이 방어선이었다.
- **세션 쿠키 `Secure` 플래그 수정.** `request.url.scheme`만 봐서, cloudflared가 TLS를
  종단하는 원격 접속에서는 Secure가 **한 번도** 붙지 않았다. `X-Forwarded-Proto`를 함께 본다
  (이 헤더로는 쿠키를 더 엄격하게 만들 수만 있고 약화시킬 수는 없다).
- **업로드/다운로드 하드닝.** 업로드는 전체를 메모리에 올리던 것(`await file.read()`)을 청크
  스트리밍 + 상한(`VT_MAX_UPLOAD_MB`, 기본 200MB)으로 바꾸고, `/tmp/vt-uploads`를 0700으로
  생성한다(기본 퍼미션이라 같은 머신의 다른 계정이 읽을 수 있었다). 다운로드 경로 검사는
  문자열 `startswith` → `is_relative_to` — 예전엔 `/tmp/vt-uploads-evil/…` 같은 형제
  디렉토리가 통과했다(`/tmp`는 누구나 디렉토리를 만들 수 있다).
- **grid view 세션 이름 이스케이프.** tmux 세션 이름을 `innerHTML`에 보간하던 것을
  `textContent`로 변경.

### Added
- **터널 좀비 재연결 자동 감지·복구 (`server/tunnel_watchdog.py`, `vt tunnel restart` / `watchdog`).**
  cloudflared는 로컬 프로세스가 살아있어도(`kill -0` 성공) Cloudflare 엣지와의 QUIC
  컨트롤 스트림만 끊긴 채 재연결(`control stream encountered a failure`)을 무한 반복하는
  좀비 상태에 빠질 수 있었다. 이 상태에선 정적 파일은 어쩌다 200이 오고 `/api/*`는 503이
  나서 "화면은 뜨는데 기능은 안 되는" 증상으로만 드러나, `vt status`(PID 생존만 확인)로는
  못 잡았다. 실제로 5일째 재시작 없이 떠 있던 터널이 2.5일 동안 7,950회 재연결 실패를
  반복한 사례로 확인됨.
  - `vt start`/`voice`/`mobile`이 터널을 띄울 때 `tunnel_watchdog.py`를 함께 기동. 20초
    간격으로 `/tmp/cloudflared.log`를 증분 추적해 최근 90초 안에 재연결 실패가 4회 이상
    몰리면 좀비로 판단하고 자동 재시작(쿨다운 120초, 폭주 방지).
  - `vt tunnel restart` — `_is_running`이 못 잡는 좀비 PID를 무조건 죽이고 새 터널을
    강제로 띄운 뒤 URL 변경 훅을 재실행(수동 호출도 가능).
  - `vt tunnel watchdog` — 워치독 상태 확인/수동 기동. `vt status`에 "터널 워치독" 표시,
    `vt stop`에서 함께 정리.
- **추가 포트 터널 (`vt tunnel expose <port> [라벨]` / `unexpose` / `list`).**
  Cloudflare quick tunnel은 호스트명↔포트가 1:1이라 `https://<터널>/localhost:3000`처럼
  경로로 포트를 바꿔치기할 수 없다(그 경로는 VT 서버로 그대로 전달돼 404). 다른 로컬 앱을
  원격에 열려면 터널을 하나 더 띄우는 게 유일한 방법이므로, 그걸 vt가 관리한다:
  - 포트별 PID 파일(`/tmp/vt-pids/tunnel-<port>.pid`)과 레지스트리(`tunnels.tsv`)로 추적,
    `vt stop`에서 함께 정리. `vt status` / `vt tunnel list`에 표시.
  - VT_PORT 중복·비숫자·범위 밖 포트는 거부. 이미 노출된 포트는 재실행 없이 기존 URL 반환.
- **터널 URL 변경 훅 (`VT_TUNNEL_HOOK`, `vt tunnel hook`, `vt help tunnel-hook`).**
  익명 터널은 재시작마다 URL이 바뀌어 매번 어딘가로 옮겨 적어야 했다. 그 "어딘가"는
  사람마다 다르므로(개인 Notion / Slack DM / ntfy / 텔레그램 / 파일) **vt는 특정 서비스를
  알지 않는다.** URL이 바뀔 때 사용자가 지정한 명령을 한 번 부를 뿐이다:
  - stdin으로 `라벨<TAB>URL` 줄들, env로 `VT_TUNNEL_EVENT`(start|expose|unexpose|manual)와
    `VT_TUNNEL_MAIN_URL`을 전달.
  - 훅이 실패해도 경고만 찍고 터널은 정상 동작. 미설정이면 아무 일도 일어나지 않는다.
  - `vt tunnel hook`으로 전달될 내용을 확인하고 즉시 시험 실행 가능.
  - `docs/help/tunnel-hook.md`에 파일/ntfy/Slack/텔레그램/Notion 예시와 주의사항을
    **권장사항**으로 정리. 특정 서비스용 스크립트는 리포에 넣지 않는다 — 토큰과 페이지
    구조는 개인 설정이라 `~/.vt.env`와 리포 밖(`~/.config/vt/hooks/` 등)에 두는 게 맞다.

### Fixed
- `vt status` / `_start_tunnel`이 `pgrep -f 'cloudflared.*tunnel'`로 **모든** cloudflared를
  세던 문제. 추가 포트 터널이 떠 있으면 메인 터널이 죽었어도 "실행 중"으로 오판하고,
  PID 여러 개가 줄바꿈째 출력돼 status 표가 깨졌다. 명명 터널(`tunnel run`) 또는
  `--url http://localhost:$VT_PORT`만 세도록 좁힘(`_main_tunnel_pids`).
- `~/.vt.env`에 쓰는 값을 셸 이스케이프하지 않던 문제(`_env_quote`). 공백·괄호가 든 값
  (예: 라벨 `터미널 (VT)`)을 쓰면 다음 실행부터 `source`가 syntax error를 냈다.
  `vt tunnel setup`의 터널명/호스트명에 적용.
- **설정 우선순위가 문서와 정반대였던 문제.** `config/vt.defaults.env`는
  `환경변수 > ~/.vt.env > defaults`라고 명시하는데, `source`는 무조건 덮어쓰므로
  실제로는 `~/.vt.env`가 항상 이겼다. `VT_PORT=9999 vt start` 같은 일회성 오버라이드가
  전부 조용히 무시됐다. 호출 시점의 `VT_*`를 `${!VT_@}`+`declare -p`로 떠 뒀다가 복원.
- `VT_PYTHON` 등 '기본값으로 계산된' 설정이 export되지 않아 부모(vt)와 자식(서버·데몬·훅)이
  서로 다른 설정을 보던 문제. `VT_PYTHON VT_PORT VT_TMUX_SOCKET VT_CONFIG VT_DIR`을 한곳에서 export.

### Changed
- **`~/.vt.env` 읽기·쓰기를 단일 구현으로 수렴 (`lib/vt_env.sh` + `server/vt_env.py` 신규).**
  위 버그 3개는 각각의 실수가 아니라 **이 파일에 주인이 없던 것**이 원인이었다.
  writer 5개(`_hotkey_set_env`는 큰따옴표, `_set_env_single`은 홑따옴표, `_env_quote`+수동
  grep 2곳, `install.sh` heredoc)와 reader 3개(bash `source`, `voice/config.py`,
  `clipboard_daemon.py` — 후자는 주석에 "동일한 최소 파서를 중복 구현"이라 명시)가
  각자 다른 규칙으로 같은 파일을 다뤘다. 실제로 셋이 다른 값을 읽었다:
  `VT_H="scrypt$16384$8$1$abc"` → bash `scrypt6384` / Python `scrypt$16384$8$1$abc`.
  이 해시로는 **로그인이 실패한다**(검증 완료).
  - `lib/vt_env.sh`가 형식을 정의하고 `vt_env_set/unset/get/quote/lint`를 제공.
    bin/vt의 모든 쓰기가 여기로 통일됐다.
  - `server/vt_env.py`가 `shlex(posix)`로 같은 규칙을 구현. Python 파서 2개가 이걸 쓴다.
  - `server/tests/test_vt_env.py`가 **bash writer → bash source → Python 파서** 3자 일치를
    까다로운 값 14종(`$`가 든 해시, 홑따옴표, 공백·괄호, 백틱, `$( )`, 유니코드 등)으로 검증.
    bin/vt는 그동안 테스트가 0개였고, 위 버그들이 하나도 안 걸린 이유가 그것이다.
- **`~/.vt.env`를 더 이상 `source`하지 않는다 — 설정 파일은 데이터이지 코드가 아니다.**
  `lib/vt_env.sh`의 `vt_env_load`(파서)가 대신한다. 값 표기는 `'literal'`(확장 없음) /
  `"expanded"`·bare(`${VAR}` 확장)이고, 명령 치환·백틱·산술 등 실행 구문은 형식에서 제외된다.
  - `${VAR}` 확장을 `server/vt_env.py`에도 구현했다. 그전엔 bash만 확장해서,
    `install.sh`가 만드는 `VT_PYTHON=${VT_DIR}/.venv/bin/python`을 bash는
    `/opt/vt/.venv/bin/python`으로, Python은 리터럴 `${VT_DIR}/...`로 읽었다
    (Python 쪽 소비자가 없어 표면화되지 않았을 뿐이다).
  - 우선순위 `환경변수 > ~/.vt.env > defaults`가 snapshot/restore 꼼수 없이
    구조적으로 성립한다. 동적인 값은 셸 rc의 `export`로 — 그쪽이 원래 맞는 자리다.
  - `vt_env_lint`가 ① 파싱 불가 ② 실행 구문 ③ **정의되지 않은 변수 참조**(값이 조용히
    사라지는 경우)를 행번호로 지목한다. 의도한 확장(`${VT_DIR}`)은 통과시킨다.

### Security
- **`~/.vt.env` 파일 권한이 시크릿 파일인데 보장되지 않던 문제.** 이 파일에는
  `VT_AUTH_TOKEN`·`VT_AUTH_PASSWORD_HASH`·`VT_AUTH_SESSION_KEY`가 들어간다.
  세션 서명키가 유출되면 쿠키를 위조해 **인증을 우회**할 수 있다.
  - `install.sh`가 umask 기본(0644)으로 만들고 있었다 → 0600으로 생성, 기존 파일도 교정.
  - 쓰기 함수가 임시 파일을 0644로 만들어 `mv` → **0600이던 파일이 매번 0644로 강등**됐다
    (`vt password` 실행 시 재현 확인). 이제 임시 파일도 umask 077로 만들고 0600을 강제.
  - `vt doctor`가 권한과 형식을 점검한다.
- **설정 파일을 통한 임의 코드 실행 경로를 제거**했다(위 `source` 폐지). 파일이 0600에
  본인 소유라 한계 위험 자체는 낮았지만, 이제 bash와 Python이 정의상 같은 능력을 가지며
  앞으로 외부 입력이 설정에 기록되더라도 실행으로 이어지지 않는다.
- 레거시 라인 하나(`"...$8..."`)가 `set -u`에 걸려 **`vt` 전체가 죽고 `vt doctor`조차
  뜨지 않던** 문제 — 진단 자체가 불가능했다. 파서로 바뀌면서 구조적으로 사라졌다.

## [1.6.0] — 2026-07-12

### Added
- **웹 로그인 비밀번호 — 해시 저장 + 서명 세션 쿠키 (`server/auth.py` 신규, `vt password`).**
  기존엔 `VT_TOKEN` 고정 토큰 하나를 URL/QR로 실어 보내는 방식뿐이라, 타 기기에서
  접속하려면 토큰을 URL에 노출해야 했다. 이제 사람은 **비밀번호 입력 화면**으로 로그인한다:
  - `vt password`로 설정 → 원문은 저장하지 않고 **scrypt 해시**(`VT_PASSWORD_HASH`)만 기록.
    파일이 유출돼도 단방향 해시라 원문 복원 불가.
  - 로그인 성공 시 쿠키에는 비밀번호가 아니라 `v1.<만료>.<HMAC>` 형식의 **서명된 세션표**를
    싣는다(`VT_SECRET_KEY`로 서명, 24h 만료, 위조 불가). 서명키는 `vt password`가 자동 생성.
  - 기계용 `VT_TOKEN`(clipboard_daemon·tui·hook·QR)은 그대로 병존 — 데몬은 Bearer 토큰으로
    계속 인증, 하위 호환 유지. 판정은 `auth.check_request`/`check_credential`로 일원화.
  - `frontend/index.html`에 로그인 게이트 추가: 미인증(`/api/capabilities` 401) 시 🔒 비밀번호
    입력창 표시 → `POST /api/auth` 성공 시 쿠키 발급 후 새로고침. `VT_TOKEN`만 있고 비밀번호가
    없으면 QR/URL 흐름도 그대로 동작(하위 호환).
  - WebSocket 인증(`_ws_auth`)도 동일 로직으로 갱신 → tmux preview·agents·workspace WS 전부 커버.
  - 새 의존성 없음(Python 표준 `hashlib.scrypt`/`hmac`/`secrets`만 사용).
  검증: 미인증 401 / 틀린 비번 401 / 맞는 비번 200+서명쿠키 / 위조쿠키 401 / 기계토큰 Bearer·query
  200 / WS 쿠키없음 거부·유효쿠키 통과 / 기존 테스트 24 passed.

### Fixed
- **`bin/vt`가 `~/.vt.env`를 export하지 않아 서버에 `VT_TOKEN`이 전달되지 않던 문제.**
  `source`만 하고 export/`set -a`가 없어, `_start_server`의 자식 uvicorn이 `VT_TOKEN` 등
  `os.environ` 값을 상속받지 못했다. 즉 `vt start`로 켜면 토큰을 설정해도 인증이 조용히
  꺼졌다. 설정 파일 로드를 `set -a`로 감싸 자식 프로세스가 상속받도록 수정.
  검증: 수정 전 자식 python이 `VT_TOKEN`을 빈 값으로 봄 → 수정 후 정상 상속 확인.

---

## [1.5.1] — 2026-07-08

### Fixed
- **세션 종료(kill)가 항상 실패 — `kill-session` 호출 누락 (`server/routes/tmux.py`).**
  `DELETE /api/tmux/kill/{name}` 핸들러에서 실제 `tmux kill-session`을 실행하는 줄이 빠진 채
  정의되지 않은 `rc`를 참조해 `NameError → 500`이 났고, tmux 세션이 전혀 종료되지 않아
  죽어야 할 세션이 계속 남았다(메모리 낭비). `kill-session` 호출을 복원.
  검증: 새 세션→잠자기(detach, 세션 유지)→깨우기(attach, 내용 보존)→종료(kill, `{"ok":true}`)
  전 과정이 잔여 프로세스·세션 0으로 통과.
- **★ 죽은 세션이 목록에 남아 메모리 누적 — `detach-on-destroy off` 좀비 세션
  (`server/pty_manager.py`, `server/routes/pty.py`).** tmux 옵션이 `detach-on-destroy off`면
  세션을 kill해도 web의 `tmux attach` 클라이언트가 **종료되지 않고 다른 세션으로 전환**되어
  살아남는다. PTY가 EOF되지 않으므로 죽은 tmux를 가리키는 web 세션이 `pty_mgr.sessions`에
  계속 남아, `/api/sessions`가 죽은 세션까지 반환하고(클라이언트가 죽은/중복 터미널을 생성),
  PTY·scrollback·attach 프로세스가 쌓여 메모리가 누적됐다. tmux 세션을 만들고 죽일수록 좀비가
  증가. → (1) 읽기 루프가 EOF로 끝나면 세션을 `pty_mgr.sessions`에서 확실히 제거. (2)
  `list_sessions`가 tmux-backed 세션마다 `tmux_runner.has_session()`으로 실제 존재를 검증해
  죽은 세션을 그 자리에서 destroy(attach 프로세스까지 종료)하고 **살아있는 것만 반환**한다.
  검증: `zt` 생성→attach→kill 후 attach 프로세스가 살아남다가(좀비) `/api/sessions` 1회
  호출로 프로세스 종료 + 목록에서 제거됨.
- **★ 입력/사용 중 메모리 지속 증가 — 리사이즈마다 TUI 전체 재도색 + screenReaderMode 증폭
  (`frontend/js/terminal.js`).** 라이브 세션 1개를 정상적으로 쓰는데도 입력할 때마다 Chrome
  메모리가 계속 늘던 문제. 두 원인이 겹쳤다.
  - `fitAndResize`(fb827a6의 "라인 깨짐/정렬" 수정)가 resize·focus·탭전환마다 **크기 변화가
    없어도** PTY에 resize를 보냈다. PTY는 SIGWINCH를 받아 Claude 같은 TUI가 **화면 전체를
    다시 그린다**(대량 출력). 모바일은 키보드가 뜰 때 `visualViewport` resize가 연속으로 쏟아져
    입력 중 재도색 폭탄이 됐다.
  - xterm `screenReaderMode: true`가 매 write마다 접근성 hidden DOM/live-region을 유지하는데,
    이 버퍼가 **총 출력량에 비례**해 커진다. CDP 실측: 동일 75,000줄 출력에 힙 증가가
    **off +1.6MB vs on +13.6MB (~8.4배)**.
  - 수정 ①: `sendResize`가 cols/rows가 실제로 바뀐 경우에만 전송(무변경 가드) — 실측상
    동일크기 resize 40회 → PTY 전송 0건. ②: resize 핸들러 120ms 디바운스로 키보드 thrash 흡수.
    ③: `screenReaderMode`를 기본 off(opt-in)로 — 스크린리더 사용자는
    `localStorage.setItem('vt-a11y','1')` 후 새로고침으로 켠다.
- **★ 로드 즉시 메모리 폭증 — 유령(phantom) 세션 대량 생성 (`server/routes/tmux.py`).**
  `POST /api/tmux/attach`가 **tmux 세션 존재 여부를 확인하지 않고** 무조건 PTY
  (`tmux attach-session -t <name>`)를 만들고 유효한 web 세션 id를 반환했다. 존재하지 않는
  이름이면 `tmux attach`가 즉시 실패하지만 그 전에 유령 세션이 이미 등록돼 `/api/sessions`에
  남았다. `restoreWorkspace`가 localStorage에 쌓인 **stale 탭마다** 이 attach를 호출하므로,
  페이지를 열면 유령 tmux 이름 개수만큼 **세션 + xterm 터미널(screenReaderMode) + WebSocket**이
  무더기로 생성돼 메모리가 폭증했다("세션이 없는데 접속하자마자 폭발").
  - 재현(Playwright): 유령 5 + 실제 1 탭으로 로드 시 **터미널 WS 6개·서버 세션 6개** 생성
    → 수정 후 **WS 1개·세션 1개** (유령은 404로 스킵). 유령 세션은 서버에도 누적되지 않는다.
  - 수정: `_attach_tmux`가 PTY를 만들기 전에 `tmux_runner.has_session()`으로 존재를 확인하고,
    없으면 `404 {"error":"tmux session not found"}`를 반환해 복원 루틴이 깔끔히 건너뛰게 한다.
    (클라이언트의 4004 재연결-중단 수정과 함께 스톰·폭증을 이중으로 차단.)

- **웹 클라이언트 메모리 폭증 / 무한 재연결 스톰 (회귀 fb827a6).** 접속 시 Chrome 메모리가
  계속 불어나 결국 탭이 멈추던 문제. 1.5.0의 네트워크 커밋(fb827a6)에서 WebSocket 재연결
  상한(`retries>=15`, notify는 20)을 없애 무한 재시도로 바꾸면서, `onopen`에서 백오프
  카운터를 **즉시 0으로 리셋**하는 로직을 그대로 남겨둔 것이 원인.
  - 서버는 세션이 없으면 `ws.accept()` **직후** code 4004로 닫는다(half-open flap). 이때
    `onopen`이 먼저 발화해 카운터가 0으로 리셋되므로 지수 백오프가 절대 자라지 못하고
    **2초마다 영구 재연결**. 매 사이클 소켓 생성 + scrollback(최대 256KB) 재주입 +
    접근성 DOM 재도색이 누적돼 메모리가 폭증했다. (서버 재시작·터널 flap·죽은 세션 탭 복원 시 발생)
  - 수정 ①: `4001`(인증 실패)/`4004`(세션 없음)처럼 재시도해도 결과가 같은 코드는 재연결하지
    않고 중단하고 사용자에게 안내한다. `frontend/js/terminal.js`, `frontend/voice.js`.
  - 수정 ②: 연결이 **3초 이상 안정적으로 유지된 뒤에만** 백오프 카운터를 리셋 —
    accept 직후 닫히는 flap에서도 지수 백오프(최대 30s)가 정상적으로 자란다.
    terminal / notify(voice.js) / agent(grid.js) WS 모두 동일 적용.
- **그리드 프리뷰 WebSocket keepalive 인터벌 누수 (`grid.js`).** 닫힌 소켓에 `send()`는 예외를
  던지지 않아(스펙: CLOSING/CLOSED 무음 폐기) `catch` 기반 정리가 동작하지 않았다. 프리뷰
  소켓이 닫힐 때마다 30초 인터벌이 죽은 소켓을 붙잡은 채 영구히 남았다 → `onclose`에서 명시적
  `clearInterval` + 매 tick `readyState` 방어.
- 탭 닫기(`removeSession`) 시 대기 중인 재연결 타이머를 취소해 지연 후 깨어나는 죽은 타이머 제거.
- **알림 권한 수락 후 알림 채널이 깨지던 문제 (`voice.js`).** 모바일 브라우저(Android Chrome 등)는
  `new Notification()` 생성자를 금지(`TypeError: Illegal constructor`)하고 SW의
  `showNotification()`만 허용한다. 권한이 `granted`가 되면 `showNotification`의 생성자 경로가
  활성화되는데, 여기서 던진 예외가 `notifyWs.onmessage`의 try/catch 부재로 새어나가 첫
  `task_complete`부터 notify 처리가 죽었다("권한 수락하면 멈춤").
  - `ServiceWorkerRegistration.showNotification()`을 우선 사용하고 `new Notification`은 폴백으로만,
    전 경로를 try/catch로 감쌌다. `onmessage` 전체도 try/catch로 방어(잘못된 JSON 등 포함).
  - `summary`가 없을 때 `summary.length` 접근으로 던지던 것도 정규화로 방어.
  - `sw.js`에 `notificationclick` 핸들러 추가 — 알림 클릭 시 열린 앱 탭 포커스/새 창.

---

## [1.5.0] — 2026-07-07

> ℹ️ **별도 git 태그 없음.** `[1.5.0]`·`[1.5.1]` 두 절이 같은 커밋(`b9f711b`)에서
> 함께 작성됐고 그 시점 `VERSION`은 이미 1.5.1이었다. 소급 태깅(2026-09-08)에서
> v1.5.1만 달았다.

D9: Tailscale + SSH 원격 접속. 회사망처럼 화면 원격(크롬 원격 데스크톱/TeamViewer/RDP/VNC)이
막힌 환경에서도 Tailscale은 대개 통과하므로, 터미널만 필요하면 화면 원격 없이 Tailscale+SSH로
tmux 세션에 직접 붙을 수 있게 지원.

### Added
- `vt ssh [session] [--user <name>] [--add-key "<pubkey>"]` — 이 머신의 Tailscale IP/MagicDNS
  호스트명을 조회해 다른 기기에서 그대로 실행할 SSH / `tailscale ssh` 원클릭 attach 명령을 출력.
  `--add-key`로 접속할 기기의 공개키를 `~/.ssh/authorized_keys`에 등록 가능 (중복 스킵).
- `vt mobile --network tailscale` — Cloudflare Tunnel 없이 자신의 tailnet IP로만 서버 노출.
- `network_access.py`에 `tailscale` 키워드/모드 추가 — CGNAT 대역(`100.64.0.0/10`)을 LAN과
  구분해 화이트리스트. `VT_NETWORK_MODE=tailscale` → `localhost,tailscale` 스펙.
- `server/tailscale.py` — `tunnel.py`(Cloudflare)와 동일한 패턴으로 `tailscale status --json`을
  파싱해 설치/실행/자기 tailnet IP/MagicDNS 호스트명 노출. `GET /api/tailscale/status`,
  `/api/capabilities`의 `tailscale` 필드로 웹 UI에도 노출.
- `VT_NOTIFY_CLIENT_EVENTS=1` (옵트인, 기본 OFF) — tmux `client-attached`/`client-detached` 훅
  (`server/hooks/tmux_client_notify.sh`)이 `POST /api/notify/client-event`를 호출해 기존
  ntfy/Telegram 브릿지로 "누가 언제 접속했는지" push. SSH처럼 web/voice 경로 밖에서 붙는
  클라이언트는 서버가 원래 알 방법이 없었던 것을 보완 — `who` 출력에서 원격 호스트를
  best-effort로 추출.
- `bin/vt`의 `_ensure_tmux()`가 호출될 때마다 (옵트인 시) 훅을 재등록하는
  `_maybe_register_client_hooks()` — `vt voice`/`mobile`/`start`/`ssh` 어디서 세션을 만들어도
  자동 적용.
- `vt doctor` — Tailscale 설치/연결 상태 체크 항목 추가. `vt status` — 현재 tailnet IP 표시.
- `vt help ssh` — Tailscale+SSH 시나리오 전용 도움말 (`docs/help/ssh.md`).

### Docs
- README: "Tailscale + SSH 원격 접속" 섹션, 접속 방법/API/주요 기능 표 갱신, 새 시나리오 추가.
- ARCHITECTURE.md: 4.7 확장 포인트(새 원격 접속 경로), 보안 모델 표, 로드맵에 D9 반영.
- CLAUDE.md: `vt ssh` 커맨드, API 엔드포인트, 아키텍처 트리, 주요 기능 표 갱신.

---

## [1.4.0] — 2026-05-09

UX overhaul + Linux 1급 동등화. `PLAN_UX_OVERHAUL.md` (당시 로컬 계획서) 의 Wave 1-5 적용.

### Added
- `vt manage` — Textual 기반 TUI 관리 도구 (cross-platform). 세션 목록/rename/kill/attach + 음성 타깃 lock + 서버 상태 + 핫키 표시. 의존성: `textual>=0.50`.
- `vt attach <name>` — 임의 tmux 세션을 새 OS 터미널 창에 attach. 인자 없으면 fzf 또는 텍스트 prompt.
- `vt voice-target <name|--auto>` — Voice Daemon 타깃 세션 lock/해제. IPC 파일 `~/.vt/voice_target` (재시작 불필요, daemon이 매 발화 시 읽음).
- `vt hotkey [list|set|reset|disable] <action> <key>` — 핫키 조회/변경. `~/.vt.env`의 `VT_HOTKEY_VOICE` 등.
- `vt help <topic>` — 토픽별 도움말. `concepts`/`voice`/`hotkeys`/`target`/`troubleshoot` 5종 (`docs/help/*.md`).
- `vt stop --purge` — tmux `kill-server`까지 완전 종료. 디폴트는 tmux 세션 유지(영속성 보장).
- `platform_utils.notify(title, msg)` — 크로스 플랫폼 데스크톱 알림 (macOS osascript / Linux notify-send).
- `platform_utils.spawn_linux_terminal(cmd)` — gnome-terminal/konsole/alacritty/kitty/wezterm/xfce4-terminal/xterm 분기.
- `platform_utils.open_terminal_with_command(cmd)` — macOS/Linux 통합 진입점.
- `voice_daemon.py`의 `resolve_voice_target_pane()` — lock 우선 + AUTO 폴백. `_parse_hotkey()` — `ctrl+shift+v` 형식 문자열 → pynput 키 set.
- `vt doctor`에 Linux 항목: 터미널 emulator, TTS chain (espeak-ng/spd-say), notify-send, XDG_SESSION_TYPE(Wayland 가드), textual 설치 여부, fzf 가용성.
- `install.sh` 끝에 `vt install-profiles` 자동 권유 (TTY일 때만, 사용자 동의 후).
- `vt voice` 첫 실행 시 onboarding 안내 (셸 init / iTerm Dynamic Profile 미등록 감지).

### Changed
- `PATCH /api/sessions/{id}`가 tmux 세션 이름도 같이 변경 (이전엔 메타데이터만). 안전 문자(`[A-Za-z0-9_-]`) 검증 + 충돌 체크 + tmux `rename-session` 호출.
- `POST /api/tmux/create` 디폴트 이름이 `web-XXXX` 랜덤 → `{cwd basename}` + 충돌 시 `-2`, `-3` 순번. 사람이 외울 수 있는 이름.
- `voice_daemon.py`의 `HOTKEY` 하드코딩 제거 → `~/.vt.env`의 `VT_HOTKEY_VOICE` 읽음. `VT_HOTKEY_VOICE_DISABLED=true`로 비활성. `VT_VOICE_MEDIA_KEYS=off`로 이어폰 미디어 키 트리거 비활성.
- `voice_daemon.py`가 `~/.vt/voice_target` 파일 우선 읽음 → lock 모드. 없으면 most-recent (AUTO).
- `platform_utils.tts_speak`에 Linux fallback 추가: espeak-ng → spd-say → espeak.
- README "Windows (WSL2)" 섹션 명시화 — Windows 네이티브 미지원, WSL2는 Linux로 동작.
- 지원 플랫폼 매트릭스에 Linux X11/Wayland 분리 + TUI 컬럼 추가.

### Removed
- 모바일 보이스바의 🔄 핸즈프리 버튼 — VAD 미구현 상태에서 이름과 동작 불일치. `voice.js`의 `handsFreeModeOn` 상태/`toggleHandsFree`/자동 재시작 분기 제거.

### Frontend
- 보이스바에 🎵 "이어폰" 토글 버튼 추가 — Media Session API hijack ON/OFF. OFF 시 OS가 기본 미디어 컨트롤(음량/재생) 가져감. localStorage `vt_mediakey_trigger`로 영구 저장.
- `setupMediaSession()` 첫 호출 가드 — `mediaKeyTriggerOn=false`면 등록 스킵.

---

## [1.3.0] — 2026-05-08

> ℹ️ **별도 git 태그 없음.** 이 버전은 전용 릴리스 커밋 없이 다음 버전(v1.4.0,
> `c8fb9a6`)에 포함돼 배포됐다 — 2026-05-08자 커밋이 아예 없고, `[1.3.0]`·`[1.4.0]`
> 두 절이 그 커밋에서 함께 작성됐다. 없는 트리를 가리키는 태그를 만들지 않기 위해
> 소급 태깅(2026-09-08)에서 제외했다.

Phase 9 — 안정성·네트워크 효율 일괄 패치 (당시 로컬 문서 `PLAN_PHASE9.md`, `TEST_REPORT_V3.md`). 10건 적용.

### Added
- `/ws-preview/{name}` (`server/routes/tmux.py`) — grid view용 push 채널. `preview.py`에 watcher + subscribe/unsubscribe.
- `/api/auth` POST + `vt_session` HttpOnly cookie — 토큰을 query string에서 분리해 로그/공유 노출 차단.
- `frontend/vendor/` — xterm.js·addon-fit·addon-search·lucide·tweetnacl 자체 호스팅 (~1.5MB). `install.sh`가 자동 다운로드.
- `_etag_response` 헬퍼 (`server/routes/system.py`) — capabilities/safe-mode/tunnel-status에 ETag/304. `stable_for_etag`로 timestamp 같은 동적 필드 제외 hash.
- `_convert_to_wav_pyav` (`server/voice_handler.py`) — pyav in-process audio decoding. ffmpeg subprocess fallback 유지.
- Service Worker stale-while-revalidate 캐시 (`frontend/sw.js`).
- PTY 출력 query 가로채기 (DA1/DA2/OSC10/11) — `server/pty_manager.py` `PTY_OUT_QUERY_REPLIES`. stdin 정규식 필터와 이중 방어.
- WS heartbeat 기본값 15/45초 (`server/routes/pty.py`, `server/routes/agents.py`).

### Changed
- `frontend/index.html`의 agents 폴링 `setInterval` 제거 → `/ws-agent` push 단일화.
- grid view 1초 폴링 제거 → 카드별 `/ws-preview` 구독.
- `pty_manager.PTYManager.get_scrollback`을 256KB cap (마지막 N 바이트만 반환).
- `requirements-voice.txt`에 `av>=11.0` 추가.

### Security
- 토큰 cookie 전환: 액세스 로그·브라우저 history·공유 URL에서 토큰 평문 노출 차단.
- HttpOnly + SameSite=Strict + Secure (HTTPS 시) 적용.

---

## [1.2.1] — 2026-05-07

종합 테스트(`docs/TEST_REPORT.md`)에서 발견된 13건 이슈 일괄 수정.

### Fixed
- **P0 — PTY ANSI escape query 응답 누수**: stdin에서 DA1/DA2/CPR/OSC10/OSC11 응답 패턴(`\x1b[?…c`, `\x1b[…R`, `\x1b]10;…`)을 정규식으로 영구 차단 + PTY 부팅 후 0.5s 동안 ESC 입력 추가 차단. 2차 점검에서 모바일 ws 재연결 시 회귀가 발견되어 정규식 필터를 1순위 방어선으로 추가 (`server/pty_manager.py` `TERMINAL_AUTO_REPLY_RE`). 사용자 화살표/Ctrl+C 등 일반 입력은 통과.
- **P1 — 좀비 프로세스 누적**: process-wide `SIGCHLD` 핸들러 + `destroy_session`의 reaper를 blocking `waitpid`로 변경 (`server/pty_manager.py`).
- **P1 — `install.sh` 비대화형 환경에서 로컬 레포 무시**: `[ -t 0 ]` 가드를 제거하고 스크립트 위치의 `bin/vt` 존재만으로 판정 (`install.sh`).
- **P1 — 모바일 음성바가 시스템 네비 바와 충돌**: `padding-bottom: env(safe-area-inset-bottom)` + 터치 타겟 48px 보장 (`frontend/index.html`).
- **P1 — `/api/agents` 폴링 빈도 과다**: 5s → 8s 완화 (`frontend/index.html`).
- **P2 — `/favicon.ico` 404**: PNG 아이콘으로 라우팅 (`server/main.py`).
- **P2 — TTS 빈 텍스트 200 + 0 bytes**: 400 + `{"error":"empty text"}`로 거절 (`server/routes/voice.py`).
- **P2 — STT 무음 입력 → "You?" Whisper 환각**: 16-bit PCM 평균 절대값 임계값(<600)으로 무음 차단 (`server/voice_handler.py`).
- **P2 — `HEAD /api/sessions` 405**: `methods=["GET","HEAD"]` 명시 (`server/routes/pty.py`).
- **P2 — xterm.js Canvas → 접근성 트리에 텍스트 미노출**: `screenReaderMode: true` (`frontend/index.html`).
- **P2 — `~/.vt.env`의 `VT_PYTHON` 절대경로 → 이식성 ↓**: `${VT_DIR}/.venv/bin/python` 형태 변수화 (`install.sh`).

### Docs
- `docs/TEST_CHECKLIST.md` — 9개 섹션 종합 테스트 체크리스트.
- `docs/TEST_REPORT.md` — 1차 13건 발견 사항 + 네트워크 분석 + 보안 점검.
- `docs/TEST_REPORT_V2.md` — 2차 점검 결과: 13/13 항목 해결 검증 + 정규식 단위 테스트 매트릭스.
- `TEST_CHECKLIST.md`에 모바일 원격 검증 전 `adb reverse --remove tcp:7777` 안내 추가.

---

## [1.2.0] — 2026-05-07

Phase 7-8 통합 릴리스. lunemis/mux·purplemux·claude-mux·reminder-watch 코드 비교 분석 후 도출된 10개 개선 항목 일괄 적용. 서브에이전트 검증 100%.

### Added
- **Phase 7 — 라이브 프리뷰 + setup-keybind + agent_detector 강화**:
  - `vt setup-keybind [key] [action]` — `~/.tmux.conf` 자동 등록 (oh-my-tmux 호환·sentinel 보호·legacy 청소·마커 멱등)
  - `server/preview.py` + `GET /api/tmux/preview/{name}` — `capture-pane -p -e -S` ANSI 보존 + 1초 TTL 캐시
  - 프론트 그리드 뷰: 모든 tmux 세션을 카드로, 1초 폴링, ANSI→HTML 변환, 카드 클릭으로 attach
  - `agent_detector` 자식 프로세스 스캔 (`pgrep -P` + `ps -eo` fallback) → `bash -c "claude --resume"` wrapping 케이스도 정확 감지
  - 5초 TTL 캐시 + `os.path.basename` 정확 매치 (substring → exact)
- **Phase 8 G1 — 네트워크 정책 + Cloudflare Tunnel 자동 감지·재사용·명명 터널**:
  - `vt mobile --network localhost|lan|all` — 보안 모드 분리 (CIDR 화이트리스트 미들웨어)
  - `server/network_access.py` — IPv4/IPv6 CIDR 파싱·매칭, `resolve_bind_host` 자동 결정
  - `server/tunnel.py` + `GET /api/tunnel/status` — cloudflared 자동 감지·재사용
  - `vt tunnel [status|setup|teardown|switch]` — 명명 터널 옵트인 (`VT_TUNNEL_NAME`/`VT_TUNNEL_HOSTNAME`)
- **Phase 8 G2 — WS 안정성**:
  - `asyncio.Queue` 자체 send 큐 + 백프레셔 (qsize 200/50 → PTY pause/resume)
  - 30초/90초 ping/pong 하트비트 + 자동 close
  - 연결 한도: 세션당 8 / 전체 32
- **Phase 8 G3 — tmux 효율**:
  - `server/tmux_runner.py` 공통 헬퍼 + 일관 timeout
  - `config/vt-tmux.conf` 격리 config (`tmux -u -L vt -f conf`) — 사용자 `.tmux.conf` 영향 차단
  - `get_all_panes_info` batch — N개 세션을 1회 호출로 처리
- **Phase 8 G4 — 보안 2중 방어**:
  - `vt agent claude`, `vt run` 호출 시 `--disallowedTools` 자동 주입 (Claude 도구 호출 단계 차단)
  - `_DEFAULT_DISALLOWED`/`_SAFE_DISALLOWED` 정책 + `VT_DISALLOWED_TOOLS` 사용자 override
  - `vt run` lockfile (prompt 해시 기반, stale 자동 청소)
- **Phase 8 G5 — trust prompt 자동 응답 (옵트인)**:
  - `server/auto_responder.py` + `VT_AUTO_TRUST=1` — Claude 첫 진입 시 "Yes, I trust this folder" 자동 처리
  - 5초 cooldown + 윈도우 매처 (큰 출력 분할 안전)
- **Phase 8 G6 — 메타 효율**:
  - `session_store` `tmux_name` 역인덱스 (O(N) → O(1))
  - `server/ttl_cache.py` — thread-safe TTL 캐시 일반화 유틸
- **Phase 8 G7 — UX**:
  - localStorage 워크스페이스 자동 저장/복원 (탭 목록·순서·활성 탭)
  - HTML5 DnD 탭 드래그 정렬

### Changed
- `vt status` Cloudflare Tunnel 상태 4줄 정밀 표시 (설치/실행/모드/URL)
- `bin/vt`의 `TMUX_BASE`에 `-u` UTF-8 강제 + `-f` 격리 config 자동 탐색

### Fixed
- `agent_detector` substring 매치(`"claude" in "claudewrapper"`) 같은 false positive

---

## [1.1.0] — 2026-05-06

5/6 진행분. ralph → vt 리네이밍 후 9개 개선 항목(Phase 1-5)과 크로스 플랫폼 터미널 통합 강화(Phase 6) 추가.

### Added
- **Phase 1 — 격리 tmux 소켓**: `bin/vt`·`server/main.py`가 `tmux -L vt` 사용 → 사용자 기존 tmux 세션과 완전 분리.
- **Phase 2 — AI 인식**: `server/agent_detector.py` (claude/codex/aider/gemini 감지), `GET /api/agents`·`/api/agents/{name}` 엔드포인트, `vt agent <name>` 일반화, frontend 탭 agent 배지 폴링.
- **Phase 3 — 명령 확장**: `vt template [save|apply|list|rm]`, `vt popup <action>` (tmux 3.2+ display-popup), `vt run "..."` (headless `claude -p` 백그라운드 + TTS·ntfy 알림).
- **Phase 4 — Pre/PostToolUse 훅**: `server/agent_hook.sh` 통합 훅 진입점, `server/agent_status.py` in-memory 상태 추적, `POST /api/agent/event`·`GET /api/agent/status`·`WS /ws-agent`, frontend 도구 사용 토스트.
- **Phase 5 — 안전 모드 + 워크스페이스**: `server/safe_mode.py` 위험 명령 11개 패턴 차단, `vt mobile --safe` 옵션 (`VT_SAFE_MODE=1`).
- **Phase 6 — 크로스 플랫폼 터미널 통합 강화**:
  - `vt install-profiles [--dry-run]` — iTerm2 Dynamic Profile 자동 등록 + Ghostty/WezTerm/Kitty/Alacritty/Windows Terminal/Terminal.app snippet 안내.
  - `vt shell-init [zsh|bash|fish|pwsh]` — 5중 TTY 가드(interactive + TTY + `$TMUX` + IDE 환경변수 + tmux 존재) 셸 init 스니펫 출력.
  - `_ensure_tmux` 3단계 분리 (`_ensure_tmux_session` / `_tmux_populate` / `_tmux_attach_or_switch`) — 비-TTY 경로에서도 `tcgetattr` 경고 없음.
  - `voice_daemon.py`가 `TMUX_BASE = ["tmux", "-L", "vt"]` 통일 — 단일 tmux 서버 원칙.
- `VERSION` 파일 + 본 `CHANGELOG.md` 추가.

### Changed
- ralph → vt 전체 리네이밍 (CLI, 스킬, 문서).
- README/CLAUDE.md/ARCHITECTURE.md를 v1.1 기준으로 갱신 (단일 tmux 서버 원칙, 클라이언트 매트릭스, 설치 후 통합 가이드).

### Fixed
- TTS 훅이 마지막 assistant 응답의 마지막 text 블록 끝부분만 읽도록 개선.

---

## [1.0.0] — 2026-04-14

초기 안정 버전. 데스크톱·모바일·음성 기능의 기본 골격 완성.

### Added
- 대규모 개선 8종 — 설치·알림·E2E 암호화·핸드오프·barge-in.
- xterm.js 멀티탭 PWA, Voice Daemon (macOS Ctrl+Shift+V), faster-whisper STT + edge-tts TTS.
- Claude Code Stop hook 기반 자동 TTS 요약.
- Cloudflare Tunnel 원격 접속, 토큰 인증 미들웨어, ntfy/Telegram 푸시 알림.
- `vt` CLI 통합 진입점, `install.sh` 원라인 설치 스크립트.

### Changed
- 모바일 UI 개선, OutputWatcher 비활성화, README 전면 재작성.
- 설치 방식을 Claude 주도 인터랙티브에서 `install.sh` 원라인으로 전환.

### Fixed
- WebSocket 재연결 버그.
- 이모지 → Lucide 아이콘 교체.
- 음성 UI 조건부 표시.
