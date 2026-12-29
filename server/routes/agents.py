"""AI agent 감지 + Pre/PostToolUse 훅 상태 + WS 브로드캐스트."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

import agent_detector
import agent_status
import auth
import codex_threads
import hook_identity
import pane_resolve
import report_seen
from resilience import pools as res_pools, wsutil

# Phase 9 #5: heartbeat (pty.py와 동일 정책)
_HB_INTERVAL = float(os.environ.get("VT_WS_HEARTBEAT_INTERVAL", "15.0"))
_HB_TIMEOUT = float(os.environ.get("VT_WS_HEARTBEAT_TIMEOUT", "45.0"))
# 에이전트 이름(어떤 CLI인가) 변화 감시 주기. /ws-agent 연결이 하나라도 있을
# 때만 돈다 — 아래 「에이전트 이름 push」 참고.
_AGENTS_PUSH_INTERVAL = float(os.environ.get("VT_AGENTS_PUSH_INTERVAL", "5.0"))

logger = logging.getLogger(__name__)

router = APIRouter()

# 사람(브라우저 로그인 세션)만 부를 수 있는 라우터 — 기계 토큰(훅·데몬·에이전트)은 거부한다.
# 완료 확인은 "사람이 봤다"는 뜻이라 에이전트가 대신 눌러 자기 완료를 지우면 안 된다.
human_router = APIRouter(dependencies=[Depends(auth.require_human_session)])

# WebSocket 클라이언트 집합 (모듈 수준 — 라우터 전체가 공유)
_agent_event_clients: set[WebSocket] = set()


# P1-1(ADR-33) — agent_status 엔트리가 클라이언트로 나가는 자리마다 거친다.
# `_prompt_fp`(내부 지문)가 새지 않게 하는 것이 목적이다(agent_status.py
# public_entry 참고). 이 파일에 네 자리(GET /api/agent/status, ws-agent의
# 스냅샷·하트비트, agent_event/agent_report의 단건 상태) — 하나씩 개별로
# 필터링하면 하나는 반드시 빠지므로 이 두 헬퍼로 모은다.
def _public_state(state: dict) -> dict:
    return {k: agent_status.public_entry(v) for k, v in state.items()}


def _public_active(active: list) -> list:
    return [agent_status.public_entry(e) for e in active]


def _is_relayed(conn) -> bool:
    """다른 맥이 중계로 연 연결인가. `vt_relay`는 서버 코드(routes/peer_relay.py)만 scope에 심을 수 있다."""
    return bool(getattr(conn, "scope", {}).get("vt_relay"))


def _for_remote(msg: dict) -> dict:
    """다른 맥으로 나갈 메시지 — 상태 엔트리마다 이 맥 전용 필드를 뺀다(agent_status.remote_view).
    엔트리가 실리는 키는 셋이다: 단건 `state`, 전체 `all`(이름→엔트리), 도구 실행 중 `active`(목록)."""
    out = dict(msg)
    if isinstance(out.get("state"), dict):
        out["state"] = agent_status.remote_view(out["state"])
    if isinstance(out.get("all"), dict):
        out["all"] = {k: agent_status.remote_view(v) if isinstance(v, dict) else v for k, v in out["all"].items()}
    if isinstance(out.get("active"), list):
        out["active"] = [agent_status.remote_view(v) if isinstance(v, dict) else v for v in out["active"]]
    return out


def _view_for(conn, msg: dict) -> dict:
    return _for_remote(msg) if _is_relayed(conn) else msg


async def _broadcast_agent(msg: dict) -> None:
    # 동시에 보내고 2초 안에 못 받는 클라이언트는 끊는다(resilience/wsutil.py). 다른 맥이 중계로 연 소켓에는
    # 이 맥 전용 필드를 뺀 메시지를 따로 보낸다 — 같은 집합에 같은 메시지를 보내면 원격 필터가 생기지 않는다.
    relayed = {ws for ws in _agent_event_clients if _is_relayed(ws)}
    local = _agent_event_clients - relayed
    for group, payload in ((local, msg), (relayed, _for_remote(msg) if relayed else None)):
        if not group:
            continue
        before = set(group)
        await wsutil.broadcast(group, payload)
        # broadcast는 못 받은 소켓을 넘긴 집합에서 지운다 — 원래 집합에서도 지운다.
        _agent_event_clients.difference_update(before - group)


# 2026-10-13 — 훅 요청 밖에서 일어난 전이(화면 감지·중단 문구·입력
# 해제·TTL·은퇴)를 바로 보낸다. 예전엔 15초 하트비트 스냅샷에야 실려서, 화면으로만 잡히는
# 질문이 늦게 뜨거나 은퇴한 옛 엔트리가 그동안 세션 상태를 차지했다. agent_status는
# 스레드(to_thread)에서도 상태를 바꾸므로 이벤트 루프로 넘겨서 보낸다.
_main_loop: asyncio.AbstractEventLoop | None = None


def _remember_loop() -> None:
    global _main_loop
    try:
        _main_loop = asyncio.get_running_loop()
    except RuntimeError:
        pass


def _on_status_change(entry: dict, reason: str) -> None:
    loop = _main_loop
    if loop is None or loop.is_closed() or not _agent_event_clients:
        return
    msg = {"type": "agent_event", "event": reason, "state": entry, "resolved_by": "server"}
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is loop:
        loop.create_task(_broadcast_agent(msg))
    else:
        loop.call_soon_threadsafe(lambda: loop.create_task(_broadcast_agent(msg)))


agent_status.subscribe(_on_status_change)


def _apply_entry_agent_overrides(result: dict) -> dict:
    """P2-1(ADR-34) — 1차 신호(엔트리의 `agent`, 자기보고/훅)가 2차 추측
    (`agent_detector`, tmux pane 프로세스 스캔)을 이긴다. 세션 전환 순간
    탐지기는 `_cmd_cache` TTL만큼 옛 CLI를 계속 말하지만, 엔트리는 새
    에이전트의 첫 이벤트로 즉시 갱신된다(agent_status._apply_agent).

    host를 거른다 — 안 그러면 원격 호스트의 같은 이름 세션(`dev`는 기본
    이름이라 흔하다)이 로컬 결과에 섞인다(agent_status.py 「호스트 차원」과
    같은 위험).
    """
    for ent in agent_status.get_state().values():
        if ent.get("host", agent_status.LOCAL_HOST) != agent_status.LOCAL_HOST:
            continue
        name = ent.get("tmux_session")
        agent = ent.get("agent")
        if not name or not agent:
            continue
        info = agent_detector.KNOWN_AGENTS.get(agent)
        # 미지의 이름(E10 — 오타 등)도 그대로 내보낸다. 아이콘만 안 뜬다.
        result[name] = {"agent": agent, **(info or {})}
    return result


def _pane_titles() -> dict[str, str]:
    """{tmux 세션 이름: 활성 pane 제목}. Codex의 「Action Required」 제목을 읽는 데 쓴다."""
    import tmux_runner
    text = tmux_runner.run_text(
        ["list-panes", "-a", "-F", "#{session_name}\t#{pane_active}\t#{pane_title}"], timeout=2.0) or ""
    out: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3 and (parts[1] == "1" or parts[0] not in out):
            out[parts[0]] = parts[2]
    return out


def _agents_now() -> dict:
    """지금 각 tmux 세션에 떠 있는 CLI. detect_all()은 tmux 서브프로세스를
    돌리므로(동기) 호출부는 반드시 스레드로 넘긴다."""
    return _apply_entry_agent_overrides(agent_detector.detect_all())


@router.get("/api/agents")
async def list_agents():
    return await asyncio.to_thread(_agents_now)


# ── 에이전트 이름 push (2026-09-30) ──────────────────────────────────────────
# 레일·플릿이 같은 값을 4초마다 GET /api/agents로 긁고 있었다(브라우저마다,
# 호스트 전환 중이면 중계까지 두 번). 서버 쪽 감시 하나로 모아 **바뀌었을 때만**
# `agents_change`를 쏜다. 프로세스 스캔 비용은 브라우저 수와 무관해지고, 안
# 바뀌면 아무것도 나가지 않는다. 훅 이벤트(에이전트가 막 뜨거나 바뀌는 순간)는
# 주기를 기다리지 않고 바로 한 번 확인한다.
_agents_task: asyncio.Task | None = None
_agents_kick: asyncio.Event | None = None
_agents_last: dict | None = None
# 백그라운드라고 알린 연결 — routes/system.py의 _workspace_hidden과 같은 이유·규칙.
_agent_hidden: set[WebSocket] = set()


def _kick_agents() -> None:
    if _agents_kick is not None:
        _agents_kick.set()


def _ensure_agents_loop() -> None:
    global _agents_task, _agents_kick
    if _agents_task is not None and not _agents_task.done():
        return
    # Event는 처음 기다리는 루프에 묶인다 — 새 태스크마다 새로 만든다.
    _agents_kick = asyncio.Event()
    _agents_task = asyncio.create_task(_agents_loop(_agents_kick))


async def _agents_loop(kick: asyncio.Event) -> None:
    global _agents_last
    while _agent_event_clients:
        try:
            await asyncio.wait_for(kick.wait(), _AGENTS_PUSH_INTERVAL)
        except asyncio.TimeoutError:
            pass
        kick.clear()
        if not _agent_event_clients:
            break
        if all(ws in _agent_hidden for ws in _agent_event_clients):
            continue
        try:
            # Codex 대기의 보조 신호(pane 제목). 상태 변경 알림은 agent_status가 보낸다.
            agent_status.apply_titles(await asyncio.to_thread(_pane_titles))
        except Exception as e:  # noqa: BLE001
            logger.debug(f"pane 제목 읽기 실패: {e}")
        try:
            cur = await asyncio.to_thread(_agents_now)
        except Exception as e:  # noqa: BLE001 — 한 번 실패해도 다음 주기에 다시 본다
            logger.debug(f"에이전트 감지 실패: {e}")
            continue
        try:
            # 서버가 모르는 세션이 질문을 띄우고 있으면 대기로 되살린다(재시작·훅 유실 복구).
            # 화면 읽기(tmux capture-pane)를 하므로 루프가 아니라 `proc` 풀에서 기한을 두고 한다.
            await res_pools.run("proc", agent_status.recover_from_screens,
                                {n: (v or {}).get("agent") if isinstance(v, dict) else None for n, v in cur.items()},
                                op="recover_from_screens", timeout=15)
        except Exception as e:  # noqa: BLE001
            logger.debug(f"화면 복구 실패: {e}")
        try:
            # 에이전트가 훅 없이 끝나 빈 셸이 된 세션의 화면 감지 자리표시를 치운다.
            import tmux_target
            agent_status.drop_shell_placeholders(await asyncio.to_thread(tmux_target.shell_only_sessions))
        except Exception as e:  # noqa: BLE001
            logger.debug(f"셸 자리표시 정리 실패: {e}")
        if cur == _agents_last:
            continue
        _agents_last = cur
        msg = {"type": "agents_change", "agents": cur}
        await _broadcast_agent(msg)


# N9/N45(80-multihost-agents.md §2) — CLI마다 waiting을 실제로 얼마나 정확히
# 잡을 수 있는지 사용자가 스스로 판단할 근거. 코드가 codex/aider의
# 실제 프롬프트 문구를 추측해서 채우는 건 금지(문서가 명시) — 이 엔드포인트는
# "지금 detect/*.toml에 뭐가 있는지"만 정직하게 보고한다.
#
# ⚠ 라우트 순서: 아래 `/api/agents/{tmux_name}`보다 **먼저** 등록해야 한다.
# Starlette는 등록 순서대로 매치를 시도하므로, {tmux_name}이 먼저면
# "/api/agents/coverage" 요청의 tmux_name이 문자열 "coverage"로 해석되어
# 이 라우트에 절대 도달하지 못한다.
KNOWN_CLIS = ("claude", "codex", "aider", "agy")  # detect/*.toml이 있는 CLI

# 훅이 waiting의 kind를 직접 알려주는 CLI와 그 kind. 이 표는 **설치기가 실제로 등록하는
# 이벤트**를 따라간다 — Codex는 PermissionRequest(approval)와 PreToolUse
# `request_user_input`(choice)을 등록한다. Claude Code 설치기(`claude_hooks.EVENTS`)는
# 2026-10-04부터 PermissionRequest도 등록한다 — tool_name으로 approval/choice(AskUserQuestion)/
# plan(ExitPlanMode)을 가린다(2026-10-05 실측, 2.1.289). 이 표는 `path == "hook"`일 때만 쓰이고
# `hook_ok`는 PermissionRequest까지 `ok`여야 하므로, 옛 설치(미등록)는 `pty`로 정직하게 보인다.
HOOK_KINDS = {"codex": ("approval", "choice"), "claude": ("approval", "choice", "plan")}
# Stop/done의 마지막 응답이 `?`로 끝날 때 붙는 보조 표시를 낼 수 있는 CLI(훅 경로).
QUESTION_BADGE_CLIS = ("claude", "codex")
_KIND_ORDER = ("approval", "choice", "plan", "question")


def _coverage_kinds(cli: str, spec, path_kind: str, states: list[str]) -> tuple[list, dict]:
    """CLI가 구분할 수 있는 waiting kind와 각 kind의 근거(`hook`/`screen`/`fallback`).
    우선순위는 런타임과 같다: 훅 > 화면 > 폴백. waiting을 표현할 수 없으면 비어 있다."""
    if "waiting" not in states:
        return [], {}
    sources: dict[str, str] = {}
    if spec:
        for k in set(spec.get("enter_kinds") or []):
            sources[k] = "screen"
    if path_kind == "hook":
        for k in HOOK_KINDS.get(cli, ()):
            sources[k] = "hook"
    sources.setdefault("question", "fallback")  # 대기인데 kind 미정이면 항상 question
    kinds = [k for k in _KIND_ORDER if k in sources]
    return kinds, {k: sources[k] for k in kinds}


def _coverage_trust(path_kind: str, states: list[str]) -> str:
    """등급 임의 기준 — 문서(80 §2)는 값만 요구하고 구체적 임계값은 위임했다.

    high — **1차 신호**가 있다. 에이전트 자신이 상태를 알려주는 경로 둘 중
           하나다: Claude Code 훅(`hook`), 또는 `fsh pane report`
           자기보고(`report`). 둘 다 출력 grep보다 정확하다.
    mid  — PTY 패턴 감지만 있다(출력 grep 하나뿐이라 오탐·누락 가능성이 있다).
    low  — 아무 감지도 없다(toml이 비어 있거나 파일 자체가 없다) — 레일이
           이 CLI의 승인 대기를 절대 띄우지 못한다.

    N9(2.1.4)까지는 `hook`만 high였고, 그 값은 claude일 때만 세워졌다 —
    그래서 다른 CLI는 패턴을 아무리 넣어도 영원히 mid였다. 자기보고를 쓰는
    CLI에는 올라갈 길이 생겼다.

    `report`는 패턴 없이도 high다 — 훅과 달리 자기보고는 상태를 **직접**
    말하므로 PTY 패턴이 보강해 줄 것이 없다. 반면 `hook`은 지금까지처럼
    패턴과 함께일 때만 high로 둔다(기존 판정을 바꾸지 않는다).

    toml 포맷이 지금은 enter/exit/options뿐이라 states는 최대 1개
    (["waiting"])다. 포맷이 확장돼 states가 여러 개(working/done 등)를 표현하게
    되면, 그때는 개수 기반으로 세분화한다.
    """
    if path_kind == "report":
        return "high"
    if path_kind == "hook" and states:
        return "high"
    if states:
        return "mid"
    return "low"


@router.get("/api/agents/coverage")
async def agent_coverage():
    """CLI별 승인 대기 감지 커버리지 — 설정 → 에이전트 탭이 그린다.

    `path`는 Claude Code에 한해서만 "hook"일 수 있다(다른 CLI는 훅 개념
    자체가 없다). 대신 어떤 CLI든 `fsh pane report`로 직접 보고한 적이 있으면
    "report"가 된다 — N9에서 추가한 두 번째 1차 신호 경로다.
    """
    import agent_prompt_detect as detect
    import claude_hooks
    import codex_hooks

    hook_ok = False
    try:
        settings = claude_hooks.load_settings(claude_hooks.settings_path())
        plan = claude_hooks.plan(settings)
        hook_ok = bool(plan) and all(state == "ok" for state, _ in plan.values())
    except ValueError:
        hook_ok = False  # settings.json이 깨져 있어도 커버리지 표는 떠야 한다
    try:
        codex_plan = codex_hooks.plan_text(codex_hooks.load_text(codex_hooks.settings_path()))
        codex_hook_ok = bool(codex_plan) and all(
            state == "ok" for state, _ in codex_plan.values())
    except ValueError:
        codex_hook_ok = False

    # force=True — 방금 고친 toml이 캐시 때문에 안 보이면 "줄 수를 반영한다"는
    # 수용 기준을 못 지킨다. 이 표는 자주 열리는 화면이 아니라 매번 다시
    # 읽어도 비용이 작다(파일 몇 개, KB 단위).
    parsed = detect.load_patterns(force=True)
    reported = report_seen.load()

    detect_dir = detect.DETECT_DIR
    files = {p.stem: p for p in detect_dir.glob("*.toml")} if detect_dir.is_dir() else {}
    # 자기보고를 쓴 CLI는 toml이 없어도 표에 나와야 한다 — 그 CLI에 대해
    # 감지가 살아 있다는 사실 자체가 이 표가 답해야 할 질문이다.
    clis = sorted(set(KNOWN_CLIS) | set(files) | set(reported))

    rows = []
    for cli in clis:
        path_obj = files.get(cli)
        if path_obj is not None:
            try:
                pattern_lines = len(path_obj.read_text().splitlines())
            except OSError:
                pattern_lines = 0
        else:
            pattern_lines = 0  # toml 파일 자체가 없다

        spec = parsed.get(cli)
        has_patterns = bool(spec and (spec.get("enter") or spec.get("exit")))
        # 상태 키가 toml 포맷에 아직 명시적으로 없다 — enter/exit 쌍이 있으면
        # 감지 가능한 상태는 "waiting" 하나뿐. 포맷이 확장되면 여기도 확장한다.
        states = ["waiting"] if has_patterns else []

        # 훅이 자기보고보다 우선한다 — claude에 훅이 걸려 있으면 그게 정본이다
        # (자기보고도 같이 썼다면 어차피 둘 다 high라 표시만 달라진다).
        if ((cli == "claude" and hook_ok) or (cli == "codex" and codex_hook_ok)):
            path_kind = "hook"
        elif cli in reported:
            path_kind = "report"
        elif has_patterns:
            path_kind = "pty"
        else:
            path_kind = "none"

        if path_kind == "report":
            # 자기보고는 `fsh pane report --state`가 받는 네 상태를 전부
            # 직접 말할 수 있다 — PTY 패턴(waiting 하나)보다 넓다.
            states = ["idle", "working", "waiting", "done"]

        kinds, kind_sources = _coverage_kinds(cli, spec, path_kind, states)
        badges = sorted(set((spec or {}).get("badge") or {})
                        | ({"question"} if cli in QUESTION_BADGE_CLIS and path_kind == "hook" else set()))
        rows.append({
            "cli": cli,
            "path": path_kind,
            "patternLines": pattern_lines,
            "states": states,
            "trust": _coverage_trust(path_kind, states),
            # waiting의 유형을 구분할 수 있는 kind와 그 근거(프런트 표시용 필드가 아니라
            # 「이 CLI는 무엇까지 가려내는가」를 보여주는 진단).
            "kinds": kinds,
            "kindSources": kind_sources,
            # waiting으로 올리지 않는 보조 표시(`badge`)를 낼 수 있는 값.
            "badges": badges,
            # 자기보고를 마지막으로 받은 시각(epoch). 없으면 null — 화면이
            # "언제부터 이 경로가 살아 있었나"를 보여줄 때만 쓴다.
            "lastReport": reported.get(cli),
        })
    return rows


class NativeTranscriptItem(BaseModel):
    id: str
    kind: Literal["user", "assistant", "tool_call", "tool_result"]
    text: str
    tool: str | None = None


class NativeTranscriptResponse(BaseModel):
    items: list[NativeTranscriptItem]
    next_cursor: str | None
    reset: bool
    truncated: bool
    pending: bool
    last_message: str
    label: str
    state: Literal["working", "idle", "done", "failed"]
    parent_id: str


@router.get("/api/agents/{tmux_name}/subagents/{agent_id}/transcript", response_model=NativeTranscriptResponse)
async def subagent_transcript_get(tmux_name: str, agent_id: str, request: Request):
    from fastapi.responses import JSONResponse
    import subagent_transcript
    import fsguard
    from i18n import tr
    # Middleware authenticates; no machine/socket/share access is added here.
    agent_status.sweep()
    entries = agent_status._entries_for(tmux_name, agent_status.LOCAL_HOST)
    ent = next((e for e in entries if agent_id in e.get("_subagents", {})), None)
    headers = {"Cache-Control": "no-store"}
    if ent is None:
        return JSONResponse({"error": "subagent_not_found", "reason": tr("서브에이전트를 찾을 수 없습니다")}, status_code=404, headers=headers)
    original = ent["_subagents"][agent_id]
    row = dict(original)
    try:
        result = await asyncio.to_thread(subagent_transcript.read, row, ent["session_id"], request.query_params.get("cursor"))
    except subagent_transcript.BadCursor:
        return JSONResponse({"error": "bad_cursor", "reason": tr("잘못된 기록 커서")}, status_code=400, headers=headers)
    except subagent_transcript.Unsupported:
        return JSONResponse({"error": "unsupported_transcript", "reason": tr("지원하지 않는 기록 형식")}, status_code=422, headers=headers)
    except (fsguard.FsDenied, OSError, ValueError):
        return JSONResponse({"error": "transcript_denied", "reason": tr("기록에 접근할 수 없습니다")}, status_code=403, headers=headers)
    # The parent may have been cleared/retired while the file was read off-thread.
    current = agent_status._entries_for(tmux_name, agent_status.LOCAL_HOST)
    if not any(e is ent for e in current) or ent.get("_subagents", {}).get(agent_id) is not original:
        return JSONResponse({"error": "subagent_not_found", "reason": tr("서브에이전트를 찾을 수 없습니다")}, status_code=404, headers=headers)
    live = ent["_subagents"][agent_id]
    if result.get("label") and live.get("label") != result["label"]:
        live["label"] = result["label"]
        agent_status._emit(ent, "subagents")
    result["state"] = live["state"]
    result["parent_id"] = ent["session_id"]
    return JSONResponse(result, headers=headers)


@router.get("/api/agents/{tmux_name}")
async def get_agent(tmux_name: str):
    # P2-1(ADR-34) — 같은 우선순위를 단일 세션 조회에도 적용한다.
    # `_entries_for`는 이미 host=LOCAL_HOST로 거른다.
    for ent in agent_status._entries_for(tmux_name):
        agent = ent.get("agent")
        if agent:
            info = agent_detector.KNOWN_AGENTS.get(agent)
            return {"agent": agent, **(info or {})}
    info = await asyncio.to_thread(agent_detector.detect, tmux_name)
    return info or {"agent": None}


PANE_RESOLVE_TIMEOUT = 5.0

# ── Codex 대화의 칸 찾기 (codex_threads) ─────────────────────────────────────
# 이름은 첫 지시 약 3초 뒤에 생긴다. 그때까지 못 정한 대화를 이 시점(초)에 다시 본다 — 도구를 쓰지 않는
# 턴은 다음 훅이 Stop뿐이라, 기다리기만 하면 작업 중 표시가 나오지 않는다.
CODEX_RECHECK_AT = (2.0, 5.0, 15.0)
_codex_pending: dict[str, dict] = {}
_attribution_log: dict[str, tuple] = {}


def _codex_clues(payload: dict, agent_name) -> dict:
    if agent_name != "codex":
        return {}
    sid = payload.get("session_id")
    return {"sid": sid, "transcript": payload.get("transcript_path"),
            "bound": agent_status.bound_session(sid), "bound_weak": agent_status.bound_weak(sid)}


def _log_attribution(event, sid, pane, session, how, verdict) -> None:
    """어느 칸으로 봤는지는 판정이 바뀔 때만 남긴다(도구 호출마다 남겨 하루 수만 줄이었다)."""
    now = (pane, session, how, verdict)
    key = str(sid)
    if _attribution_log.get(key) == now:
        return
    if len(_attribution_log) > 512:
        _attribution_log.clear()
    _attribution_log[key] = now
    (logger.info if verdict in (hook_identity.CHILD, hook_identity.FOREIGN) else logger.debug)(
        "훅 %s sid=%s pane=%s → %s(%s), 프로세스 판정 %s", event, key[:8], pane, session, how, verdict)


def _codex_recheck(event: str, payload: dict, state: Optional[dict], how: str, ts: Optional[int]) -> None:
    """칸을 못 정했거나(모호) 옛 대화가 가진 칸이라 무시된 Codex 대화를 잠시 뒤 다시 판정하게 한다."""
    sid = payload.get("session_id")
    if not isinstance(sid, str) or not sid:
        return
    if event == "session_end" or (state or {}).get("tmux_session"):
        waiting = _codex_pending.pop(sid, None)
        if waiting:
            waiting["task"].cancel()
        return
    if payload.get("agent_id") or event in agent_status.subagents.LIFECYCLE or event not in agent_status._HOOK_EVENTS:
        return
    waiting = _codex_pending.get(sid)
    if waiting:
        waiting["last"] = (event, payload, ts)
    elif event in ("prompt", "user_prompt_submit") and len(_codex_pending) < 64:
        _codex_pending[sid] = {"last": (event, payload, ts), "task": asyncio.create_task(_codex_recheck_loop(sid))}


async def _codex_recheck_loop(sid: str) -> None:
    me = asyncio.current_task()
    try:
        before = 0.0
        for at in CODEX_RECHECK_AT:
            await asyncio.sleep(at - before)
            before = at
            payload = _codex_pending[sid]["last"][1]
            session, how = await _resolve_pane(None, None, payload.get("cwd"), agent="codex",
                                               **_codex_clues(payload, "codex"))
            if not session:
                continue
            event, payload, ts = _codex_pending[sid]["last"]
            # 상태만 맞춘다. 큐·위임·낭독은 이미 지난 이벤트라 소급하지 않는다.
            if agent_status.get_state(sid):
                state = agent_status.attach(sid, session, how)
            else:
                state = agent_status.on_event(event, payload, session=session, agent="codex", ts=ts, how=how)
            if state is None:
                continue
            _log_attribution("recheck", sid, None, session, how, hook_identity.FOREIGN)
            await _broadcast_agent({"type": "agent_event", "event": "bind",
                                    "state": agent_status.public_entry(state), "resolved_by": how})
            return
    except Exception as e:  # noqa: BLE001 — 다음 훅이 다시 판정한다
        logger.debug(f"Codex 칸 재판정 실패: {type(e).__name__}")
    finally:
        if (_codex_pending.get(sid) or {}).get("task") is me:
            del _codex_pending[sid]


async def _resolve_pane(*clues, **kw) -> tuple:
    """pane id/cwd → tmux 세션. tmux 를 부르므로(2초 기한 서브프로세스) 이벤트 루프가 아니라 `proc` 풀에서
    한다. 예전엔 루프 위에서 불러, 모든 훅 호출마다 서버 전체가 tmux 응답을 기다렸다. 기한·포화면
    세션을 특정하지 못한 것으로 둔다("모호하면 아무것도 강조하지 않는다"와 같은 결과)."""
    try:
        return await res_pools.run("proc", pane_resolve.resolve, *clues, op="pane_resolve",
                                   key=str(clues[0] or clues[-1] or ""), timeout=PANE_RESOLVE_TIMEOUT, **kw)
    except (res_pools.OpTimeout, res_pools.Busy) as e:
        logger.warning(f"pane 해석을 건너뜀({type(e).__name__}) — 세션 미특정으로 처리")
        return None, "unavailable"


@router.post("/api/agent/event")
async def agent_event(request: Request):
    # `request` 에 타입 annotation이 없으면 FastAPI가 이걸 '필수 쿼리 파라미터'로 읽어
    # 모든 요청이 422로 떨어진다. 함수 안의 `from fastapi import Request` 는 시그니처에
    # 아무 영향이 없어서, agent_hook.sh 가 보내는 이벤트가 줄곧 조용히 실패하고 있었다.
    _remember_loop()
    try:
        body = await request.json()
    except Exception:
        body = {}
    event = body.get("event", "stop")
    payload = body.get("payload", {})

    # A2: 일반 훅은 pane id를 1차 근거로, cwd를 폴백으로 세션을 특정한다.
    # Codex 훅은 공유 데몬의 오래된 pane 환경을 물려받을 수 있어 cwd만 쓴다.
    # 둘 다 실패하면 session=None — "모호하면 아무것도 강조하지 않는다"는
    # 기존 규칙 그대로다(엉뚱한 카드를 켜는 것보다 안전하다).
    clues = (body.get("pane"), body.get("tmux"), payload.get("cwd"))
    agent_name = body.get("agent")
    # P2(2026-10-13) — 훅 프로세스가 정말 그 pane의 대화형 에이전트인지 프로세스 표로 대조한다
    # (hook_identity). 같은 pane을 물려받은 자식(claude -p·MCP 자식·Codex 데몬)을 가려낸다.
    # 옛 훅은 hook_pid를 안 보내 `unknown` — 예전 규칙 그대로 간다(AGENTS.md 계약 8).
    verdict = hook_identity.UNKNOWN
    _agent_pid = None
    if body.get("pane") and pane_resolve.is_our_socket(body.get("tmux")):
        try:
            verdict, _agent_pid = await asyncio.to_thread(
                hook_identity.classify, body.get("hook_pid"), body.get("pane"), payload.get("session_id"))
        except Exception as e:  # noqa: BLE001 — 판정 실패는 예전 규칙으로
            logger.debug(f"훅 프로세스 대조 실패: {e}")
    if verdict == hook_identity.FOREIGN:
        clues = (None, None, payload.get("cwd"))   # pane 주장이 거짓 — pane 단서를 버린다
    session, how = await _resolve_pane(
        *clues, agent=agent_name,
        pane_verified=verdict == hook_identity.OK,
        # Claude 훅은 pane 셸의 자식이다. pane이 없으면 tmux 밖의 Claude라 cwd로 붙이지 않는다.
        cwd_fallback=agent_name == "codex",
        **_codex_clues(payload, agent_name))
    if how == "foreign-tmux":
        logger.debug("훅이 우리 소켓이 아닌 tmux에서 왔다 — pane id 폐기")
    verified = {hook_identity.OK: True, hook_identity.CHILD: False}.get(verdict)
    if verdict == hook_identity.OK and _agent_pid and agent_name in ("claude", "codex") and session:
        _remember_cli(_agent_pid, agent_name, body.get("pane"))
    _log_attribution(event, payload.get("session_id"), body.get("pane"), session, how, verdict)
    ts = body.get("ts") if isinstance(body.get("ts"), int) else None

    # P2-1(ADR-34) — 훅이 자기 이름을 이미 실어 보내는데(`report_seen.mark` 아래
    # 줄이 그 값을 쓰고 있었다) 정작 엔트리에는 안 갔다. `on_event`가 1차 신호로
    # 받아 세션(agent_detector)보다 우선 적용한다.
    state = agent_status.on_event(event, payload, session=session, agent=agent_name,
                                  verified=verified, ts=ts, how=how)
    if agent_name == "codex":
        _codex_recheck(event, payload, state, how, ts)
    # 추정으로 고른 칸(elimination)은 표시만 한다 — 틀리면 큐·위임 결과·낭독이 다른 에이전트에게 간다.
    guessed = how == codex_threads.WEAK
    if event in agent_status.subagents.LIFECYCLE:
        return {"ok": True, "state": agent_status.public_entry(state) if state else None,
                "queue_scheduled": False, "resolved_by": how, "identity": verdict}
    await asyncio.to_thread(report_seen.mark, body.get("agent"))
    # None = 그 세션의 소유자가 아니거나 은퇴한 세션의 이벤트(agent_status 「세션 소유자」).
    # 같은 pane을 물려받은 자식 프로세스의 Stop이 큐를 흘리거나 완료를 낭독하면 안 된다.
    ignored = state is None and event in agent_status._HOOK_EVENTS
    if ignored:
        how = "ignored"
    elif (agent_name == "claude" and not payload.get("agent_id")
          and verdict in (hook_identity.OK, hook_identity.UNKNOWN)):
        # 이어서 시작할 때 같은 권한 모드로 띄우기 위한 기록. 소유 세션의 본체 이벤트만 믿는다 —
        # 자식·하위 에이전트·pane 주장이 거짓인 훅은 위에서 이미 걸러졌다. 실패해도 훅 응답은 그대로.
        try:
            from session_catalog import permission_modes
            import time
            observed_ns = ts if ts is not None else time.time_ns()
            await asyncio.to_thread(permission_modes.record, payload.get("session_id"), payload.get("permission_mode"))
            if session and state and payload.get('permission_mode') is not None:
                if verdict != hook_identity.OK or _agent_pid is None:
                    await asyncio.to_thread(permission_modes.invalidate, payload.get('session_id'), observed_ns=observed_ns)
                    context = None
                else:
                    import agent_config_context
                    context = await asyncio.to_thread(agent_config_context.identify, session)
                if (context and context['tool'] == 'claude' and context['pid'] == _agent_pid
                        and state.get('session_id') == payload.get('session_id')):
                    await asyncio.to_thread(permission_modes.record, payload.get('session_id'),
                                            payload.get('permission_mode'), root=context['root'], observed_ns=observed_ns)
                elif context:
                    await asyncio.to_thread(permission_modes.invalidate, payload.get('session_id'), observed_ns=observed_ns)
        except Exception as e:  # noqa: BLE001
            if state and payload.get('permission_mode') is not None:
                try:
                    await asyncio.to_thread(permission_modes.invalidate, payload.get('session_id'), observed_ns=observed_ns)
                except Exception:
                    pass
            logger.debug("권한 모드 기록 실패: %s", type(e).__name__)
    released = bool((state or {}).get("released"))
    # 음성 실패는 상태 훅·큐 투입을 막지 않는다.
    if state is not None and not released:
        try:
            from voice_sessions import coordinator
            coordinator.completion(body, None if guessed else session or state.get("tmux_session"))
        except Exception as e:
            logger.warning("음성 완료 예약 실패: %s", type(e).__name__)
    # 턴 체크포인트(checkpoint_jobs.py) — 저장소별로 켠 곳에서만 동작하고, 기다리지 않으며(git은 `ckpt` 풀),
    # 훅 응답의 내용·시간을 바꾸지 않는다. 자식·은퇴 세션(state None)·서브에이전트·반납은 예약하지 않는다.
    if state is not None and not released:
        import checkpoint_jobs
        checkpoint_jobs.on_agent_event(event, state, payload, ts, agent=agent_name)
    # 2026-09-30 — 에이전트가 시작·끝나는 순간이 곧 pane의 실행 중 명령이 바뀌는
    # 순간이다. tmux엔 그 훅이 없어 세션 감시 주기(30초)를 기다리지 않게 알린다.
    import routes.system as _system_routes
    _system_routes.kick_sessions()

    # P4: 작업이 끝났다는 가장 정확한 신호가 stop 훅이다. 여기서 큐를 한 건 흘린다.
    # 유예 시간(VT_QUEUE_GRACE_SEC)은 queue_runner가 둔다 — 사용자가 곧바로
    # 직접 타이핑을 시작했을 수 있으므로 즉시 밀어 넣지 않는다.
    # A1: "stop 이벤트"라는 문자열이 아니라 **done 전이**를 트리거로 삼는다.
    # 상태 판정이 서버로 옮겨온 이상, 큐도 같은 판정을 봐야 한다(나중에 done에
    # 이르는 경로가 하나 더 생겨도 큐 쪽을 또 고칠 필요가 없다).
    queued = False
    if not guessed and not payload.get("agent_id") and (state or {}).get("status") == agent_status.DONE:
        try:
            import queue_runner
            import tmux_target
            # state는 on_event(stop)이 pop 직전에 건져준 {"cwd": ...} — 그리드 뷰와
            # 같은 방식으로 cwd를 세션 이름으로 특정해, 그 세션 몫 항목만 흘려보낸다.
            # A2 이후로는 3단 해석 결과를 그대로 쓴다 — cwd 추측(같은 cwd
            # 세션 둘이면 항상 None)보다 정확하다. 이번 이벤트가 특정하지
            # 못했으면 엔트리에 남아 있던 값(pre 때 pane id로 정한 것)을 쓴다.
            target = session or (state or {}).get("tmux_session")
            if not target:
                cwd = (state or {}).get("cwd")
                target = (await res_pools.run("proc", tmux_target.session_for_cwd, cwd,
                                              op="session_for_cwd", key=cwd, timeout=PANE_RESOLVE_TIMEOUT)
                          if cwd else None)
            # Codex처럼 pane을 신뢰할 수 없고 cwd도 모호한 경우, 미지정 큐
            # 항목을 현재 포커스 pane으로 보내면 다른 에이전트가 받는다.
            if target:
                queued = queue_runner.schedule_drain(session=target, session_scoped=True)
        except Exception as e:                       # 큐 문제로 훅 응답이 깨지면 안 된다
            logger.warning(f"큐 드레인 예약 실패: {e}")
    elif event == "session_start" and (state or {}).get("status") == agent_status.IDLE:
        # 에이전트가 막 열렸다 — 그 세션을 **지목해** 기다리던 항목(주로 에이전트
        # 메시지)만 흘려보낸다. 타깃 미지정 항목은 여전히 stop(done)의 몫이다.
        target = session or (state or {}).get("tmux_session")
        if target:
            try:
                import queue_runner
                queued = queue_runner.schedule_drain(session=target, session_scoped=True,
                                                     targeted_only=True)
            except Exception as e:
                logger.warning(f"큐 드레인 예약 실패: {e}")

    # 위임 — 자식 세션의 턴 종료·승인 대기를 부모에게 알린다(delegation.py). 실패가 훅 응답을 막으면 안 된다.
    _deleg_session = None if guessed else session or (state or {}).get("tmux_session")
    _deleg_status = (state or {}).get("status")
    if _deleg_session and _deleg_status in (agent_status.DONE, agent_status.WAITING, agent_status.WORKING):
        try:
            import delegation
            if _deleg_status == agent_status.WORKING:
                await asyncio.to_thread(delegation.on_child_working, _deleg_session)
            else:
                await asyncio.to_thread(delegation.on_agent_event, _deleg_session, _deleg_status, payload)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"위임 이벤트 처리 실패: {e}")

    public_state = agent_status.public_entry(state) if state else state
    # 반납은 agent_status가 이미 `release`로 알렸다(_on_status_change). 무시한 이벤트는
    # 화면에 보낼 상태가 없다.
    if state is not None and not released:
        await _broadcast_agent({"type": "agent_event", "event": event, "state": public_state,
                                "resolved_by": how})
    _kick_agents()

    out = {"ok": True, "state": public_state, "queue_scheduled": queued, "resolved_by": how,
           "identity": verdict}
    if event == "stop":
        # ntfy 완료 알림(server/tts_hook.sh — ntfy만 보낸다. agent_hook.sh가 stop 뒤에 부른다)을 보낼지. 훅은 서버 메모리의
        # 「보고 있는 화면」을 모르므로 여기서 알림 규칙 `external`로 판정해 돌려준다. 이 필드가 없거나(옛 서버) 서버에
        # 닿지 못하면 훅은 예전처럼 보낸다. False일 때만 생략한다.
        out["notify_external"] = await asyncio.to_thread(_external_notify_allowed, _deleg_session)
    return out


def _external_notify_allowed(session: Optional[str]) -> bool:
    try:
        import notify_rules
        ok, why = notify_rules.decide("external", sessions=[session], connected=notify_rules.ws_notify_connected)
        if not ok:
            logger.info("ntfy 완료 알림(훅) 생략 — %s", why)
        return ok
    except Exception as e:  # noqa: BLE001 — 판정 실패는 보내는 쪽
        logger.debug(f"알림 규칙 판정 실패(보냄): {type(e).__name__}")
        return True


# CLI 경로 기록 상태(pid → (pane, 시도 횟수, 끝남)). 같은 프로세스의 훅마다 프로세스 표를 다시 읽지 않는다.
_cli_recorded: dict[int, tuple[str, int, bool]] = {}
_CLI_RECORD_TRIES = 5


def _record_cli_now(pid: int, tool: str, pane: str) -> str:
    """'done'(기록함) · 'retry'(아직 런타임 행이 없거나 잠깐 읽지 못함) · 'stop'(그 pid가 더는 이 pane의 프로세스가 아님)."""
    import cli_resolve
    import tmux_runner
    from session_catalog import db as catalog_db
    found = cli_resolve.record_from_process(pid, tool)
    if not found:
        return "retry"
    # 읽은 뒤 다시 확인한다: 그 pid가 아직 이 pane 아래의 같은 프로세스인가(pid 재사용·세션 교체를 거른다).
    verdict, again = hook_identity.classify(pid, pane)
    if verdict not in (hook_identity.OK, hook_identity.CHILD) or again != pid:
        return "stop"
    # 세션은 이름이 아니라 pane이 속한 세션의 정체성 키로 찾는다 — 이름은 그 사이 다른 세션이 가져갈 수 있다.
    key = (tmux_runner.run_text(["display-message", "-p", "-t", pane, "#{session_id}:#{session_created}"], timeout=2) or "").strip()
    if not key:
        return "retry"
    return "done" if catalog_db.record_cli(key, found[0], found[1]) else "retry"


def _remember_cli(pid: int, tool: str, pane: str) -> None:
    """확인된 대화형 CLI 프로세스(hook_identity OK)에서 실행 파일 경로와 PATH를 읽어 세션 기록에 남긴다 — 재부팅 뒤
    이어서 시작이 서버 PATH에 기대지 않게(cli_resolve). 훅 응답을 늦추지 않도록 백그라운드에서.

    런타임 행이 아직 없으면(이어서 시작 직후 첫 훅이 목록 갱신보다 빠를 때) 다음 훅에서 다시 시도한다(최대 5번)."""
    if not isinstance(pane, str) or not re.fullmatch(r"%[0-9]+", pane):
        return
    seen = _cli_recorded.get(pid)
    if seen and seen[0] == pane and (seen[2] or seen[1] >= _CLI_RECORD_TRIES):
        return
    if len(_cli_recorded) > 512:
        _cli_recorded.clear()
    tries = seen[1] + 1 if seen and seen[0] == pane else 1
    _cli_recorded[pid] = (pane, tries, True)   # 도는 동안 같은 pid의 다른 훅이 겹치지 않게

    async def run():
        result = "retry"
        try:
            result = await asyncio.to_thread(_record_cli_now, pid, tool, pane)
        except Exception as e:  # noqa: BLE001 — 기록 실패는 훅을 막지 않는다
            logger.debug(f"CLI 경로 기록 실패: {type(e).__name__}")
        _cli_recorded[pid] = (pane, tries if result == "retry" else _CLI_RECORD_TRIES, result != "retry")

    try:
        asyncio.get_running_loop().create_task(run())
    except RuntimeError:
        _cli_recorded.pop(pid, None)


@router.post("/api/agent/report")
async def agent_report(request: Request):
    """A2 — pane 자기보고 (`fsh pane report`).

    Claude Code는 훅이 있지만 codex/aider/agy는 없다. 그 pane들이 스스로
    "나 지금 working이야"를 알릴 수 있는 유일한 경로다. pane id는 호출자가
    `$TMUX_PANE`으로 실어 보내고, 서버는 훅과 **같은 3단 해석**을 태운다.
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    state = str(body.get("state", "working"))
    session, how = await _resolve_pane(body.get("pane"), body.get("tmux"), body.get("cwd"))
    # 키는 세션 이름이 가장 안정적이다 — 같은 pane에서 여러 번 보고해도 한
    # 엔트리로 모이고, 훅 기반 엔트리(session_id 키)와도 섞이지 않는다.
    sid = body.get("session_id") or (f"pane:{session}" if session else f"pane:{body.get('pane') or 'unknown'}")
    try:
        ent = agent_status.report(
            sid, state, session=session, cwd=body.get("cwd"), agent=body.get("agent")
        )
    except ValueError as e:
        return {"ok": False, "error": "bad_state", "reason": str(e)}

    # N9 — 이 CLI가 자기보고 경로를 쓴다는 사실을 남긴다. 커버리지 표가
    # 그걸 읽어 path="report"(→ trust:high)를 준다. 보고한 agent 이름이
    # 없으면 어느 CLI인지 알 수 없으므로 기록하지 않는다(추측 금지).
    await asyncio.to_thread(report_seen.mark, body.get("agent"))

    public_ent = agent_status.public_entry(ent)
    msg = {"type": "agent_event", "event": "report", "state": public_ent, "resolved_by": how}
    await _broadcast_agent(msg)
    _kick_agents()
    return {"ok": True, "session": session, "resolved_by": how, "state": public_ent}


@router.get("/api/agent/status")
async def agent_status_get(request: Request):
    # 기존 필드(active/all)는 그대로 둔다 — 하위호환. A1에서 각 엔트리에
    # status가 추가됐고, 소비자는 그걸 그대로 쓰면 된다(파생 금지).
    return _view_for(request, {"active": _public_active(agent_status.all_active()), "all": _public_state(agent_status.visible_state())})


class AckRequest(BaseModel):
    tmux_session: str = Field(min_length=1, max_length=128)
    # 확인한 완료 턴(`turn`). 그 뒤에 새 완료가 왔으면 그건 치우지 않는다. 없으면(옛 화면) 지금 완료를 치운다.
    turn: int | None = Field(default=None, ge=0)


class SeenRequest(BaseModel):
    tmux_session: str = Field(min_length=1, max_length=128)
    turn: int = Field(ge=0)


class SeenResponse(BaseModel):
    ok: bool
    seen: int


class AckResponse(BaseModel):
    ok: bool
    acked: int


@human_router.post("/api/agent/ack", response_model=AckResponse)
async def agent_ack(body: AckRequest):
    """사용자가 그 세션의 완료를 확인했다 → 서버의 done을 idle로 내린다.

    화면만 idle로 바꾸면 서버의 done이 30분 TTL까지 남아, 다음 스냅샷(15초 하트비트)이
    "idle→done 전이"로 읽혀 완료와 「확인하지 않음」이 되살아났다. 서버가 내리면 모든 기기가
    같은 idle을 받는다(`ack` 이벤트가 /ws-agent로 나간다)."""
    return {"ok": True, "acked": agent_status.ack_session(body.tmux_session, turn=body.turn)}


@human_router.post("/api/agent/seen", response_model=SeenResponse)
async def agent_seen(body: SeenRequest):
    """사람이 그 세션의 완료(턴 `turn`)를 봤다 — 「확인 안 함」 표시를 모든 기기에서 내린다(D4). done은 그대로다."""
    return {"ok": True, "seen": agent_status.mark_seen(body.tmux_session, body.turn)}


@router.websocket("/ws-agent")
async def ws_agent(websocket: WebSocket):
    global _agents_last
    # codex review fix: VT_TOKEN 보호
    from routes.pty import _ws_auth_token
    token = _ws_auth_token(websocket)
    if token is None:
        await websocket.close(code=4001)
        return
    await websocket.accept()
    _remember_loop()
    _agent_event_clients.add(websocket)
    _ensure_agents_loop()
    loop = asyncio.get_running_loop()
    last_pong = loop.time()

    async def _hb():
        nonlocal last_pong
        while True:
            await asyncio.sleep(_HB_INTERVAL)
            if loop.time() - last_pong > _HB_TIMEOUT:
                try:
                    await websocket.close(code=1001, reason="heartbeat timeout")
                except Exception:
                    pass
                return
            try:
                await websocket.send_text(json.dumps({"type": "ping"}))
                # A6 검증에서 발견한 갭: TTL 만료(working 15분→idle, waiting
                # 2분→working 등)는 sweeper가 **서버 안에서 조용히** 일으키는
                # 전이라 어떤 이벤트도 발생하지 않는다. 그래서 클라이언트는
                # 다음 훅 이벤트가 올 때까지 만료된 상태를 계속 그리고 있었다
                # (실제로 화면은 waiting, 서버는 working인 상태를 재현했다).
                # 하트비트마다 상태 스냅샷을 함께 실어 최대 지연을 한 주기로
                # 묶는다 — get_state()가 sweep()을 태우므로 조회 없는 서버에서도
                # 만료가 제때 도는 부수 효과가 있다. detect_all()(프로세스 스캔)은
                # 여기 넣지 않는다(비싸다 — 그건 agents_change 때만).
                await websocket.send_json(_view_for(websocket, {
                    "type": "agent_status_sync",
                    "all": _public_state(agent_status.visible_state()),
                }))
            except Exception:
                return

    hb_task = asyncio.create_task(_hb())
    session_watchdog = auth.spawn_session_watchdog(websocket, token)
    try:
        # snapshot: active state + 현재 detect 결과 (frontend가 폴링 안 해도 즉시 반영).
        # GET /api/agents와 같은 값이어야 한다 — 예전엔 엔트리 우선 규칙(ADR-34)이
        # 빠진 detect_all()만 보내 레일(폴링)과 탭 마크(스냅샷)가 어긋날 수 있었다.
        agents_now = await asyncio.to_thread(_agents_now)
        _agents_last = agents_now
        await websocket.send_json(_view_for(websocket, {
            "type": "agent_snapshot",
            "active": _public_active(agent_status.all_active()),
            # A1: 재접속·새로고침 시 done/waiting까지 복원되려면 active(=도구
            # 실행 중)만으론 부족하다 — 상태를 가진 엔트리 전체를 함께 보낸다.
            "all": _public_state(agent_status.visible_state()),
            "agents": agents_now,
        }))
        prober = wsutil.Prober()
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if msg.get("type") == "pong":
                last_pong = loop.time()
            elif wsutil.is_probe(msg):
                await wsutil.send_probe_ack(websocket, prober.ack_for(msg))
            elif msg.get("type") == "visibility":
                from routes.system import handle_visibility
                handle_visibility(websocket, _agent_hidden, raw, _kick_agents)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        hb_task.cancel()
        session_watchdog.cancel()
        _agent_event_clients.discard(websocket)
        _agent_hidden.discard(websocket)
