# Agent state, queue, MCP

## Customization manager

The dock popup opens the unified manager (`panels/agent-config.js`,
`routes/agent_config.py`). All FarShell collects native settings without moving
them; Selected session binds to the foreground CLI's actual settings root and
project. Request-local roots (`agent_config_context.py`) do not mutate the server
environment. Codex plugin-list caching is keyed by settings root.

`agent_config.py` stores only organization/presets/environment overlays and
verified profile roots in private host-local state. Native settings remain the
installation truth. Mixed plans preserve nonmembers and check both the scanned
source and actual write destination; per-file reviewed hashes are checked inside
the shared config lock. Native writes are backed up. Project-shared plugin writes
are available only through this reviewed manager, not the legacy toggle API.

Restart jobs require an identifiable native CLI, known original arguments, an
empty recognized composer and an exact conversation ID. They wait up to 15 minutes,
request normal exit, and resume the same profile/directory/conversation without a
kill fallback. New process/hook evidence is required; MCP runtime stays unknown.
Private one-use launch files keep environment values out of command arguments.

Remote management has a dedicated signed capability. A peer can inspect and
request an exact peer-bound plan, but cannot execute a write. The target's direct
human/elevated approval and current peer permission are required. Generic MCP
write relays remain blocked. No login credentials or raw skill contents are sent
to peers. Existing peer-sync is observed/triggered through its installed scheduler;
its file scope and merge policy are not changed.

User workflow and limits: [customization manager](../guide/agent-config.md).
Endpoint contracts: [API.md](../../API.md).

## Account choice for new sessions

Registered profiles (`~/.vt/agent-profiles`) can be chosen when a tmux session is created
(`server/session_profile.py`, `POST /api/tmux/create` `profile`, [API.md](../../API.md)).
Only the new session's environment changes; nothing running is touched, no credential file is
copied or swapped, and nothing switches automatically.

- **Slot check (refuse, never fall back).** The profile must exist, not be archived, be `ready`, have a
  folder of ours (owner/permissions/no links) and a usable login: a long-lived token file that has not
  expired, `.credentials.json` / a keychain item (Claude) or `auth.json` (Codex). Otherwise the call fails
  with a reason code and no session is created. An API-endpoint profile (`.farshell-provider.json`: endpoint,
  key or auth token, headers, model names) is usable when its file is well formed (kind `api`); a malformed file, one
  set up for Codex, or one combined with a long-lived token is refused as `unsupported_auth`.
- **Environment.** `new-session` runs from a tmux config file read by `source-file`: `-e` sets
  `CLAUDE_CONFIG_DIR` or `CODEX_HOME` and `FSH_PROFILE_ID`; the shell is started as
  `unset <overrides>; exec $SHELL -l` because tmux can only set variables, not unset them, and
  `set-environment -r` keeps new windows/panes from getting them back from tmux's global environment. Claude profiles
  clear `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_BASE_URL`,
  `ANTHROPIC_CUSTOM_HEADERS`; Codex profiles clear `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_ORG_ID`. The response
  lists which of them existed (`cleared_env`).
- **API-endpoint profiles.** The session gets the variables the managed launch builds from the same file
  (`agent_profile_runtime.provider_environment`, computed in one place: the import's validation, protected names, endpoint
  shape) plus `CLAUDE_CONFIG_DIR`. A key stored as `api_key` is not an environment value: the profile's `apiKeyHelper`
  reads it. What the profile sets itself (base URL, `ANTHROPIC_AUTH_TOKEN`, custom headers, model names ...) overwrites; it
  is not unset. Every other Claude authentication variable is unset, and so are the model overrides
  (`ANTHROPIC_MODEL`, `ANTHROPIC_DEFAULT_*_MODEL`, `CLAUDE_CODE_SUBAGENT_MODEL`, ...) the profile does not set, so
  another account's values from the server or tmux's global environment cannot mix in. Values may hold spaces, quotes,
  `;`, `$(...)`, `#{...}` and newlines (custom headers are one per line); they are quoted for tmux's config syntax
  (`\`, `"`, `$` escaped, newline/return/tab as `\n \r \t`), any other control character makes the profile unusable.
  The picker marks it `auth_kind: "api"` with no usage numbers ("unknown").
- **Secrets stay out of `ps` and logs.** A long-lived token or an API profile's values are written to a 0600 file under
  `agent-profiles/launch/` that tmux reads and the server deletes at once (the same private-file idea as
  `agent_config_launch.py`). tmux's own error text is never passed on. The value lives in that session's
  environment like any variable, so processes of the same user in it can read it.
- **Default.** `defaults.json` (also `fsh profile default`) marks one profile per tool; `profile: "default"` injects
  the marked ones only (a lone profile is not guessed). A marked default that cannot be used is refused
  (`default_invalid`) rather than replaced.
- **Record.** tmux option `@fsh_profile` (comma-separated ids; shown as the rail/Fleet badge, tooltip
  "account at creation" because the shell can change its own environment) and the registry table
  `injected_sessions`. The launch panel's `sessions` table is left alone.
- **Who may.** A browser login session only (`require_human_session`). The default/pick routes are not elevated and
  need no password. Peers, machine tokens, the unix socket and agent MCP cannot choose accounts; the UI hides the
  feature while another host is being viewed. Changing the default account is not elevated either, so every change
  leaves one line in `~/.vt/agent_access.log` (`profile_default_set` / `profile_default_clear`, result `ok` or
  `failed`, `kind` = tool, `request` = profile id; no name, no path, no value).
- **Same-UID limit (read this before trusting the boundary).** A session's environment holds the account's
  long-lived token or API key, and the profile folder holds the token file, so any process of the same OS user can read
  them: `tmux show-environment -t <session>`, `.farshell-token.json`, the registry. An agent in the session (or one a
  prompt-injected page talks into it) can therefore print or send the token, and FarShell cannot stop that. «An agent
  cannot choose an account» is a policy of the REST, MCP and delegation paths (human session required, `profile` and
  its three sibling fields refused in a delegation, the child's account taken only from the server's own record, never
  from the `@fsh_profile` marker). It is **not an OS boundary**: an agent that runs `tmux new-session` itself, or edits
  the registry, is not stopped. Register only accounts you are willing to expose to the agents you run in that
  session.
- **Variables the injection does not let a profile set.** An API-endpoint profile's environment (import and edit share
  one check, `agent_profile_migration._private_configuration`, compared case-insensitively) refuses: `HOME`, `PATH`,
  `TMPDIR`, `SHELL`, `ZDOTDIR`, `PROMPT_COMMAND`, `PS4`, `IFS`, `BASH_ENV`, `ENV`, `SHELLOPTS`, `PYTHONPATH`,
  `PYTHONHOME`, `NODE_OPTIONS`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `CLAUDE_CODE_OAUTH_TOKEN`, every `*_PROXY`
  (`HTTP_PROXY`, `https_proxy`, `ALL_PROXY`, `NO_PROXY` ...), `SSL_CERT_*`, `NODE_EXTRA_CA_CERTS`, `REQUESTS_CA_BUNDLE`,
  `CURL_CA_BUNDLE`, `SSH_AUTH_SOCK`, `SSH_ASKPASS`, and the prefixes `VT_`, `FSH_`, `LD_`, `DYLD_`, `GIT_`. They would
  redirect traffic, change which certificate authorities are trusted, or change what the shell and its tools load.
  An `http://` endpoint that is not this machine (`localhost`, `127.0.0.1`, `::1`) is **accepted but flagged**
  (`plaintext_endpoint: true` and a warning in the provider review): a trusted LAN gateway is a legitimate setup,
  so refusing would only push people to disable the check; the key crosses the network unencrypted there.
- **The statusLine is refreshed when a session is created.** For a chosen Claude profile the server places the
  usage wrapper in the profile's `settings.json` (`session_profile.sync_settings` ->
  `agent_profile_settings.sync(..., statusline_only=True)`) so a moved checkout or a changed global statusLine is
  followed. It places that one key and, for FarShell's own hooks already in that profile, rewrites their script
  path to the current checkout (`claude_hooks.refresh_installed`); it never adds a hook, so a hook a person removed
  stays removed. Other settings, hooks and MCP definitions (with their keys) follow the global files **only**
  through the explicit `fsh profile sync-settings` or the managed launch. The global
  `~/.claude` is only read. A failure is logged as a warning (exception type only) and the session is still created.
- **Names.** A session created with `profile` must be named `[A-Za-z0-9_-]{1,80}` (`400 invalid_name`): tmux expands
  formats in a `-s` value, so `#{session_id}` would create a session under another name that the failed-create cleanup
  cannot find. `session_profile.spawn` enforces the same rule for every caller (delegation names are already
  sanitized). A profile name is 1..80 characters once trimmed and may not hold control or format characters (DEL,
  bidi controls U+202A-202E/U+2066-2069, zero-width U+200B-200D/U+FEFF, U+2028/2029). Two active profiles of one tool
  may share a name (`fsh claude <name>` then asks for the ID), so create/rename succeed but report
  `duplicate_name: true`.
- **Concurrency with the usage app-server (Codex).** The usage app-server and a new session of the same Codex profile
  take one per-profile guard (`usage.appserver.hold`): session creation waits up to 12 s for a running app-server and is
  refused as `profile_busy` if it is still running; the app-server does not start (`busy`) while a session is being
  created. Without this the two could refresh the same rotating refresh token.
- **Records.** `injected_sessions` is capped at 500 rows, but a row whose session (`#{session_id}:#{session_created}`)
  is still alive in tmux is never pruned (a delegated child of a long-lived parent needs it); if tmux cannot be
  listed nothing is pruned. A profile folder that disappears between the check and the launch is the fixed refusal
  `profile_unavailable` (no path in the message).

## Features

| Feature | Description |
|------|------|
| Agent state | The server decides one of `idle`/`working`/`waiting`/`done` per session (the reserved `error` has no entry path and the frontend folds it to `idle`) and everything else just displays it; labels and the representative-state priority live in `frontend/js/design/state-classes.js` — worktree tabs, pane headers, the rail list (sorted so what needs you is on top), the favicon, and the app icon badge (`waiting` count). Claude Code and Codex lifecycle hooks are installed together by `fsh hooks install`; `fsh doctor` and Settings → About report each tool separately |
| Approval detection (`waiting`) | Detected off the PTY stream using patterns in `server/detect/*.toml`. Cleared by an exit pattern, by an `interrupt` screen phrase (a rejected approval or ESC — Claude Code emits **no** Stop hook for either), by you typing in that pane, by the next prompt/Stop, by a pre/post of the **same** tool call (see «Session owner and waiting release»), or by a 2-minute TTL. **The prompt queue will not feed a pane that is `waiting`** — `send-keys` there would be consumed as the approval answer |
| Detection coverage | Settings → Agents → "Detection coverage" (`GET /api/agents/coverage`). Approval detection silently does nothing for a CLI with no patterns, so this table makes that visible per CLI: `path` (`hook`/`report`/`pty`/`none`), the toml's line count, the states it can express, and `trust` (`high`/`mid`/`low`), plus `kinds`/`kindSources`/`badges` — which waiting kinds the CLI can tell apart and whether each comes from a `hook`, the `screen`, or the `fallback`. Claude Code reaches `hook`/`high` with its thirteen managed events (tool and tool-failure, permission, prompt, stop, subagent, session lifecycle; the list is `EVENTS` in `server/claude_hooks.py`), and Codex with its eight (`server/codex_hooks.py`). Either reaches `hook`/`high` only when every managed event is installed; an install missing any of them shows `pty` until `fsh hooks install` (or `fsh sync`, run by `fsh update`) is run again — an install made before `PostToolUseFailure` existed (twelve events) appears as one missing event and is brought to thirteen by the same command. Codex also retains real-terminal-verified PTY patterns as a fallback, including `y`/`p`/`esc` approval keys. aider/agy rely on PTY patterns or explicit `fsh pane report`. `enter`/`exit` are **literal byte strings** matched against a bounded 16KiB terminal-output window; `options` and `interrupt_stale_after` are regexes. Background and how to fix a pattern: `docs/help/agent-detect.md` |
| Usage gauge | Two sources, merged into one list. **clauth** reads `~/.clauth/status.json` (file, not CLI). Accepts feed schema **1 and 2** (supporting only one would silently kill the gauge on a clauth upgrade); an unknown schema disables it, and Settings → About says so. Shown in the right rail on wide screens and in a panel elsewhere. **Disappears entirely when there's no source** — `VT_USAGE_PROVIDER` (`auto`/`clauth`/`native`/`none`) controls it. Tokens are excluded by a field whitelist. **Codex** is a second limit-type provider — it calls the same OAuth usage API the Codex CLI itself uses, reading the token from `~/.codex/auth.json` on every call and never storing it. Being a remote API it uses a 60s TTL cache and, on 429/network errors, keeps showing the previous value marked `stale`. The response is whitelisted on the way in (`credits`/`model_usage` do not exist past the normaliser). `panels/usage.js` is provider-agnostic |
| MCP servers | The independent MCP · Skills popup provides Library, Tool settings and Current session views. Native CLI files remain the source of installed settings; FarShell stores portable snapshots and deployment tracking separately. Changes use review plans and source/target revision checks. Configuration, independent probe results and unknown live CLI state are displayed separately. |
| Prompt queue | ⋯ menu → "Prompt Queue", or `fsh queue`. Queues up instructions while an agent is busy and feeds them in sequentially. Automatic feeding is triggered by a server-side `done` transition from either Claude Code or Codex lifecycle hooks (`POST /api/agent/event`). aider/agy still need `fsh queue run` / "run now" unless they self-report. Feeding based on guessed output idleness is not used. Gates before feeding: grace period (`VT_QUEUE_GRACE_SEC`, default 1 sec) · no recent human input in that session (`VT_HUMAN_INPUT_IDLE_SEC`, default 3 sec; automatic drains only — see `server/pane_input.py`) · safe_mode · target not `waiting` · target pane alive · one item at a time · (with `VT_AUTHZ_ENFORCE` `deleg`/`msg`, items that came from a delegation or an agent message are re-checked by the engine inside the pane lock right before the first key; a revoked grant or closed delegation leaves them `blocked` with reason `grant_revoked`/`delegation_closed`/`relationship_gone` — `docs/ref/auth.md` «Re-check right before typing»). Blocked or failed items are **not discarded** — they stay in the queue as `blocked`.

Item states: `pending` → `sending` → removed on success, or `blocked`. A `sending` item stays in place and **cannot be deleted or cleared** (409 `item_sending`). Transient reasons (waiting, human typing, missing pane, tmux/remote failure) are retried: the sweep (`VT_QUEUE_SWEEP_SEC`, default 60 sec) returns them to `pending` after 5·10·20·40 sec (cap 300), up to 5 attempts, then sends a Web Push and stops. A retried item with an explicit local target is drained right away only if that session is known `idle`/`done`; otherwise the next `done` drains it. safe_mode blocks are never retried. A `sending` item older than 30 sec, or one left over from a server restart, becomes `blocked` without retry — it may already have been typed. Every transition is appended to `~/.vt/queue_transitions.jsonl` (rotated at 1 MB; `fsh queue log`).

Text injection: every automatic path (queue, targeted voice, `/api/peer/input`) goes through `tmux_target.send_to_tmux`, which loads a uniquely named tmux buffer and runs `paste-buffer -p -r -d -t <pane id>`, waits `VT_PASTE_ENTER_GAP_MS` (default 200), then sends Enter separately. Multi-line text arrives as one bracketed paste instead of being submitted line by line. All automatic writers, including `send_to_session` and `type_to_tmux`, hold a per-pane lock so one writer's Enter cannot land inside another's text. `send_to_session` also returns 409 `target_human_typing` while a person is typing in that session. Untargeted voice input still writes to the attached PTY directly. Target resolution uses the same rules as voice (`server/tmux_target.py`). Stored at `~/.vt/queue.json` (0600), with concurrent writes serialized via flock. A local session target also records that session's key (`target.key` = `#{session_id}:#{session_created}`, taken when the item is added; `queue_store.target_session`): delivery looks the current name up by key, so a renamed session still gets its item, and once that session has ended the item is not given to a new session that reuses the name (it waits as an ended target instead). Items without a key (older items, remote targets, a name with no live session when added) keep using the name. A remote item uses `POST /api/peer/input` and needs `control` level on the other side. |
| Prompt snippets | The dock's **Snippets** tab (also the left rail button and `Mod+K` → "Prompt snippets"; on compact it opens as a sheet). The iTerm2 Snippets idea: save a frequently used instruction or command block and fire it into a pane. **Distinct from the queue** — the queue is a waiting line ("run this when the agent is free"), a snippet has no waiting concept at all, it goes in immediately. So `snippet_store.py` is pure CRUD with no status/target/drain state machine. **The run method is chosen when you run it, not when you save it**: each row has "Type into this session" and "New session". **The snippet's own text decides the last Enter** — a line break is an Enter keypress, and a single trailing `\n` means "press Enter after the last line" (`snippet_store.normalize_text` / `frontend/js/snippets-util.js`; every line break, and the final one, is drawn as a `↵` marker in the live preview under the editor). The editor's Send mode (전송 방식) choice (Enter at end (끝에 Enter) / Type only (입력만)) sets or removes that trailing newline; typing a trailing line break selects Enter at end. "Type into this session" sends the body as one paste (`sendPaste`, server-side marker handling) and then one Enter if the text ends with a newline; "New session" splits the active pane to the right, creates a tmux session in the same cwd and types the text line by line. The new session name is typed in an inline field (blank = the snippet's name, then the cwd folder name); a taken name becomes `name-2`, `name-3` (`POST /api/tmux/create` `unique_name`, the shared rule in `server/session_names.py`). Names are reduced to `[A-Za-z0-9_-]` because other endpoints reject anything else; the UI toasts when the name changed. Stored at `~/.vt/snippets.json` (0600 + flock, same rules as the queue), capped at 100 items / 8000 chars. Search, edit (name/text/scope/send mode, a sub-screen of the panel) and delete (a confirm dialog) are in the panel. **Web UI only — there is no `fsh snippet` subcommand** |
| Detection coverage trust | The table in Settings → "Agents". `trust: high` means a **first-party signal** exists — a Claude Code or Codex hook (`hook`) or `fsh pane report --agent <name>` self-reporting (`report`). A CLI without a hook stays at mid however many patterns it has. Self-reporting is recorded in `~/.vt/agent-report-seen.json` — the same kind of durable fact as "a hook is installed" (status entries expire on a TTL, which would make the grade flicker) |
| Stale-server warning | `fsh doctor` and `fsh status` compare the newest mtime under `server/` (`.py` files) against the server process start time and tell you to restart when the code is newer. Python loads modules at import time, so without a restart a fix is **not** live at all — a stale server is easily mistaken for a code bug |

The MCP popup navigates by tool first: All, Claude, Codex, agy and OpenCode. A
server name shared across tools appears as a separate row in each tool. The last
selected tool is saved per browser and restored when the popup opens. The server
and plugin tabs keep the same tool selection. Tags remain name-based in the
existing catalog, but a group on/off request carries the selected tool so it
cannot change another tool's configuration. Copy targets are checked against
the complete scan, including other tools. The All view is for comparison;
group writes are available within a selected tool.

OpenCode MCP definitions use its native `type: local` with an array `command` and
`environment`, or `type: remote` with `url`. FarShell scans and prepares probes from
those fields, and reports malformed entries as scan errors. The portable library
accepts local definitions only when no OpenCode-only fields would be lost; its
OpenCode deployment renderer writes the native local form. Remote OpenCode library
imports remain unavailable because the library cannot retain the distinction
between omitted OAuth and `oauth: false`. Direct remote deployment therefore
requires explicit `oauth: false`. OpenCode's own OAuth credentials stay in OpenCode.

The popup has Library, Tool settings, and Current session views. The library
shows only portable, secret-free MCP definitions saved in the FarShell catalog,
grouped as common or tool-specific by their configured targets. Installed direct
skills for Claude and Codex appear in Tool settings; skills supplied by a plugin
are nested under that plugin instead of appearing as independent installations.
An empty FarShell library offers a reviewable import of existing CLI MCP definitions;
only portable definitions are selected, and definitions with literal values stay in
their original tool settings for manual review. Import does not change those settings.
Import uses a server-generated
preview bound to the destination file; a changed file or existing name stops the
write. Codex's `[[skills.config]]` can disable a direct skill without deleting it.
Claude direct skills (including linked ones) toggle through `skillOverrides` by folder name:
the global context writes the profile's `settings.json` (enable removes the entry, disable
writes `"off"`), a project context writes `<project>/.claude/settings.local.json` (`"on"` or
`"off"`). Effective state is local > project `settings.json` > user, per key (verified
with `claude -p`). Rows are project-scoped like Claude MCP rows. A skill whose
frontmatter `name` differs from its folder, or an unreadable settings file, is not writable.
Plugin skills are not affected by `skillOverrides`.
The Current session view uses the agent reported for the focused tmux session and
labels its merged configuration as the **next start** state, since a running agent
may not have loaded later changes. Plugin-provided skills stay linked to the
plugin that supplies them.

### Waiting kind

A `waiting` entry carries `kind` = `approval | choice | plan | question` (`GET /api/agent/status`, `/ws-agent`; removed when waiting ends, and part of the prompt-id fingerprint). The frontend only reads it.

- **A phrase in the output history is not a prompt.** The PTY detector's 16 KiB window is *output history*, so an agent that is merely reading `docs/`, a toml or a test prints `Enter to select · ↑/↓ to navigate`, `Do you want to proceed?`, Codex `unanswered)` as plain output. Before raising `waiting` from an `enter`/`[kinds]` hit, `PromptDetector` asks the **current tmux screen** (`screen_for` ← `deps._screen_for_pty` → `_screen_probe` → `screen_state`: last 14 lines, a working marker such as `esc to interrupt` after the phrase means it is past). Only a confirmed prompt is raised; the check runs on the `proc` pool (the PTY callback is on the event loop) and the same stream position is not re-asked within `SCREEN_RECHECK_SEC` (2 s), a new redraw is. Already `waiting` sessions are not re-checked on every chunk. If the screen cannot be read the history verdict stands (missing a real prompt is worse). `ignore_exit_on` applies to `screen_state` too, but only when the working marker is on the **same line** as the kind's phrase (Codex question footer `enter to submit answer | esc to interrupt`); a `Working (… esc to interrupt)` line below a quoted phrase still means working.
- **Options come from the prompt's own block.** `_extract_prompt` no longer gathers every numbered line in the window. Numbered lines are split into runs that count up by one (`1,2,3` / `1..6`); the last run at or below the prompt line is the option set (the footer-type `choice` phrase sits *below* its options, so the run directly above it, at most 10 lines away, is used). Because tmux resends only changed rows, a partial redraw (`1,2` after an arrow key) is merged back with an earlier run **only if their shared numbers have identical labels**, so the third button stays while a preceding plan list (`4. 5. 6.`) or tool output never becomes a button. The question is the *last* line holding the prompt phrase. Shortcut-key options (Codex `(y)`/`(p)`/`esc`) are read from the prompt line onward.
- **Priority: hook kind > screen kind > fallback.** Hook: `PermissionRequest` `tool_name` — `AskUserQuestion` -> `choice` (options from `tool_input.questions[0].options[].label`), `ExitPlanMode` -> `plan`, anything else (or no tool) -> `approval`; Codex `PreToolUse` `request_user_input` -> `choice` + waiting. Screen: `[kinds]` in `server/detect/<cli>.toml`, matched **only against the spec of the CLI the detector identified** (entry `agent` first, then the process scan; unknown CLI -> all specs). A waiting with no kind is `question`. The "{tool} 실행 승인이 필요합니다" text is for `approval` only.
- **`enter` hits are `approval`**; `[kinds]` literals are waiting triggers too. Order when several hit: plan, approval, `enter`, choice, question (the generic `Enter to select` footer must lose to a specific prompt).
- **Codex choice ignores `esc to interrupt`** (`ignore_exit_on = ["choice"]`): the question screen keeps the working status line on screen.
- **Codex (measured on 0.160.0 — evidence in `session-view-measurements.md` section 1):** declining an approval, ESC while working and ESC on the question overlay emit no hook and leave `■ Conversation interrupted - use /feedback ...`; `interrupt = ["Conversation interrupted"]` ends them as `done`. That line stays in scrollback and tmux partial redraws re-send it during the next turn, so `interrupt_stale_after` (a regex in `codex.toml`) ignores the phrase when a new `› ` input or `• ` answer line follows it. The Plan-mode `Stop` hook comes ~40-130 ms **before** the `Implement this plan?` overlay, so `on_waiting` lets a `plan` screen reopen a `done` entry for `PLAN_AFTER_DONE_SEC` (10 s); other kinds still cannot revive `done`. Approval keys are any one letter or `esc` (`(y)`, `(p)`, `(a)`); plan/question overlays have no `(key)` and use the digit shown. `_strip_ansi` turns cursor-forward (`ESC [ n C`) into blanks so overlay columns stay apart. Pressing `3` on a Codex approval menu chooses "No": the request is cancelled, the file is not created, and the screen shows `■ Conversation interrupted`.
- **agy** has no hooks; `exit` stays empty (`esc to cancel` is always on screen). `/artifact to review` is a `[badge]` (`badge: "plan"`), never waiting. agy has no end-of-turn signal, so the badge sits on a **working** entry (measured) and the rail/Fleet row shows Has plan (계획 있음) as a secondary mark next to Working (작업 중) (`stateKeyword` in `rail-data.ts` shows badges on working and done; the state itself is untouched).
- **`badge: "question"`**: Stop/done whose `last_assistant_message` ends with `?` (rhetorical questions and quotes make promoting it to waiting too risky — it would block the queue). Cleared on the next prompt/tool/session start.
- **Notification hook** (`permission_prompt|idle_prompt`, registered by `fsh hooks install`): recorded as `last_notification` only — never used to decide kind or status. Re-run `fsh hooks install` to register it; until then `fsh hooks status`/`doctor` show Notification as `add` and coverage reports Claude as `pty`, not `hook`.
- **`PermissionRequest` (registered by `fsh hooks install`):** fires just before Claude Code shows a permission dialog; the script exits with no output, so it never allows or denies anything and the normal dialog appears. It gives the server the exact `tool_name` (kind) at once instead of waiting for the screen. There is no "approved/denied" event, so clearing is still the next pre/post/stop or the screen's exit pattern. Existing installs must re-run `fsh hooks install`; until then Claude's kinds come from screen patterns (`kindSources` reports that honestly).

### Session owner and waiting release

Code: `server/agent_status.py` (module note "session owner", «세션 소유자»).

- **One owner per tmux session.** A tmux session's state is the state of the one agent session (hook `session_id`) that owns it — not the most urgent of every entry carrying that name. Without a single owner, `/clear`/`--resume`/restart would leave the previous session's entry behind for 30-60 minutes, and because `done` outranks `working` a working session would show as done. The owner is set by SessionStart (`startup`/`resume`/`clear`), or by the first event when there is no owner. The previous owner is **retired**: its entry is deleted and its late hooks are ignored for an hour (`resume` brings a retired conversation back).
- **Non-owner events are ignored** (`/api/agent/event` returns `state: null`, `resolved_by: "ignored"`; no queue drain, delegation event or completion voice). This covers child processes that inherit the pane's `TMUX_PANE` (`claude -p` from a Bash tool or an MCP server). A `startup` from another session while the owner is `working`/`waiting` does not take over when the owner's process identity is unknown (`verified` is none); a hook whose process is confirmed takes over at once — an interactive replacement comes as `clear`/`resume`, or as `startup` after SessionEnd released the pane.
- **SessionEnd releases.** It deletes the entry instead of marking it `done`, so `/clear` does not produce a 30-minute Done (완료) badge plus a queue drain. Clients receive an `agent_event` whose state has `released: true` and drop that entry.
- **A retired Codex conversation comes back on new work** (`agent_status._revive_codex`). Codex sends SessionEnd and then keeps using the same `session_id` (measured on 0.180.0: Esc Esc → rewind to an earlier prompt ends the session, splits the rollout file and continues with the same id), and no Codex SessionStart hook is registered, so the Claude rule would drop it for an hour. A `prompt`, `pre`, permission request or `subagent_start` whose hook time (`ts`) is **later** than the retirement restores the kept entry (sub-agents, turn number) as `idle` and is then applied. `post`, `stop` and `subagent_stop` do not revive (they may be the tail of the work before the end), nor do events without `ts` (old hooks). It never takes a pane another conversation owns. After a plain end the pane it was bound to is offered to the resolver (`agent_status.bound_session` → `resolved_by: "bound"`) when the cwd is ambiguous and that pane still runs `codex`; a conversation that was replaced or whose tmux session closed gets no such hint.
- **Expiry checks the screen first** (`agent_status.sweep`, `set_screen_probe` ← `deps._screen_probe`, `agent_prompt_detect.screen_state`). The TTLs assume a hook was lost (`waiting` 2 min → `working`, `working` 15 min → `idle`, `idle` +30 min → deleted), which would turn a question a person simply has not answered yet into `idle`. Right before expiring, the server reads that session's visible tmux screen (last 14 lines only, so a quoted prompt phrase higher up cannot fool it; `tmux capture-pane`, 1 s timeout): a `waiting` whose screen still shows the prompt stays `waiting`; a `working` whose screen still shows `esc to interrupt` stays `working`; a `working` whose screen shows a prompt becomes `waiting` (self-heal for a lost PreToolUse). If the screen cannot be read the plain TTL behavior applies, and a `waiting` is capped at 24 h. The agents loop also runs `recover_from_screens` (hook CLIs only, per session at most every 30 s): a session the server has no entry for (the state is memory-only, so a restart empties it) whose screen shows a prompt is revived as a screen-made `waiting` placeholder (`pane:<name>`) that the next real hook takes over. The Claude `choice` literals in `detect/claude.toml` include `Enter to select · ↑/↓ to navigate` (the footer of the live `AskUserQuestion` screen on Claude Code 2.1.318) and `Enter to select · Tab/Arrow keys to navigate`.
- **Completion turns.** Each entry into `done` raises the entry's `turn`; `seen_turn` is the highest turn a person looked at (`POST /api/agent/seen`, `agent_status.mark_seen`). "Unseen" is `turn > seen_turn`, the same on every device. `prompt_at` records when the session last started a turn (any prompt), used for a delegation's `reportUnread`.
- **Acknowledging a `done`** (clicking the session) sets it to `idle` locally and calls `POST /api/agent/ack` with that `turn` (`agent_status.ack_session`, browser session only; a newer completion is not cleared). The server keeps `done` for 30 minutes otherwise, and the next snapshot would turn the local `idle` back into `done` + an unseen mark.
- Self-report (`fsh pane report`) and screen-detection placeholder entries (`pane:<name>`) are used only for sessions with no hook owner; a hook claiming the session drops the placeholder. `GET /api/agent/status` `all` and the `/ws-agent` snapshots leave out non-owner entries of owned sessions (`agent_status.visible_state`).
- **Waiting is sticky.** Claude `AskUserQuestion`/`ExitPlanMode` raise `waiting` at PreToolUse (measured on Claude Code 2.1.318: a default-mode Bash approval sends PreToolUse → PermissionRequest → Notification while it waits, then PostToolUse after the answer and Stop; bypass mode sends no PermissionRequest and no Notification). The entry remembers which tool call (`tool_use_id`; PermissionRequest inherits the preceding pre's) and which agent (`agent_id`, a subagent) made it wait. Only a pre/post — or a `PostToolUseFailure` (server event `post_failure`, which Claude Code sends instead of PostToolUse when the tool errors or the question is rejected after starting) — from the same agent and the same call releases it, or the next prompt, Stop, human input, the screen's exit pattern or the TTL. Without ids (CLIs that do not send them, screen-made waits) the main agent's next pre/post releases it. Subagent pre/post never change the main state, so a background subagent cannot revive a finished session; a subagent's PermissionRequest still raises `waiting`.
- **Resume keeps recorded permissions, including OFF.** Claude owner hooks store profile-root/native-ID-scoped modes with event timestamps (`session_catalog/permission_modes.py`, `scoped_permission_modes`). Explicit `default`, `acceptEdits`, `plan` and `bypassPermissions` override later global defaults; unscoped records alone are insufficient. Codex reads the last native `turn_context` from the original source, restoring approval policy, sandbox details and reviewer (`session_catalog/execution_policy.py`). Missing, ambiguous, corrupt or unsupported policy refuses launch; the CLI's unrecorded changes cannot be inferred. See [terminal](terminal.md#durable-catalog-and-conversation-archive) for limits. Separate from delegation, where a child never inherits its parent's bypass.
- **Who sent the hook.** `agent_hook.sh` sends its own pid (`hook_pid`) and the time it received the event (`ts`, ns). While the request is open, `server/hook_identity.py` reads the process table once: skipping shells upward from the hook gives the agent process; if the pane's `pane_pid` is not among its ancestors the pane claim is `foreign` (dropped — a daemon or another terminal); if `~/.claude/sessions/<pid>.json` is a terminal interactive session (`entrypoint: "cli"`) with the hook's `session_id` it is `ok`; otherwise it is `ok` only when the agent leads (or sits under shells that lead) the tty's foreground process group, else `child`. Measured shapes: the interactive Claude is the pane shell's child and leads the foreground group; Bash-tool commands and hooks run in their own tty-less groups; MCP servers inherit Claude's group; `claude -p` runs are recorded in transcripts with `entrypoint: "sdk-cli"` (seen on Claude Code 2.1.312 on this Mac; the session files written by interactive runs carry `kind: "interactive"` and `entrypoint: "cli"`). A session file alone would let a Bash-tool `claude -p` take the pane over — hence the entrypoint check). `ok` takes ownership at once, even from a busy owner left behind by a crash; `child` can never take an owned session; `unknown` (old hooks, `ps` failure) keeps the status-based rule. The response carries `identity`. A hook from a background Claude session (`CLAUDE_JOB_DIR`) is not sent at all, and an event older than the newest one applied to that entry (`ts`) is dropped.
- **Claude hooks without a pane are not attributed by cwd.** A Claude hook runs under the pane's shell, so no `TMUX_PANE` means a Claude outside tmux (desktop app, IDE, another terminal); attributing it by cwd would land its state on an unrelated FarShell session sharing that cwd. `fsh pane report` keeps the cwd fallback.
- **Tmux changes.** The tmux hook (`/api/tmux/kick`, also fired on `client-session-changed`) runs `deps.on_tmux_change`: entries learn the tmux session id (`$N`) and follow a rename; entries of a closed session are retired, so a new session reusing the name does not inherit them (`agent_status.reconcile_sessions`). A web PTY whose tmux client moved to another session (`detach-on-destroy off`, `switch-client`, `prefix s`) has its screen detection, interrupt phrases, human-input release and inline-approval tokens attributed to the session it now shows (`deps.tmux_for_pty`), and its detection window is cleared; the frontend's tab/PTY pairing (`session_store`) is left alone. A rename made inside tmux (`prefix $`, `tmux rename-session`) is told apart from a move by the session id the PTY was last seen on (`deps._pty_tmux_uid`): the id is still alive under another name, so every web session record holding the old name is moved to the new one (`deps._follow_rename`, as the web rename does; a custom web label is kept). `GET /api/sessions` applies the tmux state once before it drops a web session whose name is missing, so a rename no longer destroys the PTY. Tests: `server/tests/test_tmux_rename_follow.py`.
- **Claude interrupt guard.** `detect/claude.toml` `interrupt_stale_after = '^\s*⏺'`: an `Interrupted · What should Claude do instead?` line followed by an answer/tool line is a redraw of a past turn, not a new interrupt.
- **Codex title.** Codex prefixes the terminal title with `[ ! ] Action Required` (blinking with `[ . ]`) whenever it needs an answer (observed on Codex 0.164.0: the pane title alternates `[ . ]` and `[ ! ] Action Required` while an approval waits). Every agent-name check (5 s, only while a browser is connected) reads the pane titles: a working Codex owner with that title becomes `waiting` (kind `question`), and a wait during which the title was seen ends when it disappears — `working` if the title shows a spinner, otherwise `done` (a decline or ESC sends no hook). A wait whose title was never seen is not released by the title, so a Codex with titles turned off keeps the hook rules.
- **Tool input stays on the server.** The hook's `tool_input` (a Write's whole content, an Edit's strings, a Bash command that may carry a token) is kept as the private `_input` and never leaves through `/api/agent/status`, `/ws-agent` or the peer relay. Clients get `summary` instead (`agent_status.tool_summary`): for Read/Edit/Write/MultiEdit/NotebookEdit the path relative to the entry's `cwd` (only the file name when it is outside), for Bash the program name alone (leading `VAR=value` and every argument dropped), otherwise `null` — Codex tool inputs are not measured, so nothing is guessed. A new prompt clears `tool`, `last_tool` and `summary`, so the previous turn's tool does not show as the current one. A subagent's permission request raises `waiting` but leaves the main agent's `tool`/`summary` alone. Tests: `server/tests/test_agent_status_summary.py`.
- **What another Mac receives.** Every place an entry leaves the server — the `/ws-agent` snapshot, heartbeat and events, and `GET /api/agent/status` — goes through `agent_status.public_entry`, and a connection opened by a paired Mac through the relay (`scope["vt_relay"]`, set only by `routes/peer_relay.py`) additionally through `agent_status.remote_view`, which drops `LOCAL_ONLY_FIELDS`. `/ws-agent` therefore sends per group (local sockets, relayed sockets) instead of one message to everyone. The policy: text that is not on screen never leaves (`_input`); the user's own words are local only — `last_prompt` (the last instruction a person typed, first line ≤200 chars; delegation tasks, delegation results, agent messages and system tags are skipped by the shared rule in `server/human_prompt.py`, which the conversation archive also uses) and `last_prompt_at` are in `LOCAL_ONLY_FIELDS`; other fields follow what the peer's grant already shows on the terminal. Tests: `server/tests/test_agent_remote_view.py`.
- **Immediate push.** Transitions outside a hook request — screen detection, interrupt phrases, input release, TTL, retirement — go out at once as `agent_event` with `event` = `screen`/`interrupt`/`ttl`/`ack`/`release`/`rename`/`title` and `resolved_by: "server"` (`agent_status.subscribe`). The 15-second `agent_status_sync` stays as the safety net. The frontend (`agent/state.js`) recomputes a session from all its entries on every event, the same rule as the snapshot, instead of overwriting it with the one entry the event carried.

### Measurements: release paths, reject/ESC, per-CLI results

The release-path table, the terminal-reply root cause (DA1/DA2/XTVERSION/OSC 10/11), the reject/ESC findings and the per-CLI measurement table moved to [`session-view-measurements.md`](./session-view-measurements.md) (that file is canonical; this one keeps the rules). Rules in one line each: input made only of terminal protocol replies (`server/terminal_reports.py`) never releases `waiting`; an `interrupt` screen phrase (`detect/<cli>.toml`) ends `waiting`/`working` as `done`; detection runs on ANSI-stripped text.

### Claude Code and Codex hooks

`server/agent_hook.sh` is the shared entry point (it posts over the unix socket when one exists, else with the machine token; it never fails or blocks the agent either way). Claude Code posts its tool, permission, prompt, stop, subagent and session events;
Codex posts prompt, permission, tool, stop, and session lifecycle events while adding
`agent: "codex"`. Both drive status badges and prompt-queue auto-feed. The `stop` event of either CLI reports completion to the server; the session's voice policy decides whether it is spoken. `tts_hook.sh` only forwards to ntfy, and only when `VT_NOTIFY_URL` is set.

**Turn checkpoints ride on these events and change nothing about them.** `agent_event` hands `session_start`, `prompt`, `pre` and `stop` to `checkpoint_jobs.on_agent_event` *without waiting* after `on_event` has answered (the hook response, its content and its time are unchanged; no new hook is registered, `PermissionRequest` stays unused, and the server still never writes agent settings). Only events `on_event` accepted count: a child's or retired session's event (`state` None), a sub-agent (`agent_id`) and a release are ignored. Git work runs in the `ckpt` pool for repositories switched on in `checkpoint_store` only. Details: `docs/ref/worktree.md` «Agent turn checkpoints».

**Codex session attribution** (`server/codex_threads.py`): Codex runs hooks in a shared app-server daemon, so they carry
the `TMUX_PANE` of whichever TUI first started it (openai/codex#48500). That pane is ignored unless the hook process is
verified to run inside it (`codex --no-daemon`; see «Session owner and waiting release»). Otherwise the first rule that
leaves exactly one pane running `codex` wins (`resolved_by`):

1. `thread-title`: the pane title shows this conversation's name. Codex writes `<name> | <project>` to the terminal title and
   `{id, thread_name}` lines to `<CODEX_HOME>/session_index.jsonl` (read-only, `fsguard.codex_index_path`: the default Codex
   home or a managed profile only). The name must equal a whole ` | ` segment; a long name is cut to 45 characters + `...`
   and matches with at least 40. A name shared by several conversations, or equal to the folder name, is no evidence.
2. `bound`: the pane it was already bound to, unless that title shows another conversation.
3. `thread-argv`: the pane's process is `codex resume <this id>`.
4. `cwd`: the only Codex pane in that folder.
5. `elimination`: the only pane left in that folder after dropping those whose title shows another conversation. It is a
   guess: shown on screen, but it never drains the queue, reports a delegation or speaks (`_weak_bind`).

Otherwise the event stays unattributed (`ambiguous`), which is better than typing a queue item into the wrong agent.
Only `thread-title` (or a verified pane) takes a pane from another conversation; this is how `/new` and `/resume` are followed,
since the old conversation's SessionEnd comes only after 30 idle minutes. Measured on 0.180.0: `/new` drops the old name from
the title within 0.6 s, and a new conversation gets its name about 3-5 s after the first prompt. A prompt that could not be
placed is therefore re-resolved 2, 5 and 15 s later (`_codex_recheck`, event `bind`); this corrects state only and never
replays the queue, delegations or speech. Both formats are undocumented Codex internals: if they change, rules 2-5 remain.
Attribution is logged only when it changes, never with the conversation name.

Register both with `fsh hooks install` (idempotent, preserves other hooks, and backs
up the changed config files). `fsh hooks status` and `fsh doctor` report the Claude Code and Codex event sets separately.

**Writing other tools' config files (`server/config_io.py`).** Hook install/uninstall
and the MCP writers share one write path. It writes through symbolic links (the file at the end
of the link, so a dotfiles repo or a per-account config folder that links a shared file keeps
its link), keeps the file's mode, `fsync`s before the rename, names its lock after the real file
(a link path and the real path take the same lock), and re-checks the file's mtime/size just
before writing: if Claude Code or Codex changed it after we read it, nothing is written and
the command says to retry. The lock is advisory — Claude Code does not honor it — so the
re-check narrows the window, it does not close it. A file with other hard links is refused,
because a rename would split the names and an in-place write is not atomic. CRLF and BOM are
not preserved (native Windows is unsupported; a BOM file fails to parse and is refused, not
damaged).

**`~/.codex/hooks.json` duplicates:** the Codex desktop app's "import Claude
settings" copies Claude's FarShell hooks into `hooks.json` (`agent_hook.sh pre|post|
permission|stop|session_start claude`, plus untagged `session_end`/`prompt`). Codex reads
both `config.toml` and `hooks.json`, so every Codex event reaches the server twice, one of
them tagged `claude` — which mislabels the agent and bypasses the cwd attribution above
(it only applies to `agent == "codex"`). FarShell never writes `hooks.json`, so anything
`codex_hooks.find_foreign_farshell_hooks()` finds there is a foreign copy. `fsh hooks status`,
`fsh hooks install` (one line) and `fsh doctor` warn about it (a warning, not a failure);
`GET /api/hooks/status` carries `tools.codex.duplicates` (`count`, `events`). The fix is
`fsh hooks dedupe [--dry-run]`: removes only `agent_hook.sh` entries, keeps other hooks,
prunes emptied groups/events, writes `hooks.json.vtbak` once and the file atomically with
its indentation preserved; idempotent. A broken `hooks.json` is left untouched.

**Copies inside `config.toml` outside the managed block:** an install from before the
`# >>> farshell:hooks` markers, or a hand copy, can leave FarShell hooks in `config.toml`
outside the managed block. Codex runs both, so each event reaches the server twice, while
`plan_text` still reports `ok` (the wanted command is present). `codex_hooks.find_config_duplicates()`
finds them line by line (`[[hooks.<event>.hooks]]` tables with an `agent_hook.sh` command outside
the markers); `codex_hooks.py config-duplicates` prints them in the `duplicates` format.
`fsh hooks status` lists them, `fsh hooks install` warns in one line, `fsh doctor` adds a
`Codex config.toml` warning, and `GET /api/hooks/status` carries `tools.codex.configDuplicates`
(`count`, `events`). A warning, not a failure. `fsh hooks dedupe [--dry-run]` removes them too
(after `hooks.json`): a group whose hooks are all FarShell's goes as a whole, a mixed group keeps the
other hook; the managed block, other settings and Codex trust records stay. The result is parsed and
compared before writing (anything else changed -> refused, file untouched); `config.toml.vtbak` is
the backup.

**Codex trust records survive install and uninstall.** Codex stores hook trust as
`[hooks.state]` / `[hooks.state."<hook id>"]` tables and may write them right after the hooks
tables — inside the managed block, above `STATE_BOUNDARY`. `apply_install` rewrites everything
above the boundary, so it now first moves those tables below the boundary (tables already there
win; nothing is declared twice), and `apply_uninstall` keeps every state table when it removes the
block. Before this, a reinstall deleted all trust records, including those of other hooks
(`hooks.json`, plugins, other projects), and Codex treated those hooks as unreviewed.
**Register `agent_hook.sh stop` only, never `tts_hook.sh` directly** — `agent_hook.sh` already calls it for `stop`, so registering both sends each ntfy notification twice.

- Speech: `server/voice_sessions.py` applies session policy, output ownership and serial playback; `voice_completion.py` extracts Claude/Codex final responses.
- Hooks stay installed for status/queue regardless of whether session TTS is enabled.
- No automatic server-side speech when a browser disconnects or the server is unavailable.
- Configure current-session voice in Settings; see [voice.md](voice.md).


```bash
# Check ntfy delivery (the script does nothing unless VT_NOTIFY_URL is set)
echo '{"transcript_path":"/tmp/test_transcript.jsonl"}' | VT_NOTIFY_URL=<url> ./server/tts_hook.sh claude
```

### Hook aggregation (current behavior, no merge step)

Each matched hook group is a separate subprocess started by Claude Code/Codex; a hook the user
registered for the same event runs alongside ours and its decision handling stays inside the CLI.
`POST /api/agent/event` only hears from `agent_hook.sh`. The installers (`claude_hooks.apply_install`,
`codex_hooks.apply_install`) keep user hooks and leave exactly one FarShell registration per event,
so repeated `fsh hooks install` never stacks copies. There is no merge step: `agent_status.on_event()`
writes the in-memory entry directly and a repeated call overwrites the previous fields (last-write-wins).
`SessionStart` matches `"startup|resume|clear"` (not `compact`, which the server also ignores);
`PreToolUse`/`PostToolUse`/`PostToolUseFailure` use matcher `"*"`, so a user's tool-specific hook fires alongside ours.

### Hook health check (read-only)

`server/hook_health.py` keeps checking that the hooks are **still** registered correctly — the manual `fsh hooks status` /
`fsh doctor` / Settings → About only help when someone looks, and a broken hook fails silently (the status badges, queue
auto-feed and TTS just stop; a gstack setup once wrote a vanishing `runtime-*` path into `settings.json`).

- **When.** Once at server start, every 10 minutes, and at once when the `stat` stamp of `~/.claude/settings.json`,
  `~/.codex/config.toml` or `~/.codex/hooks.json` changes (a 5 s stamp poll). `VT_HOOK_HEALTH=0` turns the periodic check and
  the alerts off (`GET /api/hooks/status` then reads on every request, as before).
- **How.** The read-only plan functions `claude_hooks.plan` / `codex_hooks.plan_text`, run in the dedicated `hooks` pool
  with an 8 s deadline (`docs/ref/reliability.md`). Per CLI: `ok`, `missing` (events not registered — `fsh hooks install`),
  `mismatch` (registered with another path or script; `transient` when the path contains `runtime-`), `unreadable` (broken
  JSON/TOML or no permission) or `absent` (no settings folder — the CLI is not used, not a problem). A read that misses its
  deadline keeps the previous result and never counts as a fault.
- **Alerts.** Only when the per-CLI state or the list of affected events **changes**: a content-free `hooks_health` event on
  `/ws-workspace` (CLI name, state and event names — no paths or settings values). The status bar shows a pinned
  Hook check needed (훅 점검 필요) chip (next to the agent chip, `frontend/js/shell/hud-data.ts` `hooksChip`) that disappears when the hooks are
  healthy again; clicking it opens Settings → About (정보 및 진단), which says why and points at `fsh hooks install`. That screen shows a one-line summary with the last check time, a two-column table per CLI (fine rows are quiet grey checks, only problem rows are amber-tinted; on a phone only the problem rows are expanded and the fine ones fold behind a button), and — when something is wrong — the `fsh hooks install` command in a code box with a copy button. Web Push is **off by
  default** (`VT_HOOK_HEALTH_PUSH=1` sends one push on an ok → problem transition). The first result after start is a baseline
  and alerts nobody.
- **`GET /api/hooks/status`** is served from the checker's cache while the settings files are unchanged; its old shape is kept
  and `health`, `checkedAt`, `monitor` are added ([`API.md`](../../API.md)). `fsh doctor` prints the server's last check time.
- **No auto-repair, on purpose.** The server never writes `settings.json`/`config.toml` (`AGENTS.md` contract 16): it would race
  with the user, gstack and clauth, give a remotely reachable process write access to agent settings, and revive hooks the
  user removed deliberately. Fixing is the user's `fsh hooks install` (or `fsh sync`). Tests: `test_hook_health.py`
  (including a static guard that the module calls no write function).

## Agent-to-agent messages

One agent sends a message to another agent's tmux session, on this Mac or a paired one.  The pieces are an MCP server, peer delivery, a store and a CLI; nothing in `frontend/js` calls the message endpoints (the prompt queue panel only shows the queued item, with an «unverified» tag — below).

- **Delivery is a queue item** (`server/agent_msg.py` → `queue_store.add(..., source={"agentMsg": id})`). Typing into a pane at an arbitrary moment either lands mid-task or gets **consumed as an approval answer**; the queue already refuses both (stop hook only, never into `waiting`, safe_mode, one at a time). One addition: if the target is **known** idle/done (`agent_status.known_status_for_session` — unlike `status_for_session` it returns None for "no entry"), it is drained after the grace period, because no stop hook will come. Unknown state is never guessed; it stays queued for `fsh queue run`. `queue_runner.drain_once` reports back so the message becomes `delivered`/`blocked`.
- **Sender identity is resolved, not claimed.** `/api/agent/message` runs the hook's 3-step `pane_resolve` on the caller's `$TMUX_PANE`; the remote side takes the sender host from the signed grant. The reply address in the header comes from there.
- **With `VT_AUTHZ_ENFORCE=msg` the sender is the authenticated caller** (socket peer pid / verified pane), body claims are ignored and an unverifiable caller gets 403 `identity_unverified`. Messages between a delegation parent and child, or between siblings (open delegations), go through, and so does a pair a person allowed. For any other pair the **receiving session's policy** decides (「공유 및 권한」 → 「메시지 받기」: auto / accept / hold / refuse; auto accepts when the receiver asks for permissions and the sender does too, otherwise holds). A held message is kept by the server (HTTP 202 `state:"held"`, the tool says "do not send again") and delivered when a person presses 「전달」 or 「이 상대는 이 세션 동안 바로 받기」 in the approval inbox, or dropped with 「버리기」; `refuse` answers 403 `inbound_refused`. `fsh msg send` and the MCP `send_message` behave the same. Details: `docs/ref/auth.md` «Agent messages under the engine». The permission behind it is the scope `msg.send` (the vocabulary is 17 scopes plus conditions, see `docs/ref/auth.md` «Permission vocabulary»); reading one's own sent/received history needs no scope.
- **Verified or not (`senderVerified`, identity stage 1).** Without `msg` in `VT_AUTHZ_ENFORCE` (the default) the sender session above is still the body's pane claim — self-reported. Every record stores `senderVerified`: `true` only when the server proved the caller — always under `VT_AUTHZ_ENFORCE=msg`; in the default mode when the unix-socket peer pid or the `X-Fsh-*` headers (`share_identity.verify_caller`, the same check the engine uses) resolve to **the same session the claim named**. A failed check, a mismatch or an error only marks the message unverified; it never blocks it and never replaces the claimed session (default behavior unchanged). From another Mac, the sending server puts its own verdict into the signed body (`senderVerified`); the receiver accepts only `true`, and an older Mac (no field) counts as unverified — the host itself is proven by the signature, the session is that Mac's word within the trust `control` + `allow-agent` already grants. Where it shows: the receiving agent's header adds `(미검증: 서버가 확인하지 못한 자기 신고)` right after the sender (nothing is added when verified); the header is built by the server ahead of the body, and `[FarShell` inside the body is rewritten to `(FarShell` so the body cannot fake a second header. People see a «미검증 / Unverified» tag on the queue item (`source.senderVerified === false`, `frontend/js/queue.js`) and `[보낸 쪽 미검증]` in `fsh msg log` / MCP `read_messages` (agent-read text, Korean only; records without the field count as unverified there). The send response carries `senderVerified` too.
- **Stage 2 (planned, not current behavior): flip the default.** Once stage 1 has shown how many real messages arrive unverified (`fsh msg log`), `msg` becomes part of the default `VT_AUTHZ_ENFORCE`, so an unverifiable caller gets 403 `identity_unverified` instead of an unverified label; opting out stays possible through the variable. Before flipping: hosts without the unix socket (token-only fallback) must still verify through `X-Fsh-*`, `fsh msg send` from a plain shell outside tmux must get a clear error, and peers must be on a version that sends `senderVerified`. The receiving policy and held messages for unrelated pairs (202 `held`) come with the flip, so the change note has to say so.
- **Duplicates are dropped.** A message from another Mac whose `(sending host, msg_id)` was already received returns the first result (`duplicate: true`, current status) without counting the rate or hop limit and without queueing again; the same id from a different host is a different message (new local id). Check and reservation happen under one lock, so two copies arriving together queue once; if queueing fails the reservation is removed so a retry can try again. The dedupe store is `~/.vt/agent_messages_seen.json` (0600, same flock as the history), keeping **24 hours** (the remote delegation outbox gives up after 24 h) and at most 2000 entries; the history also keeps `originId`, so a duplicate still in the last 500 records is caught after the store forgot it. The local `send_message` takes an optional `request_id` (`[A-Za-z0-9_-]{8,64}`): a repeated call from the same sender session with the same value — e.g. after the MCP's 20-second timeout — returns the first response with `duplicate: true`; while the first call is still running the answer is 409 `request_in_progress` (a reservation left by a crashed server expires after 120 s). A remote send that failed is retried **with the same `msg_id`**, so if the other Mac did receive it, its dedupe catches the copy. `spawn_session` has no `request_id` yet.
- **Receiving from another Mac needs `control` plus `fsh host allow-agent <id>`** (`grant.agentMessages`). Making another Mac's agent do work is remote execution; `control` alone must not open it silently. The body is covered by the signature hash.
- **Ping-pong guard**: hop limit 10 per conversation, counted from the receiver's own records as well as the sender's claim (the larger wins); 20/min per sending host.
- **The header** tells the receiving agent the text came from another agent, with `reply_to`/`to` for the answer. The body is flattened to one line — the queue submits with Enter, and a multi-line body would be split into several prompts.
- **`fsh mcp`** (`server/mcp_farshell.py`) is a dependency-free stdio JSON-RPC server. Message tools: `list_agents`, `send_message`, `read_messages`. Session-sharing tools: `list_shared_sessions`, `read_session`, `send_to_session`. Delegation tools are described below; `whoami`, `request_access`, `list_my_grants`, `lease_*`, `pair_*` and `browser_*` are offered only when the matching feature is enabled. It only calls the local FarShell API — over the unix socket first (`~/.vt/run/fsh.sock` on the default port, `fsh-<port>.sock` otherwise; the server identifies the caller by peer pid; see `docs/ref/auth.md` «Unix socket»), falling back to the machine token (`~/.vt.env`, else env) when there is no socket — and, for the sharing tools, also sends `TMUX_PANE`/`TMUX`/its pid as `X-Fsh-*` headers so the server can verify which tmux pane it runs in. `fsh msg` exposes the message tools for shells and agents without MCP (the sharing tools are MCP-only).
- Automatic delivery works for agents with lifecycle hooks (Claude Code, Codex). Others (aider, agy, …) receive the message but it is fed manually.
- **Text and Enter are separate calls.** `tmux_target.send_to_tmux` pastes the text (`load-buffer` then `paste-buffer -p`, bracketed paste) and presses Enter with its own `send-keys` call. Sent in one burst, Claude Code reads the input as a paste and takes the Enter as a newline, leaving the message unsubmitted in the input box. This applies to the plain prompt queue, voice input and `/api/peer/input` with `enter` as well. `type_to_tmux` types with `send-keys -l`, so a text that equals a key name (`Enter`, `Up`) is not pressed as that key.
- **Replies are marked as replies.** A reply carries a different header ("답장 … 다시 답할 필요가 없습니다"); only requests tell the agent how to answer, so a reply is not answered again. The hop limit is the backstop.
- **A fresh agent receives queued messages.** `SessionStart` (startup/resume/clear) marks the session idle and drains **only items that name that session** (`targeted_only`) — untargeted queue items belong to whichever agent stops first. This needs the `SessionStart` hook: run `fsh hooks install` (or `install.sh`) to register it.

## Agent delegation (MCP)

An agent hands work to a **sub-session** it creates and gets the result back as a queue item. Code: `server/delegation.py`, `server/routes/delegation.py`; endpoints: `API.md` «Agent delegation».

- **Tools** (`fsh mcp`): `spawn_session {task, title?, agent?, cwd?, worktree?:{branch}}`, `send_to_child {delegation, text}`, `close_delegation {delegation}`, `report_back {outcome, summary}`, `list_delegations`. `tools/list` asks the server for the caller's role: a sub-session never sees the spawn/send/close tools, a non-child never sees `report_back`.
- **Ownership lives in `~/.vt/delegations.json` only** (0600, flock). Each record pins parent and child by `#{session_id}:#{session_created}` (the same key `share_identity.verify_caller` returns), so a renamed session keeps its delegation and a re-created session with the same name does not inherit it. The tmux options `@fsh_parent` / `@fsh_delegation` are display hints — an agent could rewrite them, so no check reads them.
- **Permissions under the engine** are two scopes with conditions: `deleg.spawn` (the spawn quota below) and `deleg.control` with `role=parent` (send, close) or `role=child` (report). The ledger decides who is parent/child; the engine's grants are derived from it. The CLI/service callers are the `local` principal and may only close.
- **Limits** (all enforced in `check_spawn`, inside the store lock): depth 1 (a session that was ever a child cannot spawn), 3 open (running/reported) children per parent, 5 spawns/min server-wide, `VT_AGENT_SPAWN=0` turns the feature off. Refusals tell the model not to retry.
- **Limits on a child.** Its grants are the parent's grants intersected with the request, minus what is never inherited (browser JS/sensitive, session management, relay, `authz.admin`, `pair.manage`, raw input); it keeps `authz.request`, and its requests record the delegation id. The parent/child edge in the ledger cannot be changed after spawn, and only the strict parent controls a delegation (details: `docs/ref/auth.md` «Child limits and ownership integrity»).
- **Launch.** The server picks the command: `command claude --permission-mode default` or `command codex --sandbox workspace-write --ask-for-approval on-request`. `command` skips shell aliases, so a user alias that adds `--dangerously-skip-permissions` does not reach the child; the parent's bypass mode is never inherited. The task goes in as a targeted queue item (not a CLI argument — that would show in `ps`), with a footer asking the child to call `report_back` once; the child's `SessionStart` hook drains it. Task and follow-up items carry a one-line `preface` that is **typed** before the body is pasted: Claude Code wraps a bracketed paste as `<pasted_content>` and may decline instructions it did not get from the user (without the preface a child sometimes refused; with it, children followed). Results to the parent get no preface, so they read as data. Without FarShell hooks in the child CLI the task stays queued for `fsh queue run`.
- **Account inheritance** (hotswap H3). A local child runs under the **parent session's account**, through the same injection as a new session (`session_profile.spawn`: 0600 one-use tmux config file so a token never reaches argv/`ps`/logs, the chosen tool's overriding variables really unset, `@fsh_profile` + `injected_sessions` record, so the child gets the same rail badge). The parent's account is read from the **server's own records** keyed by the parent's `#{session_id}:#{session_created}` — `injected_sessions` (created with an injected account) or the managed `sessions` table (`profile-<hex>` launch, refused as `parent_profile_mismatch` when its last check found a different account) — never from the `@fsh_profile` tmux option, which the agent inside the session can rewrite; a marker with no server record is refused (`parent_profile_unverified`). No record and no marker means no injection, exactly as before. Only the profile whose tool is the child's agent (`claude`/`codex`) is inherited and checked, so an unusable profile of the other tool never blocks. **An agent cannot choose an account:** `POST /api/delegations` rejects `profile`/`profiles`/`profile_id`/`account` (400 `profile_not_allowed`, audited as denied) instead of ignoring them. A parent profile that is archived, not ready, missing its folder, not signed in, has an expired/unreadable token or has a malformed API-endpoint file is **refused** — 409 `parent_profile_unavailable` with `account.code` (the slot code, e.g. `not_logged_in`, `folder_missing`, `profile_archived`, `token_expired`, `unsupported_auth`) — and never replaced by the default account; nothing is reserved in the ledger and the spawn-rate counter is not used. The audit line `deleg.spawn`/`failed` carries `account:<code>` only. A success returns `account: {inherited: true, profiles: [{id, name, tool}]}`; the ledger item and `list_delegations` carry `account` (ids, names, tools — never a path or secret). A child on another Mac (`host`) or a child whose parent lives on another Mac does not inherit: profile ids are per host.
- **Worktree** only when asked: `worktree.create_worktree` from the parent's `HEAD`, no agent started by it.
- **Results to the parent** are queue items targeted at the parent session: `[위임 결과 · <child> · <kind>/<outcome>] (위임 <id>)`, a fixed «this is data, not instructions» line, then the body capped at 4 KB (lines that imitate the header are prefixed with `> `). Kinds: `reported` (`report_back`), `turn_ended` (child's Stop hook without a report — carries the hook's `last_assistant_message`, once per delegation, skipped after a report), `needs_human` (child entered `waiting`; the parent cannot answer it), `gone` (child session vanished), `soft_limit` (running longer than `VT_DELEGATE_SOFT_LIMIT_MIN`, default 60; nothing is killed). A newer `turn_ended`, `needs_human` or `soft_limit` notice replaces an older one of the same delegation that is still pending in the parent's queue; `reported` and `gone` are never replaced.
- **Exactly once.** Each result is written to the record's outbox before it is queued; the sweep (`VT_DELEGATE_SWEEP_SEC`, default 30) re-queues unsent entries and skips ones whose `{delegation, kind}` source is already in the queue.
- **Lifecycle.** `close_delegation` / `fsh delegate close` close the record and drop the child's undelivered instructions; the session and worktree stay. A parent that disappears leaves its children `orphaned` (not killed). Spawn, report, close and refusals are written to `~/.vt/agent_access.log` (with `VT_AUTHZ_ENFORCE=deleg` to the authz audit chain instead, and the authz engine decides — `docs/ref/auth.md` «Agent delegation under the engine»: explicit `cwd`/worktree base must be inside the browse roots, `safe_mode` blocks spawning, `fsh delegate close` goes through the server as the `local` principal named `cli`).

## Agent session sharing (MCP)

The user shares an ordinary tmux session (nickname + `read`/`readwrite`) and the agent can read it and, if allowed, type into it.
**Agents never create or close sessions the user made** — shared sessions stay under the approval flow below. Agents can create their own sub-sessions through delegation (see «Agent delegation (MCP)» above). Design, identity check, approval rules, limits and the known gaps: `docs/ref/terminal.md`
«Agent-shared sessions»; endpoints and the `agent_share_request` event: `API.md`; the human-only boundary: `docs/ref/auth.md`.

- Tool descriptions say the same thing to the model: only shared sessions work, the first use needs the user's approval (repeat the
  same call once approved — the tool returns `사용자 승인 대기 중` for a `202`), shared sessions cannot be created or closed by the agent (sub-sessions are delegation's job).
- `read_session {nickname, lines?}` → last lines of the pane (default 200, max 2000, 64 KB). `send_to_session {nickname, text, enter?}` →
  one line, literally; `enter:true` presses Enter. No newlines/control characters (several commands = several calls); refused while an
  agent CLI in the target is `waiting` or `working`.
- `list_shared_sessions` shows each session's nick, mode, state and **my** read/write status (`granted`/`pending`/`denied`/`none`/
  `unavailable`); it never shows session names or folders.
- The `agent_status` states are only known for sessions with hooks. A plain shell has no state, so sends to it are allowed.
- With `VT_AUTHZ_ENFORCE=peer` the five tools `read_session`, `send_to_session`, `list_shared_sessions`, `spawn_session` (needs `deleg` too) and `list_delegations` get an optional `host` argument (a host id): the call goes to that Mac's `/api/peer/v2/*` with this agent vouched for by a signed obo, and a person on that Mac approves (202 → «call again»). `tools/list` only shows `host` when `whoami` reports `features.remote`; with the flag off the tool definitions are unchanged. See `auth.md` «Other Macs, grant based».


- With `VT_AUTHZ_ENFORCE=browser` the MCP server also offers isolated-browser tools — `browser_list_adapters`, `browser_open`, `browser_navigate`, `browser_snapshot`, `browser_screenshot`, `browser_click`, `browser_type`, `browser_close`, `browser_tabs`, `browser_handoff`, and `browser_eval` only for an agent that holds `browser.js`. They appear only when `whoami` announces `features.browser` and the agent holds `browser`; elements are addressed by the `e1`… numbers from `browser_snapshot`. Rules and limits: `docs/ref/auth.md` «Browser broker» User-profile attach and downloads are not offered.

### MCP refresh and source tracking

- Each setting entry carries `source_id`, the file revision, the original hash, the owner, whether it is writable,
  the setting state and the effective precedence. A same-name definition in OpenCode is shown as a source that takes
  part in field merging. JSONC and extra-directory definitions are read-only.
- Library (보관함) import, source refresh, deployment and sync are applied only after you review a single-use plan of 300 seconds
  kept on the server. The original commands, arguments, URLs and credential values are never included in the preview response.
- New deployment is off by default. Claude deploys to the global or non-shared project settings (`~/.claude.json`) and never writes to the shared `.mcp.json`. agy supports global only.
  Credential references and extra fields whose meaning can't be preserved are refused for replication.
- Source tracking can be turned on selectively, only for targets that FarShell deployed. A lookup
  detects source changes, but a write happens only after the user confirms the preview. A direct edit of the target
  stops with `diverged`. Right before applying, the source and target revisions are re-checked inside the target lock.
  flock is a cooperative lock, so it can't stop outside writers that don't honor it (Claude Code itself included).
  Instead of blocking, it re-checks mtime and size right before the swap and re-reads after the swap
  to verify the intended state, and reports `unknown` if the verification fails.
- The config being on/off (On (켬)/Off (끔)), the independent check and the real CLI run state are separate things. In the independent HTTP check, 401/403 means
  authentication is required, and the initialize response format is verified. Redirects and oversized responses are refused, and
  the SSE check is shown as unsupported. The response's actual run state (`runtime_state`) is always `unknown`.
- MCP names in a plugin bundle are shown read-only under the plugin. Two-way sync of authentication, plugin
  installation and skill installation is not performed.


## Native subagents

Native CLI children appear below their parent in the expanded desktop rail; Fleet shows
a count chip. These are read-only records, separate from delegated tmux sessions. A row shows name, state and elapsed time only — the child's current tool is not drawn (it appears and vanishes with every call, so it flickered); the record still lists tool calls.

Records open in the **Task history (작업 기록) window** (`history/session-record.js`, redesign phase 6), which merges the session record and the
subagent record that used to be two windows. Left (460): the session — status, Resume (이어서 시작) · Stop execution (실행 종료) · Rename (이름 변경) · Archive session (세션 보관) ·
Delete (삭제), linked conversations, delegation (parent / delegated children with their report state), internal subagents, run history.
Right: the selected internal subagent (polled transcript, `panels/subagent-viewer.js` `mountSubagentTranscript` +
`subagent-poll.js`) or delegated session (its latest linked conversation from the conversation archive, plus the report text when
opened from View report (보고 보기)), filterable by kind (All (전체) / Prompts · answers (지시 · 답변) / Tools only (도구만)), with Refresh (새로고침). Every entry point opens the same window
and only preselects the right side: row menu Task history → the most recent subagent, else the most recent delegated child;
child row View report → the parent's record with that child selected; View transcript (기록 보기) on a subagent row → that subagent; the internal
chip → the first working subagent. The separate 「서브에이전트 기록」 / Inside the agent (에이전트 내부) windows (`#vt-subagent`) are gone.
Catalog routes are direct-host only, so while viewing another host the left side shows the name and internal subagents only.
All record text (instructions, responses, tool calls/results, titles) is inserted as literal text.
Thinking/reasoning is excluded by the server. API details live in [API.md](../../API.md#native-subagent-transcripts).

`fsh hooks install` registers Claude SubagentStart/SubagentStop/StopFailure/TeammateIdle
and Codex SubagentStart/SubagentStop in addition to the existing hooks. Running CLI
sessions may need restarting and Codex may require hook trust review. Configuration
registration does not prove that an installed CLI version emits every event.

The server keeps at most 32 children per parent in memory. Done/failed rows expire one
hour after ending; idle rows expire one hour after becoming idle. Working rows with no
event for 15 minutes become stale idle, which does not establish completion. Codex Stop
means idle between turns. Completed rows are evicted before idle rows; working rows are
never evicted for a new child. If all 32 are working, the UI reports the display limit.

**What marks a child `done`.** A `subagent_stop` event (or `stop_failure` for `failed`) is the
confirmation. The parent's Stop hook `background_tasks` list (`subagents.fold`) only supports that
in two ways: a listed `running` subagent stays `working`, and a row that **was listed once** and then
disappears (or is listed with another status) becomes `done`. A non-teammate row that has never
appeared in the list is **not** finished by its absence — nothing proves the hook `agent_id` equals
the list `id` (the format of real `agent_id`s, `a` + 16 hex, passes `ID_RE`, but the list's ids are
unmeasured here), so such a row stays `working` until a stop event or the 15-minute stale rule.
When the list holds no running subagent id while rows are still working, the server logs one
warning per parent with the row count and the first 6 characters of up to three ids (never any
prompt, message or path), so a mismatch shows up in the log. Teammate-shaped ids keep their own
rules (`teammate_idle`, listed-team handling).

Two children with the same name stay separate rows (the roster is keyed by id). The rail numbers
them by start time (`general-purpose #1`, `#2`, counted over active and finished rows together) and
shows the first 4 characters of the id after 「내부 · 상태」; the 「끝난 서브에이전트 N」 fold button
carries a check icon and the done colour.
A server restart clears the roster; a later Start or child tool hook can rebuild it.

Parent ownership and child event ordering are checked independently. Child permission
hooks still set the parent's waiting state, and only matching child/tool hooks clear it.
Pure child lifecycle events cannot drain the parent's queue or trigger completion speech.
Clear/resume/startup and owner retirement discard children; compaction does not.

Transcript access uses a dedicated guard without widening file-browser roots. Claude
paths must match the current parent's child location; Codex session metadata must match
both child and parent IDs. Regular files are opened without following swapped symlink
components. The remote host performs its own checks through the `agents` relay group.
The viewer uses bounded incremental reads, file-generation cursors, cancellation and
final reads after completion. Unsupported transcript formats fail explicitly.

## Background shells

Claude Code sessions only (`server/bg_shells.py`, held on the agent entry like the native roster; no disk state).
The source is the `background_tasks` array Claude Code sends with **Stop** and **SubagentStop** (both scoped to the
parent session; it lists only in-flight tasks). FarShell keeps entries whose `type` is `shell`; other types
(`subagent`, `teammate`, `monitor`, …) are not shells.

- **Start**: a `post` hook for `Bash` with `tool_input.run_in_background: true` adds a *pending* row right away
  (description, command, start time). There is no hook when a background shell exits.
- **Confirm**: on the next list, a pending row moves to the listed shell with the same command (keeping its start
  time); a pending row with no match already ended. Listed shells are `running`.
- **End**: a shell that was listed and is missing from a later list becomes `done` and is kept for one hour (the
  idle sweep removes it). So an end shows up at the next turn end; the UI shows the last check time (`checked_at`).
- Ordering: parent and child hooks can arrive late and out of order, so the list keeps a time mark — the latest
  receive time of any hook that changed it (a background `post`, a roster even when empty, or the `session_start`
  that cleared it); it never moves back. A `post`/Stop/SubagentStop/`session_start` older than the mark changes
  nothing. Hooks always send their receive time; once a mark exists an event without one is ignored, and an untimed
  `session_start` (old hook) clears the list and the mark. A child hook that the sub-agent roster rejects as stale
  can still add a shell: the shell did start at that time.
  A parent Stop that arrives after a newer parent hook is dropped as a whole (the entry-wide rule), so its roster is
  lost; the newer turn's own Stop brings the next roster and corrects the list.
- An idle parent entry is not dropped by the idle sweep while it still has a running shell.
- A new conversation (`session_start`) clears the list; `session_end` retires the whole entry. At most 32 rows (ended
  rows are evicted first, running rows never); description 200 and command 300 characters, one line. A truncated or
  incomplete list (`background_tasks_truncated`, `background_tasks_complete: false`) or a malformed one changes nothing.
- Exposure: `public_entry` adds `shells: {items, checked_at}`. The **command line stays on this Mac** —
  `remote_view` drops `command` for relayed views (`bg_shells.without_commands`); other Macs see description, state
  and times.
- UI: a `>_ N` mark (running count) on the rail cell and phone tile (`ShellsMark`, `shell/RailRow.tsx`); the row
  menu summary (rail ⋯, phone long-press) lists running shells (oldest first) then ended ones with the command under
  the description; the collapsed strip's hover card has a shells section. Codex has no equivalent list.
- Tests: `server/tests/test_bg_shells.py`, `frontend/tests/bg-shells.test.js`.

## Managed launch profiles

`agent_profiles.py` owns a private SQLite registry and persistent per-profile native
roots. `agent_profile_runtime.py` provides sanitized launch environments, interactive
native login, tmux/session attribution, test-only inference requests and observed
native assistant-turn receipts. Lifecycle operations preserve native roots; archived
profiles cannot launch. JSON/TOML hook disabling uses a private restoration vault.
Fixed GitHub plugin snapshots support same-marketplace dependencies and native
update/recovery. Official API quota adapters support DeepSeek, OpenRouter, Z.ai
and MiniMax international; Alibaba quota remains unsupported. Configuration,
conversation, hook and plugin adapters live in the `agent_profile_*` modules. Read and
apply routes are human-only; review plans bind the exact elevated cookie, source hashes
and profile revisions. Nested plans retain the profile ID for the operation lock.
Imports journal writes before rename and preserve backups. Rollback rechecks before/after
hashes; it refuses external edits. Profile selection never replaces global auth stores.

### Managed-profile usage sources (hotswap H2)

Per managed profile, an official-client value wins over the provider endpoint, window by window; the
card, the picker row, the HUD chip tooltip and the usage panel show value, reset, **source** and age.

| Source name | Tool | Where it comes from | Notes |
|---|---|---|---|
| `statusline` | Claude | `rate_limits.five_hour\|seven_day.{used_percentage, resets_at}` of the statusLine input, kept per profile by `bin/fsh-statusline` at `<VT_STATE_DIR>/usage/statusline/<profile-id>.json` (0600 in a 0700 dir) | The only source for a long-lived-token profile (the token has no usage scope). Exists after a session's first reply; older than a window's reset, that window is dropped. File mtime = value time. Whether token-authenticated sessions receive `rate_limits` is not in Claude's docs: check on a real session |
| `app-server` | Codex | `codex app-server` JSON-RPC (`initialize` → `initialized` → `account/rateLimits/read`), reading `result.rateLimits.{primary,secondary}.{usedPercent, resetsAt, windowDurationMins}` | Stored at `<VT_STATE_DIR>/usage/appserver/<profile-id>.json`; see conditions below |
| `oauth-usage` | Claude | the existing `oauth/usage` call (90 s cache), native OAuth profiles only | Used when the statusline has no value for a window |
| `codex-usage` | Codex | the existing `wham/usage` call | Used when the app-server has no value for a window |

**Statusline wrapper.** The settings sync (`agent_profile_settings.sync`, run before a managed launch and by
`fsh profile sync-settings`; at session creation only its `statusline_only` form) writes the PROFILE's `statusLine` as
global value G -> `wrap(G)`: the same object with `command` replaced by
`<repo>/bin/fsh-statusline --profile <id> --dir <usage dir> -- '<G command>'`; with no global statusLine the
wrapper alone (it prints nothing). The sync never writes the global `~/.claude/settings.json` (only the default-account switch below does). A value that is G itself
or an earlier wrap (any wrapper path, any earlier G) counts as following, never as the profile's own choice, so a
changed global statusline or a moved checkout is picked up on the next sync. A statusLine the profile chose
itself stays its own and is not wrapped (no usage source for it; `take_global` brings the global value back).
The wrapper reads stdin once, replaces the profile's file only with a document that contains `rate_limits`
(a new session never erases the last value), pipes the same input to the original command (one shell string,
`sh -c`) and returns its output and exit status. A write failure is ignored. It makes no network or server
call. It stores the whole input document (POSIX sh cannot parse JSON; the input also carries cwd and transcript
path), which is why the directory is 0700 and the server reads only `rate_limits` from it. The global statusLine
command therefore runs in every profile session (the wrapper pipes to it).

**Default accounts.** `usage/system_accounts.py` adds cards for the accounts no managed profile owns (`system: true`
in `/api/usage`, also in `native` mode). Codex: the default `~/.codex` reader; when a managed Codex profile is proven
to be the same account (sha256 of `codex:` + the `account_id` the usage endpoint returns, the profile's `subject_hash`),
only the profile card is shown, with `same_as_system: true`. Claude: the system-default Keychain item is never read.
The value comes only from the statusline of sessions on the global `~/.claude`, after the user turns collection on
in the usage panel (`POST /api/usage/system-claude`, human + elevated): the global `statusLine` becomes
`fsh-statusline --profile system ... -- '<original>'` (file `system.json` in the same folder), turning it off puts
the original value back, and only that key is written (lock, unchanged-file check, `settings.json.vtbak`, atomic
replace). The sync above unwraps that `system` wrapper before wrapping for a profile, so a profile never records
into the default account's file. States: `on`, `stale` (wrapped by another checkout path: turn on again), `off`,
`unsupported` (not a plain command), `unreadable`.

**Codex app-server conditions.** Started only when the profile's `auth.json` exists, no Codex process uses that
`CODEX_HOME` (same ps check as `require_inactive`; an unreadable ps counts as in use), at least 5 minutes since
the last attempt (6 hours once the CLI turned out not to support the method), and a `codex` is on PATH. It runs
in its own process group with a minimal environment (no `OPENAI_*`), at most 10 seconds, and is always killed;
an `initialize` answer naming another home aborts. A failure keeps the last good value. It is triggered by a
`/api/usage` poll (in a background thread), never by the picker. `VT_USAGE_APPSERVER=0` turns it off. The app-server
may refresh the login while it runs: unverified race with a same-account session, hence the no-session rule.

`usage/profiles.py` reads namespaced native OAuth credentials and whitelisted quota
responses without implementing OAuth refresh. API-key profiles do not fall back to
OAuth credentials. Native mode keeps the default Codex reader (see Default accounts); `none` excludes all
usage sources. Arbitrary API endpoint quotas remain unsupported. Registry account
labels remain unverified logical grouping. The retirement report (`fsh profile retirement`) keeps
`same-account-concurrency-not-certified` as a blocker until concurrent use is observed: two live
sessions of profiles on one account with a fresh matching identity, or two or more sessions of one
token or API-key profile. See the paired profile help for current limits
and [API.md](../../API.md) for endpoints.

`scripts/profile_sandbox.py` starts a disposable macOS Seatbelt server with its own
HOME/state/run/config/workspace/tmux. Fake CLI mode has no external network; live mode
requires explicit provider-network access. Only standalone native executables are copied
into its bin directory. Production credential directories remain denied. The companion
HTTP/browser check refuses live-login sandboxes and records fixture results separately.

### Hook diagnostics display

Settings > About and diagnostics excludes an absent CLI configuration from missing-hook counts. An unreadable configuration is shown as one inspection failure, without an installation suggestion. Per-event hook details are collapsed so summaries and recovery actions remain accessible.
