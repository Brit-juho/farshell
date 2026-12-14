# Session UI and work-context design

The contract for how the session list groups sessions and edits titles, and for keeping work context consistent across CLIs.

## Design constraints

- The rail lists all sessions by name, and a group title is edited only in its header. The title is not repeated under each member.
- The cwd in the tmux list is that of the active window/pane, not the first pane that appears.
- Branch and change counts are collected from one active location at one point in time. Results of a separate repository search or a cwd cache are never mixed in, and the design assumes that the `@fsh_wt` membership at creation time can differ from the current location.
- A failed lookup is never turned into empty information, and a late HTTP response never overwrites a newer push.

## Data contract

Session identity (the tmux name), the user-set view title, the current work location and the agent state are four different values.

1. The work location is read from the **active pane of the active window**. If the agent CLI reported a cwd through a hook, that is used (`agent_cwd_for`); if there is none, the pane cwd is used. An unreadable agent cwd stays selected with `unavailable`, so another directory's branch is never shown in its place. No worktree tag is written when a session is created.
2. The server supplies that cwd's repository root, branch and change counts together as a `context` snapshot. REST and the workspace push use the same collection function. The response contract lives in [API.md](../../API.md).
3. Lookup/subscription of the pane work info is lazy-loaded with the shell UI chunk so it stays out of the initial boot size. The rail, Fleet, mobile session management, the selection card/palette and the pane header use this snapshot. The directory is shown as the Git workspace kind (`Main` (메인) / `WT`), the workspace root name and a relative path. A non-repository or an old-version response shows the folder name. The full path goes in the tooltip and in the workspace detail view. A real Git repository without a branch shows `detached HEAD` (분리된 HEAD).
4. `ready`, `nonrepo` and `unavailable` are distinguished. On failure only the last success **for the same cwd** is kept and `Waiting for update` (정보 갱신 대기) is shown. A previous branch or change count is never attached to a new cwd. When a boundary check rejects the cwd, the previous values are removed too.
5. Git lookups are merged per cwd and run at most 4 at a time. A success is cached for 10 seconds, a failure is retried after 2 seconds, and the cache holds at most 256 entries. I/O runs in a thread, and the path check and the Git root re-check are delegated to `fsguard`.
6. While a browser is visible, tmux is watched every 5 seconds by default, and a push is sent only when something changed. So an external `cd` / branch switch / edit shows up on a healthy connection by the next watch tick, and within about 15 seconds at most once the Git cache expiry is included. The watch pauses while the screen is hidden.
7. An older HTTP list response that completes after a newer push was received is discarded. A list from a server without `context` is shown with the rail fallback.

An agent's kind/state keeps the verified-pane or unique-cwd attribution rule. Differences in event capability between Claude, Codex and agy are not propagated into the work-location/Git display. When there is no basis for telling several Codex sessions in the same cwd apart, none is attributed arbitrarily.

## Session names

A session has two names (2026-11). Its **ID** is the tmux session name: `server/session_names.py` gives every new session a random `s-` + 8 hex ID (`new_id`, `allocate`, `spawn_unique` — a "duplicate session" answer retries with a new ID), used by every create path — `POST /api/tmux/create`, opening a worktree or an agent in one, catalog resume and create, a peer's create, a delegated child. The ID never changes afterwards and is not shown to people except as one copyable 「ID」 line in the row menu. Its **alias** is what people see and type: the session catalog's `sessions.title` (`name_source` auto/human), checked by `db.valid_alias` (1–128 characters, no control/format/line/paragraph separator characters, not ID-shaped). Aliases are unique among **live** sessions on one host (an open runtime, or a running create/resume operation) — compared with spaces collapsed and case ignored — and may not equal another live session's ID; an ended session may share an alias. Automatic aliases take the first free `name`, `name-1`, `name-2` (`db.unique_alias`); a person's rename to a taken alias is refused (`alias_taken`). The first alias comes from the create path's request (`session_names.request_alias`: the typed name, the start folder's base — repository name, a linked worktree's own folder, `home` — or a delegated child's task title, else `<parent alias>-sub`), else a readable legacy name, else `base_for(cwd)`. Reviving an ended session keeps its alias unless a live session took it meanwhile; then it gets `<repository>-N`. Renaming (`PATCH /api/sessions/{id}`, the peer rename, the TUI) changes only the alias, never the tmux name. The alias is mirrored into tmux option `@fsh_alias` for window titles (`set-titles-string "#{?@fsh_alias,#{@fsh_alias},#S}"`); it is never passed through `run-shell` hooks — those carry the ID and the server looks the alias up. Existing sessions keep their old names as IDs; `bin/fsh`'s `dev` and managed-profile sessions `profile-<hex>` keep their names. Later references to a session use its key (`#{session_id}:#{session_created}`) or its ID, never the alias: prompt-queue targets, the voice target lock file, conversation binding, layout restore, message `to`. A rename made inside tmux changes the ID and is followed by the web session records (`deps._follow_rename`); the alias stays. Tests: `server/tests/test_session_names.py`, `test_catalog_v2_behaviour.py`.

## Projects

A **project** (저장소) is the folder where a Claude Code or Codex CLI conversation started — the git top-level (main checkout) when
inside git, so linked worktrees belong to their main repository; otherwise that folder itself. It is created by
`server/session_catalog/placement.py` and kept independently of terminal sessions.

- **Registration.** Every captured conversation is placed once (`conversations.placement`): a terminal CLI (`entrypoint=cli` for Claude,
  `originator=codex-tui` for Codex — desktop apps, `claude -p` and `codex exec` are not projects) whose `cwd` is inside the browse roots and not a
  temp folder sets `conversations.workspace_id` and, the first time, `projects.registered`. A CLI running in a FarShell tmux session registers its
  project at once from the hook (`inventory._register_cli`). Child conversations, unknown launches and gone folders are skipped with a reason
  (`skip:*`).
- **Worktrees are not recorded.** A linked worktree is part of its repository, not a place of its own: `inspect_workspace` resolves a
  folder inside one to the main checkout (`kind: checkout`), so sessions and conversations there sit on the main checkout's workspace row,
  and `discover_projects` records main checkouts only. Which worktree a live session is in comes from the Git `context`, never from the
  catalog. Older catalogs had a `workspaces` row per worktree (`kind: worktree`, never cleaned up); `inventory.fold_worktree_workspaces`
  removes them on every discovery pass (idempotent), re-pointing any session or conversation to the main checkout row first. A conversation
  not yet placed whose worktree folder was already deleted finds its repository through conversations already placed from that folder
  (their `cwd`); with none, it is skipped as `skip:gone`.
- **Identity (v4).** A project is identified by its **real path**, nothing the operating system can renumber. `projects.locator` is
  `git:<canonical .git dir>` or `directory:<canonical folder>` (`inventory.inspect_workspace`) — it used to carry the disk device number
  and inode, and macOS renumbers the device across reboots, so after a restart the same repository was registered again as a new project
  (28 paths became 68 rows on one Mac) while its registration stayed on the old row. `projects_host_path` (a unique index on `host, path`)
  now makes a second row for the same path impossible; `inventory.project_for` finds a project by locator, else by path and then updates
  its locator and kind in place (a folder that gets `git init`, or loses its `.git`, keeps its row). Paths are the spelling on disk
  (`canonical_path`: `F_GETPATH` on macOS), so `/gitHub` and `/GitHub` are one project. A workspace's `incarnation` is the folder's inode
  only (compared within one project and path). The v4 migration (`db._stable_project_identity`) merges older rows that share a path or a
  stripped locator once: the registered live row survives, registration time is the earliest, a person's hide stays, workspaces, sessions
  and conversations are re-pointed.
- **Where a session shows.** A session whose location is a git repository is grouped under that repository's name even before a CLI
  started there (dimmed, `unlisted`); 「저장소 밖」 is for folders that are not git, hidden repositories and a location not yet known.
- **Times** come from the transcript, not the capture: `detail.started` (first `timestamp`) and `detail.last` (the transcript file's last write).
  Conversations captured before v3 are read back from the archived raw copy (backfill, newest first, in the background).
- **Visibility.** `projects.hidden` 0 visible · 1 hidden by a person · 2 auto-hidden (registered with its last activity over 90 days ago; new
  activity lifts it). `projects.removed` takes it out of the list and settings; a CLI started there afterwards brings it back. Records are never deleted.
- **Ended list.** A project's 「종료 N」 is its placed, not archived, not running conversations; the archive (보관함) and auto-archive work on conversations.
  Both the list and count exclude conversations tied to an open runtime as well as hook-reported running conversations.
  A successful resume therefore leaves the ended list before its first hook; when the runtime ends it returns without deleting history.
  Its ⋯ menu (and settings › Cleanup for every project) archives them in one go — all, or those older than `ended_cleanup_days` (default 7) —
  through `projects_view.archive_ended` (running conversations and ones tied to an open runtime are skipped); the toast's Undo calls
  `unarchive_many` for exactly the moved ids.
- **Order.** `rail.sort` and `rail.order` are this Mac's global settings (`/api/workspace`), so every device viewing the Mac shares them.
  Repositories chain up to three keys (`sessions`, `waiting`, `name`, `registered`, `activity`; default `sessions → name`, then name and
  registration break ties); 「저장소 밖」 is inserted right after the last project with live sessions. Sessions: `created` (default), `name`,
  `activity` or `manual` — `rail.order` lists `orderKey`s (catalog session id, else `tmux:<name>`); unknown sessions go to the end of their branch;
  moves stay within one branch and save only the visible keys (≤500).
- **Repository marks.** `rail.repoMarks` (also this Mac's global setting) maps a project id to `{icon, color}` for the group head
  (`shell/repo-marks.ts`): 17 fixed Lucide icons (`folder` is the default) and 6 colors taken from the skin's `--color-term-*` tokens.
  Unknown names, bad ids and default values are dropped when read and written; at most 200 marks, the oldest choice drops first.
  Picked from the head's context menu (rail), a long-press on the head (phone) or the mark button in settings › Repositories
  (`RepoMarkPicker.tsx`); 「저장소 밖」 has no mark.
- **Running sessions** sit at their current place (`db.homes`). While a CLI runs, the project is the one the CLI was **launched** in: the pane's
  cwd is the foreground CLI process's own working folder, which does not change when the agent `cd`s inside the CLI (only the hook cwd does).
  The hook cwd is followed only inside that same project (a move into one of its worktrees); elsewhere, or when it cannot be read, the session
  stays put. Branch and change counts (`context`) still follow the hook cwd. Without a CLI the session follows the shell's folder after it stays
  10 s (`inventory.SETTLE`); the rail shows them in a project group only when that project is registered and not hidden.

## Groups and titles

A group is derived from the current view's pane tree. A closed group uses what the v5 layout remembers. No new group store and no tmux group tag is created.

- Since session logic review stage 5 (rail) and 7 (Fleet) the session list is grouped by **repository**, not by view group, and there is no group header (decision D5). A session that belongs to a split-screen group (open or remembered closed) gets a small pane mark next to its name (`SessionNode` `groupLabel`, aria label 「분할 화면 묶음 · <title>」). The needs-attention area uses the waiting list as is.
- The rail row menu's 「묶음 전체 열기」 (Open the whole group) or pressing a closed member opens the group together. Pressing an open member moves to that pane. Open-together, close and full end are distinct; groups are stored per browser tab, and the group memory is kept even when a save fails.
- The group title (view label, 1–128 characters after trimming, stored independently of the session name and branch) is shown in the pane mark's label. It is edited from the row menu's 「묶음 이름 바꾸기」 (Rename group) on the rail and in the phone long-press sheet (`renameViewGroup` in `shell/rail-data.ts` → `window.vtRenameTab`); open and remembered closed groups both work.
- The rail/Fleet have no window icon meaning "open on the current screen". They show the state ring, the agent identity, shared read/write, account and attached-screen markers. The location is the repository group (head: name and main branch) plus a 「워크트리 <branch>」 branch only when the session works in a linked worktree; there is no per-row directory text.

## Regression tests

- The server `context` snapshot (subpath, detached HEAD, non-repository, keeping and recovering the last success for the same cwd, boundary rejection, duplicate lookups for the same cwd, worktree kind detection): `server/tests/test_session_context.py`
- Agent cwd first, terminal cwd only when no agent cwd is known: `server/tests/test_tmux_agent_context.py`
- A single collection source for REST and push, push only on change, watch stopped for a hidden screen: `server/tests/test_sessions_push.py`
- Work-location display (worktree kind, old-version response, waiting for update, agent-based tooltip): `frontend/tests/session-context.test.js`
- Group order, view editing and moving: `frontend/tests/session-order.test.js`, `frontend/tests/session-view-edit.test.js`, `frontend/tests/session-view-move.test.js`

## Worktree display follow-up

Following the worktree display design, the kind is determined from the current cwd's Git directory / common directory. It is independent of FarShell registration, creation tags and the CLI kind. Failing to determine the kind is distinguished from the whole Git status failing. The work-location view is offered from the rail/Fleet menu and from the metadata button on mobile and the selection card.

**The reference location is the agent CLI, not the terminal.** Location, branch and change counts are read from the `cwd` that the session's Claude/Codex last reported through a hook (`agent_status.agent_cwd_for`). That is because even when the CLI moves into a separate worktree internally, the pane's cwd (the shell) stays in the original repository. It falls back to the pane cwd when there is no agent, or when several entries have different cwds. A reported cwd that cannot be read (outside the boundary, deleted or temporarily unavailable) stays selected with `unavailable`; only that same cwd's last permitted snapshot may be retained. When the two locations differ, the response's `contextSource` is `agent`, and the terminal location shows only in the location tooltip of rail/Fleet rows and in `Terminal location` (터미널 위치) of the `Workspace` (작업 위치) dialog. It refreshes when a hook arrives (on every tool call), and if the agent sits idle the last location is kept. Subagent events do not change the CLI's own cwd.
