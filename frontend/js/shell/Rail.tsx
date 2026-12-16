// 레일 252px. 행 = tmux 세션(docs/ref/terminal.md 「Rail」). 구역은 둘 —
// 「개입 필요」(waiting, 접고 끌 수 있다)와 「세션」(묶음 헤더 + 칸 순서 구성원, 나머지 단독은 이름순). 묶지 않음·
// 잠자는 중 구역(폐지)과 상태 우선순위 정렬은 없다. 워크트리는 행의 브랜치 줄로만 남는다.
// 원격 호스트는 화면 전체를 그 맥으로 전환하는 방식(core/host-route.js)이라 같은
// 행 구성을 쓴다 — 목록은 그 맥의 API(중계)에서 온다.
//
// ⚠ 이 파일은 core/store.js·layout/store.js·agent/state.js·term/session.js를
// 직접 import하지 않는다(panels/viewer-lazy.js·shell/Hud.tsx와 같은 이유 —
// 지연 청크가 이들을 정적 import하면 Vite lib 모드가 상태를 복제한다,
// ADR-26/N35 커밋 참고). 전부 그 파일들이 이미 노출해 둔 window 브리지로만
// 읽는다. vtFetch·getAction만 main.js가 인자로 넘긴다(Hud.tsx와 같은 이유).
import { createSignal, createMemo, createEffect, onCleanup, untrack, For, Show } from 'solid-js';
import { Portal } from 'solid-js/web';
import { t } from '../core/i18n.js';
import {
  buildRailLists, rowMenuItems, runRowMenu, renameViewGroup,
  ATTENTION_COLLAPSED_KEY, ATTENTION_SHOW_KEY, LINEAGE_KEY, VIEW_KEY, ORDER_KEY, encodeLineagePrefs, encodeRailView, encodeRailOrder,
  toggleGroupCollapsed,
  kidsProgress, canShareName,
  type SessionRow,
} from './rail-data.js';
import { buildRepoTree, flattenRows, moveInOrder, orderKey, OUTSIDE_KEY, type RepoGroup, type ProjectLike } from './repo-tree.js';
import { RepoBranch } from './RepoBranch.js';
import { SessionNode } from './SessionNode.js';
import { ProjectEnded } from './ProjectEnded.js';
import {
  buildHostMenu, hostDetail, LOCAL_HOST,
  type HostEntry,
} from './host-data.js';
import {
  actionSessionId, collectSessionRows, pollFetch, isNoResponse,
  useAgentVersion, useSessionsVersion, useLayoutVersion, syncAgentsFromServer,
  type RailDeps,
  createDiffWatcher,
} from './rail-fetch.js';
import { createRailPrefs } from './rail-prefs.js';
import { Menu, ROW_MENU_ICON, Row, type MenuItem } from './RailRow.js';
import { RailHoverCard, type HoverCardSource } from './RailHoverCard.js';
import { buildHoverCard } from './rail-hover-card.js';
import { NativeChildren, hasNativeChildren } from './NativeChildren.js';
import { ArchiveView, ArchiveEntry, type CatalogSnapshot } from './ArchiveView.js';
import { renameSession as renameCatalogSession } from '../history/session-actions.js';
import { historyApi } from '../history/api.js';
import { icon } from '../ui/icons.js';
import { shellIcon } from '../ui/icons-shell.js';

export type { RailDeps } from './rail-fetch.js';
import { RepoVisibility } from './RepoVisibility.js';
import { RepoMarkPicker } from './RepoMarkPicker.js';
import { MARKS_KEY, encodeRepoMarks, markOf, withMark, type RepoMark } from './repo-marks.js';
import { RailViewSettings, RailCleanupSettings } from './RailSettings.js';
import { onWorkspaceEvent } from '../core/workspace-ws.js';
// 상태 없는 순수 모듈이라 지연 청크에 복제돼도 된다(위 ⚠의 예외).
import { createPoll, isStale } from '../core/poll.js';

// tmux 목록(attached·cwd)의 정본은 `/ws-workspace`의 `tmux_sessions` push다
// (서버가 바뀌었을 때만 보낸다). 이 폴링은 그 채널이 끊긴 동안의 안전망(예전 5초).
const SESSIONS_SAFETY_POLL_MS = 60000;
// 에이전트 상태·세부·이름의 정본은 /ws-agent push다(agent/state.js). 이 폴링은
// 그 채널이 끊긴 동안을 위한 안전망이라 길게 둔다(예전 4초 → 60초).
const AGENT_SAFETY_POLL_MS = 60000;
// N8(30-worktree.md). **정본은 `/ws-workspace`의 `worktrees_changed` push다** —
// 이 폴링은 WS가 끊긴 동안과, 터미널에서 직접 `git worktree add`를 해서 서버가
// 변경을 모르는 경우를 위한 안전망이다. 8초였을 땐 서버가 매번 저장소마다 git
// 서브프로세스를 도는 1~2초 작업을 다시 했다(캐시 TTL 5초 < 폴링 8초라 적중률 0).
const WORKTREES_POLL_MS = 60000;
// C1 — 호스트 목록. 서버가 원격 세션을 30초 캐시하므로(routes/hosts.py) 그보다
// 짧게 불러도 네트워크 왕복이 늘지 않는다. 15초면 "호스트가 꺼졌다"를 반 캐시
// 주기 안에 알아챈다.
const HOSTS_POLL_MS = 15000;
// 보관 세션 카탈로그(로컬에서만). 레일의 가장 짧은 주기라 갱신 지연 판정의 기준이다.
const CATALOG_POLL_MS = 5000;
// 폭·접힘은 작업대(Workbench.tsx)가 정한다 — 사이드바 폭은 활동 전체가 하나를 쓴다
// (`ui.side.*`, shell/side-prefs.js). 레일은 받은 접힘 상태대로 그리기만 한다.

export interface RailProps {
  deps: RailDeps;
  /** 사이드바가 접혀 48px 띠로 그려지는가(세션 활동일 때만 의미가 있다). */
  collapsed: () => boolean;
  /** 레일 머리의 접기/펼치기 버튼 — 작업대의 사이드바 토글과 같은 동작이다. */
  onToggleCollapse: () => void;
  /** waiting 세션 수가 바뀔 때 — 활동 막대 「세션」 배지(Workbench.tsx). 레일 설정의 숨김과 무관하게 센다. */
  onWaitingCount?: (n: number) => void;
}

export function Rail(props: RailProps) {
  const sessionsVersion = useSessionsVersion();
  const agentVersion = useAgentVersion();
  const layoutVersion = useLayoutVersion();

  const [tmuxSessions, setTmuxSessions] = createSignal<any[]>([]);
  // 에이전트 상태·세부·이름은 공용 저장소(agent/state.js)에서 읽는다(rail-fetch.ts의
  // collectSessionRows). 행 메모가 agentVersion()을 구독하므로 저장소가 바뀌면 다시 계산된다.
  // ADR-29 B — 워크트리 행 대신 저장소·브랜치 배지 텍스트의 입력으로만
  // 쓴다(자동 그룹 제안·색점은 둘 다 2026-09-18 후속에서 없앴다).
  // /api/worktrees(평면) 대신 /api/repos(저장소별로 이미 묶임, 2단계에서
  // 만들고 아무도 안 쓰던 그 라우트)를 쓴다 — wt_id → repoId 매핑을 직접
  // 계산할 필요가 없어진다.
  const [repos, setRepos] = createSignal<any[]>([]);
  // §1 — 탐색이 200개 상한에서 잘렸다. 조용히 자르면 "몇 개가 안 보인다"가
  // 정확히 이 기능을 만들게 한 그 버그로 읽힌다.
  const [truncated, setTruncated] = createSignal(false);
  const [hiddenCount, setHiddenCount] = createSignal(0);
  const [repoSheet, setRepoSheet] = createSignal(false);
  // 개입 필요 구역의 표시·접힘(device 스코프 설정의 거울).
  const { prefs, set: setPref } = createRailPrefs();
  const toggleAttentionCollapsed = () => setPref(ATTENTION_COLLAPSED_KEY, !prefs().attentionCollapsed);

  const railTitle = () => t('세션');
  const [diffTick, setDiffTick] = createSignal(0); // git 조회가 끝나면 다시 그리라는 신호
  // 2026-09-30 — 세션 cwd의 변경 알림. 오면 캐시가 dirty가 되고, 다시 셀 수 있는
  // 때(rail-fetch.ts의 간격 규칙)에 한 번 다시 그려 그 행이 fetchDiffCount를 부르게 한다.
  const diffWatcher = createDiffWatcher(() => setDiffTick((n) => n + 1));
  createEffect(() => diffWatcher.sync(tmuxSessions().filter((t: any) => !t.context).map((t: any) => t.cwd)));
  onCleanup(() => diffWatcher.dispose());
  const collapsed = () => props.collapsed();
  // 행 메뉴 — ⋯ 버튼과 우클릭이 같은 상태를 연다. 대상은 항상 세션 하나다.
  const [ctxMenu, setCtxMenu] = createSignal<{ x: number; y: number; row: SessionRow } | null>(null);
  const [hosts, setHosts] = createSignal<HostEntry[]>([]);
  const [hostMenu, setHostMenu] = createSignal<{ x: number; y: number } | null>(null);
  // 저장소 표식 선택판(머리 우클릭) — 대상은 저장소 id(묶음 key). 값은 그 맥의 전역 설정(repo-marks.ts).
  const [markMenu, setMarkMenu] = createSignal<{ x: number; y: number; id: string; name: string } | null>(null);
  const setRepoMark = (id: string, mark: Partial<RepoMark> | null) => setPref(MARKS_KEY, encodeRepoMarks(withMark(prefs().marks, id, mark)));
  // 2026-09-28(사용자 요청) — 스위처는 이제 목록 필터가 아니라 **화면 전체의
  // 전환**이다(core/host-route.js). 이 화면이 보고 있는 맥은 부팅 때 정해지고,
  // 레일의 세션 행은 그 맥의 API(중계)에서 오므로 로컬과 같은 경로로 그린다.
  const viewHostId = String((window as any).vtRelayHost?.() || LOCAL_HOST);
  const [catalog, setCatalog] = createSignal<CatalogSnapshot | null>(null);
  // 목록의 저장소(저장소 = CLI를 켠 곳, /api/session-catalog/projects) — 세션이 없어도 묶음이 남는다. 이 맥 전용.
  const [projects, setProjects] = createSignal<ProjectLike[]>([]);
  // 보관함의 대화 수(보관함은 대화 단위 — 저장소 2차). 저장소 목록 API가 같이 준다.
  const [archivedCount, setArchivedCount] = createSignal(0);
  // 보관함을 열면 같은 자리의 목록이 보관된 세션으로 바뀐다(탭은 없다).
  const [archiveOpen, setArchiveOpen] = createSignal(false);
  // 갱신 지연 표식 — 폴링이든 push든 서버에서 새 값을 마지막으로 받은 시각.
  // 가장 짧은 폴링(카탈로그 5초)을 기준으로 두 주기(최소 90초, core/poll.js)를 넘기면 띄운다.
  const mountedAt = Date.now();
  let lastOkAt = 0;
  const [stale, setStale] = createSignal(false);
  const checkStale = () => setStale(isStale(lastOkAt, CATALOG_POLL_MS, Date.now(), mountedAt));
  const markOk = () => { lastOkAt = Date.now(); checkStale(); };
  const onSettled = (ok: boolean) => { if (ok) markOk(); else checkStale(); };
  const staleTimer = setInterval(checkStale, 15000);
  onCleanup(() => clearInterval(staleTimer));

  let catalogRequest = 0;
  const refreshCatalog = async () => {
    if (viewHostId !== LOCAL_HOST) return;
    const request = ++catalogRequest;
    try {
      // 실행 중 세션의 카탈로그 기록(최근 활동·이름 변경·작업 기록)과 저장소 목록. 끝난 것은 저장소의 「종료 N」(대화)이
      // 펼칠 때 따로 받고(ProjectEnded.tsx), 보관한 것은 보관함 화면(ArchiveView)이 받는다.
      const [data, list] = await Promise.all([
        historyApi('/api/session-catalog?' + new URLSearchParams({ archived: 'false', limit: '200', order: 'activity' }), { conditional: true }),
        historyApi('/api/session-catalog/projects', { conditional: true }).catch(() => null),
      ]);
      if (request !== catalogRequest) return;
      setCatalog(data);
      if (list && Array.isArray(list.projects)) { setProjects(list.projects); setArchivedCount(Number(list.archived_count) || 0); }
    } catch (e) {
      // 옛 호스트(카탈로그 없음)는 지금의 라이브 레일을 그대로 쓴다. 답 자체가 없던
      // 실패(마감·네트워크)만 폴러에 알려 간격을 늘린다.
      if (isNoResponse(e)) throw e;
    }
  };
  // 카탈로그 폴링 — 이전 조회가 안 끝났으면 건너뛰고 실패하면 간격을 늘린다(core/poll.js).
  // 「더 보기」(more)는 사용자가 누른 일이라 폴러를 거치지 않는다.
  const catalogPoll = createPoll(() => refreshCatalog(), { interval: CATALOG_POLL_MS, immediate: true, onSettled });
  catalogPoll.start();
  const catalogChanged = () => { catalogPoll.kick(); };
  window.addEventListener('vt:catalog-changed', catalogChanged);
  onCleanup(() => { catalogPoll.stop(); window.removeEventListener('vt:catalog-changed', catalogChanged); });


  // compact(<720px)에서는 이 데스크톱 Rail이 CSS로 숨고 mobile-nav가 Fleet을
  // 마운트한다. 예전엔 숨은 Rail도 계속 살아 있어 Fleet과 똑같은 tmux·agent·git
  // 조회를 중복 실행했다. 마운트 자체는 반응형 전환을 위해 유지하되, 보이지 않는
  // 동안 네트워크/서브프로세스 폴링만 쉰다.
  const desktopMq = typeof window.matchMedia === 'function'
    ? window.matchMedia('(min-width: 720px)')
    : null;
  const railPollingActive = () => desktopMq ? desktopMq.matches : window.innerWidth >= 720;

  let tmuxRevision = 0;
  // 아래 refresh*는 폴러(core/poll.js)를 통해서만 불린다 — 실패를 던져 간격을 늘리게
  // 하고, 진행 중이면 겹쳐 쏘지 않는다. 즉시 다시 읽어야 할 때는 kick()을 부른다.
  const refreshSessions = async () => {
    if (!railPollingActive()) return;
    const request = ++tmuxRevision;
    const list = await pollFetch<any[]>(props.deps, '/api/tmux/sessions');
    if (request === tmuxRevision && Array.isArray(list)) setTmuxSessions(list);
  };
  const refreshAgent = async () => {
    if (!railPollingActive()) return;
    if (!(await syncAgentsFromServer(props.deps))) throw new Error('agent: no response');
  };
  // ADR-29 B — /api/worktrees(평면) 대신 /api/repos(저장소별로 이미 묶임).
  const refreshRepos = async () => {
    if (!railPollingActive()) return;
    const data = await pollFetch<{ repos?: any[]; truncated?: boolean; hiddenCount?: number } | null>(
      props.deps, '/api/repos',
    );
    if (!data) return;
    setRepos(data.repos || []);
    setTruncated(!!data?.truncated);
    setHiddenCount(Number(data?.hiddenCount) || 0);
  };
  // C1 — 로컬+원격을 한 목록으로. 실패하면(라우터가 없는 옛 서버 등) 빈 배열이
  // 남아 스위처가 아예 안 그려진다 — 멀티호스트를 안 쓰는 사람에게는 그게 맞다.
  const refreshHosts = async () => {
    if (!railPollingActive()) return;
    try {
      const data = await pollFetch<{ hosts?: HostEntry[] } | null>(props.deps, '/api/hosts');
      if (data?.hosts) { setHosts(data.hosts); (window as any).setHostSessionAliases?.(data.hosts); }
    } catch (e) {
      if (isNoResponse(e)) throw e;   // 옛 서버(404)는 실패가 아니다 — 간격을 늘리지 않는다
    }
  };

  const sessionsPoll = createPoll(refreshSessions, { interval: SESSIONS_SAFETY_POLL_MS, onSettled });
  const agentPoll = createPoll(refreshAgent, { interval: AGENT_SAFETY_POLL_MS, onSettled });
  const reposPoll = createPoll(refreshRepos, { interval: WORKTREES_POLL_MS, onSettled });
  const hostsPoll = createPoll(refreshHosts, { interval: HOSTS_POLL_MS, onSettled });
  const railPolls = [sessionsPoll, agentPoll, reposPoll, hostsPoll];
  for (const p of railPolls) p.start();
  const refreshAll = () => { for (const p of railPolls) p.kick(); };
  refreshAll();
  const onViewportChange = (e: MediaQueryListEvent) => {
    // compact에서 쉴 동안 놓친 상태를 데스크톱으로 돌아오는 즉시 한 번 맞춘다.
    if (e.matches) refreshAll();
  };
  desktopMq?.addEventListener('change', onViewportChange);
  // 서버가 워크트리 생성·삭제·열기 때 쏘는 push. 폴링(60초)보다 훨씬 빠르게
  // 반영되고, 평시에는 요청이 아예 나가지 않는다.
  const offWt = onWorkspaceEvent('worktrees_changed', () => { reposPoll.kick(); });
  const offSessions = onWorkspaceEvent('tmux_sessions', (msg: any) => {
    if (Array.isArray(msg?.sessions)) { tmuxRevision += 1; setTmuxSessions(msg.sessions); markOk(); }
  });
  // 2026-09-28 — 원격 세션 생성·종료·이름 변경 직후(term/remote.js). 15초 주기를
  // 기다리면 방금 만든 세션이 목록에 없어 "안 됐나?" 하고 또 누른다.
  const onHostsChanged = () => { hostsPoll.kick(); };
  window.addEventListener('vt:hosts-changed', onHostsChanged);
  onCleanup(() => window.removeEventListener('vt:hosts-changed', onHostsChanged));
  onCleanup(() => {
    for (const p of railPolls) p.stop();
    desktopMq?.removeEventListener('change', onViewportChange);
    offWt();
    offSessions();
  });

  // 키맵(worktreeNew, core/keymap.js) · 팔레트 등 이 파일을 정적 import 못 하는
  // 곳(위 파일 상단 주석과 같은 이유)이 다이얼로그를 열 수 있도록 하는 브리지.
  // ADR-29 C — 워크트리 만들기 다이얼로그가 레일 자신이 아니라 저장소 시트
  // (RepoVisibility.tsx) 안으로 옮겨갔다 — 이 브리지는 이제 그 시트를 연다.
  // 시트 안에서 저장소를 고르고 "+ 워크트리"를 눌러야 실제 다이얼로그가 뜬다.
  (window as any).vtOpenWorktreeDialog = () => setRepoSheet(true);
  onCleanup(() => { if ((window as any).vtOpenWorktreeDialog) delete (window as any).vtOpenWorktreeDialog; });

  // 세션 스토어(sessionsVersion)가 바뀔 때마다(탭 추가/삭제/전환) 실제 목록을
  // 다시 구성한다 — window.allSessions()가 진짜 웹 세션 맵의 단일 출처다.
  // C1 — 저장된 값이 아직 등록된 호스트를 가리키는지. 목록이 아직 안 왔을 때
  // (hosts()가 빈 배열) 로컬로 튕기지 않도록 목록이 비면 저장값을 그대로 쓴다.
  const activeHost = createMemo(() => hosts().find((h) => h.id === viewHostId) || null);
  // 전환해 둔 맥이 꺼져 있으면 세션 목록이 비는데, 그걸 "세션이 없다"로 보이면 안 된다.
  const viewHostOffline = createMemo(() => viewHostId !== LOCAL_HOST && !!activeHost() && !activeHost()!.online);

  // 행은 tmux 세션 목록이 출처다(열려 있지 않은 세션까지 나온다).
  // 이름을 편집 중에는 메모를 얼린다 — 폴링·push마다 새 객체 배열을 돌려주면 <For>가 행
  // DOM을 통째로 다시 만들어 편집 중이던 <input>이 뜯겨나가고 강제 blur로 입력값이 그대로
  // 커밋됐다(2026-09-21 사용자 보고). 끝나면 다음 갱신이 바로 따라잡는다.
  const [editingSessionKey, setEditingSessionKey] = createSignal<string | null>(null);
  let lastRows: SessionRow[] = [];
  const rows = createMemo<SessionRow[]>((prev) => {
    if (editingSessionKey()) return prev ?? lastRows;
    // 구독 트리거용 — 값 자체는 안 쓴다. diffTick: git 조회 완료·변경 알림.
    sessionsVersion(); agentVersion(); layoutVersion(); diffTick();
    const out = collectSessionRows({
      tmux: tmuxSessions(),
      repos: repos(),
      groups: (window as any).getSessionViewGroups?.() || (window as any).getTabGroups?.() || [],
      deps: props.deps,
      onDiff: () => setDiffTick((n) => n + 1),
    });
    lastRows = out;
    return out;
  });

  // 활동 막대 「세션」 배지 — 지금 입력을 기다리는 세션 수. 개입 필요 구역을 숨겨도 센다(그때가 더 필요하다).
  const waitingCount = createMemo(() => rows().filter((r) => r.status === 'waiting').length);
  createEffect(() => props.onWaitingCount?.(waitingCount()));
  onCleanup(() => props.onWaitingCount?.(0));
  const hideAttention = () => setPref(ATTENTION_SHOW_KEY, false);

  const lists = createMemo(() => buildRailLists(rows(), prefs()));
  // 저장소 묶음은 질문이 온(개입 필요) 세션도 **그대로 품는다** — 위쪽 「개입 필요」 구역은 같은 세션을 추가로 한 번 더 보여 줄 뿐이다.
  // 예전에는 개입 필요에 올라간 행을 묶음에서 뺐고(2.13.1까지), 저장소의 마지막 세션이 질문을 받으면 그 저장소가 「세션 없는
  // 저장소」가 되어 정렬이 바뀌거나 사라진 것처럼 보였다(답하면 돌아왔다). 같은 세션이 두 곳에 보이므로 이름 바꾸기 입력칸·순서 끌기는
  // 한 곳에서만 동작하게 한다(attentionProps · nodeProps의 editing).
  // ── 저장소 가지 그래프(설계 P1·P2 → 저장소 2차) ───────────────────────────────
  // 저장소(CLI를 켠 곳, 세션이 없어도 남음) → (메인 · 워크트리 가지) → 세션 → 위임 하위 · 「종료 N」(끝난 대화). 정렬은 기기별
  // 설정(보기 탭): 저장소 등록순·세션 만든 순이 기본, 이름순·최근 활동, 「입력 대기 먼저」. 손으로 끌어 정하는 순서는 없다.
  const rowKey = (r: SessionRow) => r.tmuxName || r.name;
  const attentionKeys = createMemo(() => new Set(lists().attention.map(rowKey)));   // rowKey보다 앞에 두면 createMemo가 바로 돌아 선언 전 참조 오류다
  const mainBranches = createMemo(() => {
    const m = new Map<string, string | null>();
    for (const repo of repos()) {
      const main = (repo.worktrees || []).find((w: any) => w.isMain);
      if (main && typeof main.path === 'string') m.set(main.path, main.branch || null);
    }
    return m;
  });
  const activityByKey = createMemo(() => {
    const m = new Map<string, number>();
    for (const c of catalog()?.sessions || []) if (c.physical_key && c.ended == null) m.set(c.physical_key, Number(c.last_activity) || 0);
    return m;
  });
  // 이름을 고치는 동안은 그래프도 얼린다 — 카탈로그 폴링(5초)마다 새 묶음 객체가 오면 <For>가 칸을 다시 만들어 편집 중이던
  // 입력창이 뜯겨 나간다(행 메모를 얼리는 것과 같은 이유, 위 rows 주석).
  const tree = createMemo<RepoGroup<SessionRow>[]>((prev) => editingSessionKey() && prev ? prev : buildRepoTree({
    rows: lists().sessions,
    projects: viewHostId === LOCAL_HOST ? projects() : [],
    mainBranches: mainBranches(),
    activityOf: (r) => (r.physicalKey && activityByKey().get(r.physicalKey)) || Number(r.since || 0),
    sort: prefs().sort,
    order: prefs().order,
  }));
  const flip = (list: string[], name: string) => (list.includes(name) ? list.filter((n) => n !== name) : [...list, name]);
  const toggleKids = (name: string) => setPref(LINEAGE_KEY, encodeLineagePrefs(flip(prefs().kidsCollapsed, name)));
  const kidsCollapsed = (r: SessionRow) => prefs().kidsCollapsed.includes(rowKey(r));
  // 접힘·「종료 N」 펼침은 저장소 경로를 열쇠로 기기별(rail.view)에 둔다 — 세션이 바뀌어도 같은 저장소면 그대로.
  const repoKey = (g: RepoGroup<SessionRow>) => (g.key === OUTSIDE_KEY ? OUTSIDE_KEY : g.root || g.key);
  const repoCollapsed = (g: RepoGroup<SessionRow>) => prefs().view.groupsCollapsed.includes('repo:' + repoKey(g));
  const endedOpen = (g: RepoGroup<SessionRow>) => prefs().view.groupsCollapsed.includes('ended:' + repoKey(g));
  const toggleView = (id: string) => setPref(VIEW_KEY, encodeRailView({ ...prefs().view, groupsCollapsed: toggleGroupCollapsed(prefs().view.groupsCollapsed, id) }));
  // 저장소에 세션이 새로 들어오면(그 저장소에서 새 세션을 열었거나, 저장소 밖에서 `cd`로 옮겨 왔다) 접혀 있던 그 저장소를 연다.
  // 처음 그려질 때의 세션은 기준선일 뿐이라 열지 않는다 — 일부러 접어 둔 저장소가 새로고침 뒤에도 접혀 있어야 한다.
  // 저장소 밖 묶음은 대상이 아니다(저장소가 아니다).
  let seenByRepo: Map<string, Set<string>> | null = null;
  let baselineTimer: ReturnType<typeof setTimeout> | undefined = setTimeout(() => { baselineTimer = undefined; if (!seenByRepo) seenByRepo = new Map(); }, 3000);
  onCleanup(() => { if (baselineTimer) clearTimeout(baselineTimer); });
  createEffect(() => {
    const cur = new Map<string, Set<string>>();
    for (const g of tree()) cur.set(repoKey(g), new Set(flattenRows([g]).map((e) => rowKey(e.row))));
    const prev = seenByRepo;
    seenByRepo = cur;
    if (!prev) {
      // 세션이 아직 안 읽힌 채로 기준선을 잡으면 첫 목록이 전부 「새로 생김」이 된다 — 하나라도 보일 때까지(또는 3초) 기다린다.
      if ([...cur.values()].every((s) => s.size === 0)) seenByRepo = null;
      else if (baselineTimer) { clearTimeout(baselineTimer); baselineTimer = undefined; }
      return;
    }
    const open: string[] = [];
    for (const g of tree()) {
      if (!g.repository) continue;
      const k = repoKey(g);
      const before = prev.get(k);
      const added = [...(cur.get(k) || [])].some((r) => !before || !before.has(r));
      if (added && untrack(() => repoCollapsed(g))) open.push('repo:' + k);
    }
    if (!open.length) return;
    untrack(() => setPref(VIEW_KEY, encodeRailView({ ...prefs().view, groupsCollapsed: prefs().view.groupsCollapsed.filter((x) => !open.includes(x)) })));
  });
  // ── 수동 정렬(정렬 설정 「세션: 수동」) — 같은 가지(메인 또는 같은 워크트리·폴더) 안에서만 옮긴다. 하위 세션은 부모를 따른다.
  // 순서는 그 맥의 전역 설정(ORDER_KEY)이라 그 맥을 보는 모든 기기가 같다. 저장할 때 지금 보이는 최상위 세션만 남긴다.
  const manual = () => prefs().sort.sessions === 'manual';
  const laneOf = (row: SessionRow): SessionRow[] | null => {
    const k = orderKey(row);
    if (!k) return null;
    for (const g of tree()) for (const l of g.lanes) if (l.sessions.some((s) => orderKey(s.row) === k)) return l.sessions.map((s) => s.row);
    return null;
  };
  const moveRow = (row: SessionRow, target: SessionRow, place: 'before' | 'after') => {
    const lane = laneOf(row);
    if (!lane || !lane.some((r) => orderKey(r) === orderKey(target))) return;   // 다른 가지로는 못 옮긴다
    const visible = flattenRows(tree()).filter((e) => !e.kid).map((e) => orderKey(e.row)).filter(Boolean);
    setPref(ORDER_KEY, encodeRailOrder(moveInOrder(prefs().order, visible, orderKey(row), orderKey(target), place)));
  };
  const moveBy = (row: SessionRow, step: -1 | 1) => {
    const lane = laneOf(row);
    const i = lane ? lane.findIndex((r) => orderKey(r) === orderKey(row)) : -1;
    const target = lane && i >= 0 ? lane[i + step] : undefined;
    if (target) moveRow(row, target, step < 0 ? 'before' : 'after');
  };
  const ORDER_MIME = 'text/vt-rail-order';
  const [dropAt, setDropAt] = createSignal<{ key: string; place: 'before' | 'after' } | null>(null);
  let draggingKey = '';
  const isTop = (row: SessionRow) => !!laneOf(row);
  const onOrderDragOver = (e: DragEvent, row: SessionRow) => {
    if (!manual() || !draggingKey || !e.dataTransfer?.types.includes(ORDER_MIME)) return;
    const lane = laneOf(row);
    if (!lane || !lane.some((r) => orderKey(r) === draggingKey) || orderKey(row) === draggingKey) { setDropAt(null); return; }
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    setDropAt({ key: orderKey(row), place: e.clientY < r.top + r.height / 2 ? 'before' : 'after' });
  };
  const onOrderDrop = (e: DragEvent, row: SessionRow) => {
    const at = dropAt();
    setDropAt(null);
    if (!manual() || !at || at.key !== orderKey(row) || !e.dataTransfer?.types.includes(ORDER_MIME)) return;
    e.preventDefault();
    const moved = flattenRows(tree()).find((x) => !x.kid && orderKey(x.row) === draggingKey)?.row;
    if (moved) moveRow(moved, row, at.place);
  };
  const onOrderDragEnd = () => { draggingKey = ''; setDropAt(null); };
  // 접힌 띠(48px)의 칸 순서 — 개입 필요가 위, 나머지는 펼친 가지와 같은 순서.
  const compact = createMemo(() => {
    const top = lists().attention.map((row) => ({ row, kid: null as null | { last: boolean; merged: boolean; failed: boolean; closed: boolean } }));
    const rest = flattenRows(tree()).filter((e) => !(e.kid && kidsCollapsed(rowParent(e.row))) && !attentionKeys().has(rowKey(e.row))).map((e) => ({
      row: e.row,
      kid: e.kid ? { last: false, merged: e.row.lineage?.state === 'reported', failed: e.row.lineage?.outcome === 'failed', closed: e.row.lineage?.state === 'closed' } : null,
    }));
    return { entries: [...top, ...rest], split: top.length > 0 && rest.length > 0 ? top.length : 0 };
  });
  const rowParent = (kid: SessionRow): SessionRow => rows().find((r) => r.tmuxName === kid.lineage?.parent) || kid;

  // 접힌 띠 호버 카드가 칸의 열쇠(rowKey)로 세션 데이터를 찾는 함수 — 이미 들고 있는 행·호스트 값만 쓴다(요청 없음).
  // 하위 세션은 부모의 tmux 이름을 가리키는 열린 위임(진행 중·보고됨)이다. 원격 호스트를 보고 있으면 그 호스트의 응답 상태도 싣는다.
  const resolveCard = (key: string): HoverCardSource | null => {
    const all = rows();
    const row = all.find((r) => rowKey(r) === key);
    if (!row) return null;
    const kids = row.tmuxName
      ? all.filter((r) => r.lineage && r.lineage.parent === row.tmuxName && (r.lineage.state === 'running' || r.lineage.state === 'reported'))
          .sort((a, b) => (a.lineage?.createdAt || 0) - (b.lineage?.createdAt || 0))
      : [];
    const h = viewHostId !== LOCAL_HOST ? activeHost() : null;
    return {
      row, kids,
      host: viewHostId === LOCAL_HOST ? null : { label: h?.label || viewHostId, online: h ? !!h.online : true, latencyMs: h?.latencyMs ?? null, reason: h?.reason ?? null },
      shareable: viewHostId === LOCAL_HOST && canShareName(row.tmuxName),
    };
  };
  // 행 메뉴 맨 위의 세션 정보 — 접힌 띠 호버 카드와 같은 모델(RailRow.tsx MenuSummary). 셸 명령은 설명 아래 한 줄로 싣는다.
  // 메뉴를 연 순간의 행(ctxMenu의 사본)으로 만들어, 도구 이름이 바뀌어도 열린 메뉴가 깜빡이지 않는다.
  const summaryOf = (row: SessionRow) => {
    const src = resolveCard(rowKey(row));
    return buildHoverCard(row, { tool: row.tool, kids: src?.kids || [], host: src?.host ?? null, shareable: !!src?.shareable, commands: true, showId: true });
  };
  let railEl: HTMLElement | undefined;
  const totalRows = createMemo(() => lists().sessions.length);

  const activeId = createMemo(() => { sessionsVersion(); return (window as any).activeSessionId?.() ?? null; });

  // 2026-10-03(세션·뷰 규칙 "레일 클릭") — 열린 세션이면 그 뷰·칸으로 이동,
  // 열리지 않았으면 기억된 닫힌 묶음 뷰를 통째로 다시 열거나 새 단독 뷰로 연다.
  // 판정은 전부 term/session-actions.js `openSessionFromRail` 한 곳이다(모바일
  // 세션 시트·Fleet도 같은 함수). ⌘/Ctrl 클릭으로 현재 뷰를 분할하던 동작은
  // 없앴다 — 묶기는 드래그앤드롭만이다. 이동이 switchTo가 아니라
  // revealSession인 이유(짝을 밀어내지 않는다)는 2026-09-21 수정 그대로다.
  const openRow = async (_e: MouseEvent, row: SessionRow) => {
    const sid = actionSessionId(row);
    if (!sid && !row.tmuxName) return;
    await (window as any).vtOpenSessionFromRail?.({ sessionId: sid, tmuxName: row.tmuxName || null, catalogSessionId: row.catalogSessionId, runtimeId: row.runtimeId });
  };

  // ⋯ 버튼과 우클릭이 이 함수 하나를 부른다. 버튼은 좌표가 클릭 지점이라 메뉴가
  // 포인터 옆에 뜬다(우클릭과 같다).
  const contextRow = (e: MouseEvent, row: SessionRow) => {
    e.preventDefault();
    if (!row.sessionId && !row.tmuxName) return; // 웹 세션도 tmux 이름도 없으면 메뉴가 성립하지 않는다.
    // ⋯ 버튼에서 열었으면 버튼 아래에, 우클릭이면 포인터 옆에 띄운다.
    const btn = (e.target as HTMLElement | null)?.closest?.('.vt-rg-more');
    const r = btn?.getBoundingClientRect();
    setCtxMenu({ x: r ? r.left : e.clientX, y: r ? r.bottom + 2 : e.clientY, row });
  };

  // 묶음은 화면(터미널 pane)에 직접 끌어다 놓아 만든다 — 세션 행은 pane 분할 드롭존
  // (layout/dnd.js)의 드래그 소스다. mime 이름은 그 파일의 `SESSION_MIME`과 같은
  // 문자열이어야 한다(이 파일은 레이아웃 모듈을 정적 import 못 한다). 열려 있지 않은
  // 세션은 웹 세션 id가 없어 끌 수 없다.
  // 수동 정렬이면 같은 끌기로 순서도 옮긴다(ORDER_MIME) — 화면에 놓으면 분할, 같은 가지의 세션 칸에 놓으면 순서.
  const onRowDragStart = (e: DragEvent, row: SessionRow) => {
    const reorder = manual() && isTop(row) && !!orderKey(row);
    const split = row.open && !!row.sessionId;
    if (!reorder && !split) { e.preventDefault(); return; }
    if (split) e.dataTransfer?.setData('text/vt-tab-id', row.sessionId);
    if (reorder) { e.dataTransfer?.setData(ORDER_MIME, orderKey(row)); draggingKey = orderKey(row); }
    if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move';
  };

  // 세션 이름 변경, 제자리 편집(window.prompt 안 씀). 웹 세션이 있어야 한다(term/session.js의
  // renameSession). editingSessionKey는 rows 메모 앞에서 선언했다.
  const [editingSessionValue, setEditingSessionValue] = createSignal('');
  const startRenameSession = (sessionId: string, currentName: string) => {
    setEditingSessionValue(currentName);
    setEditingSessionKey(sessionId);
  };
  const commitRenameSession = async (sessionId: string) => {
    if (editingSessionKey() !== sessionId) return;
    setEditingSessionKey(null);
    const trimmed = editingSessionValue().trim();
    if (!trimmed) return;
    await (window as any).renameSession?.(sessionId, trimmed);
    // 카탈로그 제목도 같이 바꾼다 — 이름 변경은 어느 행에서든 같은 결과여야 한다.
    const row = rows().find((r) => r.sessionId === sessionId);
    const linked = row && catalogOf(row);
    if (linked && linked.title !== trimmed) {
      try { await historyApi(`/api/session-catalog/sessions/${linked.id}`, { body: { title: trimmed, revision: linked.revision } }); catalogPoll.kick(); } catch (_) { /* 웹 세션 이름은 이미 바뀌었다 */ }
    }
  };

  // 실행 중 행 ↔ 카탈로그 세션. 행 객체는 그대로 두고(폴링마다 새로 만들면 DOM이 뜯긴다) 찾아서 쓴다.
  const catalogOf = (row: SessionRow): any | undefined =>
    catalog()?.sessions.find((s) => s.ended == null && s.runtime_id && s.tmux_name === row.tmuxName && s.physical_key === row.physicalKey);
  // 실행 중 행에서 열면 tmux 이름도 넘긴다 — 작업 기록 창 왼쪽에 내부 서브에이전트, 오른쪽에 가장 최근 것을 고른다(시안 O15).
  const openRecordOf = async (session: any, tmuxName?: string | null) => {
    const { openSessionRecord } = await import('../history/session-record.js');
    openSessionRecord(session.id, () => { catalogPoll.kick(); }, { tmuxName: tmuxName || session.tmux_name || '' });
  };

  // 폭 720px 이상 + 터치일 때만 「오른쪽에 나란히/아래에 열기」가 들어간다(term/session-actions.js).
  const splitAvailable = (row: SessionRow): boolean => !!(window as any).vtTouchSplitAvailable?.(row.sessionId || null);
  // 메뉴 항목 목록은 rail-data.ts의 rowMenuItems 하나다(폰 Fleet의 롱프레스 시트도 같다).
  const ctxMenuItems = (): MenuItem[] => {
    const m = ctxMenu();
    if (!m) return [];
    const row = m.row;
    const linked = catalogOf(row);
    // D5 — 분할 화면 묶음에 든 세션은 행에 작은 표식만 두고, 묶음을 통째로 여는 길은 메뉴에 둔다(행을 눌러도
    // 닫힌 묶음은 통째로 다시 열린다 — term/session-actions.js openSessionFromRail).
    const lane = manual() ? laneOf(row) : null;
    const at = lane ? lane.findIndex((r) => orderKey(r) === orderKey(row)) : -1;
    const order: MenuItem[] = lane && at >= 0 && lane.length > 1 ? [
      ...(at > 0 ? [{ label: t('위로 이동'), icon: 'arrow-up', run: () => moveBy(row, -1) }] : []),
      ...(at < lane.length - 1 ? [{ label: t('아래로 이동'), icon: 'arrow-down', run: () => moveBy(row, 1) }] : []),
    ] : [];
    const group: MenuItem[] = row.viewLabel ? [{ label: t('묶음 전체 열기'), detail: row.viewLabel, icon: 'columns-2',
      run: () => { void openRow({} as MouseEvent, row); } },
      ...(row.viewId ? [{ label: t('묶음 이름 바꾸기'), icon: 'pencil', run: () => { void renameViewGroup(row); } }] : [])] : [];
    return [...order, ...group, ...rowMenuItems(row, { split: splitAvailable(row), share: viewHostId === LOCAL_HOST, record: !!linked }).map((it) => ({
      label: it.label, detail: it.detail, danger: it.danger, icon: ROW_MENU_ICON[it.id],
      run: () => {
        if (it.id === 'record' && linked) { void openRecordOf(linked, row.tmuxName); return; }
        // 열려 있지 않은 행은 웹 세션이 없어 제자리 편집이 안 된다 — 카탈로그 제목만 바꾼다.
        if (it.id === 'rename' && linked && !row.sessionId) { void renameCatalogSession(linked).then(() => catalogPoll.kick()); return; }
        runRowMenu(it.id, row, window, () => startRenameSession(row.sessionId, row.name));
      },
    }))];
  };

  // "⋯ 더보기" — §5가 기존 48px 아이콘 레일을 완전히 대체하기로 하면서 갈 곳을
  // 잃은 것들의 임시 정류장(§6 dock·§60 설정 화면이 생기기 전까지). 대부분은
  // getAction으로 바로 되지만, 마이크·테마는 아직 rail.js의 #vt-rail-panel
  // 플라이아웃 안에만 산다(desktop mic의 유일한 자리) — 그 DOM은 지우지 않고
  // CSS로만 숨겨 뒀으므로, 숨은 버튼을 그대로 다시 눌러 같은 경로를 그대로 쓴다.
  // C1 — 호스트 스위처.
  const openHostMenu = (e: MouseEvent) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    hostsPoll.kick(); // 열 때 한 번 더 — 목록이 15초 지나 있을 수 있다.
    setHostMenu({ x: r.left, y: r.bottom + 4 });
  };
  // 2026-09-28(사용자 요청) — 고르면 화면 **전체**가 그 맥으로 간다: 세션·탭·
  // 포트·파일·첨부·설정. 같은 주소에서 새로고침한다(core/host-route.js 머리말).
  const selectHost = (id: string) => {
    if (id === viewHostId) return;
    (window as any).vtSwitchHost?.(id);
  };
  const hostMenuItems = (): MenuItem[] =>
    buildHostMenu(hosts(), viewHostId).map((h) => ({
      label: h.label,
      detail: h.detail,
      dim: !h.online,
      checked: h.active,
      icon: h.id === LOCAL_HOST ? 'laptop' : 'server',
      run: () => selectHost(h.id),
    }));

  const toggleCollapse = () => props.onToggleCollapse();
  // 「새 세션」 — 머리 + 버튼과 바닥 버튼이 같은 액션(session.add-menu)을 부른다. 원격 맥을 보고 있으면
  // 그 맥에 만든다(모든 API가 그 맥으로 중계된다, core/host-route.js). 꺼진 맥에서만 막는다.
  const newSession = (e: MouseEvent) =>
    (props.deps.getAction('session.add-menu') as ((el?: HTMLElement, e?: MouseEvent) => void) | undefined)?.(e.currentTarget as HTMLElement, e);

  // 접힌 48px 띠의 칸(링 + 에이전트 마크). 펼친 레일은 가지 그래프(SessionNode)를 쓴다.
  const renderCompact = (row: SessionRow, kid = false) => (
    <Row
      row={row} compact kid={kid}
      active={!!row.sessionId && row.sessionId === activeId()}
      draggable={row.open && !!row.sessionId}
      onDragStart={(e) => onRowDragStart(e, row)}
      onOpen={(e) => openRow(e, row)}
      onContext={(e) => contextRow(e, row)}
    />
  );
  // 펼친 레일의 세션 칸에 넘기는 것(가지선 모양은 RepoBranch가 정한다). 같은 세션이 두 구역(개입 필요·저장소)에
  // 나오지 않으므로 편집·활성 상태는 한 칸만 따라간다.
  const nodeProps = (row: SessionRow, kids: SessionRow[] = []) => ({
    kidsCount: kids.length,
    kidsCollapsed: kidsCollapsed(row),
    onToggleKids: kids.length ? () => toggleKids(rowKey(row)) : undefined,
    progress: kids.length ? kidsProgress(kids) : null,
    groupLabel: row.viewLabel,
    // 이름 바꾸기 입력칸은 한 곳에만 — 개입 필요 구역이 보이면 그쪽 복사본이, 아니면 저장소 묶음 쪽이 받는다.
    editing: !!row.sessionId && editingSessionKey() === row.sessionId && !attentionShown(row),
    editingValue: editingSessionValue(),
    onEditInput: setEditingSessionValue,
    onEditCommit: () => commitRenameSession(row.sessionId),
    onEditCancel: () => setEditingSessionKey(null),
    draggable: (row.open && !!row.sessionId) || (manual() && isTop(row)),
    onDragStart: (e: DragEvent) => onRowDragStart(e, row),
    dropPlace: dropAt()?.key === orderKey(row) ? dropAt()!.place : null,
    onDragOver: (e: DragEvent) => onOrderDragOver(e, row),
    onDragLeave: (e: DragEvent) => { if (!(e.currentTarget as HTMLElement).contains(e.relatedTarget as Node)) setDropAt(null); },
    onDrop: (e: DragEvent) => onOrderDrop(e, row),
    onDragEnd: onOrderDragEnd,
    onOpen: (e: MouseEvent) => openRow(e, row),
    onContext: (e: MouseEvent) => contextRow(e, row),
  });
  // 개입 필요 구역의 행(저장소 묶음에 이미 있는 세션의 복사본) — 순서 끌기·드롭 표시는 저장소 쪽에서만, 이름 바꾸기 입력칸은 여기서.
  const attentionVisible = () => !collapsed() && !archiveOpen() && !prefs().attentionCollapsed && lists().attention.length > 0;
  const attentionShown = (row: SessionRow) => attentionVisible() && attentionKeys().has(rowKey(row));
  const attentionProps = (row: SessionRow) => ({
    ...nodeProps(row),
    editing: !!row.sessionId && editingSessionKey() === row.sessionId,
    draggable: false,
    dropPlace: null,
    onDragOver: () => {},
    onDragLeave: () => {},
    onDrop: () => {},
  });
  const isActiveRow = (row: SessionRow) => !!row.sessionId && row.sessionId === activeId();

  return (
    <aside id="vt-wgrail" ref={railEl} classList={{ collapsed: collapsed() }} aria-label={t('세션')}>
      {/* 접힌 48px 띠 칸의 상세 카드(body로 Portal). 이벤트는 이 aside에서 위임으로 받는다. */}
      <RailHoverCard root={() => railEl} enabled={collapsed} resolve={resolveCard} />
      {/* 머리 36: 「세션 N」(호스트가 둘 이상이면 호스트 전환) · 대화 기록 · 레일 설정 · 새 세션 · 접기.
          접힌 48px 띠는 여닫기 버튼만 둔다. */}
      <div class="vt-wgrail-head">
        <Show when={!collapsed()}>
          {/* C1 — 호스트가 로컬 하나뿐이면 칩을 아예 안 그린다. 멀티호스트를
              안 쓰는 사람에게는 "고를 게 없는 드롭다운"이 잡음일 뿐이다. */}
          <Show
            when={hosts().length > 1}
            fallback={<span class="vt-wgrail-title">{railTitle()}<span class="vt-wgrail-title-count">{totalRows()}</span></span>}
          >
            <button
              type="button"
              class="vt-host-btn vt-wgrail-host"
              classList={{ offline: activeHost() ? !activeHost()!.online : false, remote: viewHostId !== LOCAL_HOST }}
              onClick={openHostMenu}
              data-tip={activeHost()?.label || t('호스트 선택')}
              data-tip-sub={activeHost() ? hostDetail(activeHost()!) : undefined}
              data-tip-side="bottom"
            >
              <span class="vt-wgrail-host-name">{activeHost()?.label || viewHostId}</span>
              <span class="vt-wgrail-host-caret"><svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></span>
            </button>
          </Show>
        </Show>
        <div class="vt-wgrail-head-actions">
          {/* 갱신 지연 — 폴링·push 어느 쪽으로도 한동안 새 값을 못 받았을 때만. */}
          <Show when={!collapsed() && stale()}>
            <span class="vt-stale-mark" role="status" title={t('서버에서 새 값을 한동안 받지 못했습니다. 보이는 값은 마지막으로 받은 것입니다.')}>{t('갱신 지연')}</span>
          </Show>
          <Show when={!collapsed()}>
            <button type="button" class="vt-icon-btn sm" aria-label={t('대화 기록')} data-tip={t('대화 기록')} data-tip-sub={t('보관된 대화 검색 · 복구')}
              data-tip-side="bottom"
              onClick={() => { void import('../history/panel.js').then(m => m.openHistory()); }} innerHTML={shellIcon('history', 16, 2)} />
            {/* 레일 설정 — 개입 필요 표시, 만든 곳별 표시, 저장소 표시. 머리 줄은 구역 유무와 무관하게 항상 있어 설정에 늘 닿는다. */}
            <button
              type="button"
              class="vt-icon-btn sm vt-wgrail-settings"
              aria-label={t('세션 목록 설정')}
              data-tip={t('세션 목록 설정')}
              data-tip-sub={hiddenCount() ? t('저장소 {n}개 숨김', { n: hiddenCount() }) : t('구역 · 종료 세션 · 저장소')}
              data-tip-side="bottom"
              onClick={() => setRepoSheet(true)}
              innerHTML={icon('sliders-horizontal', 16, 2)}
            />
            <button
              type="button"
              class="vt-icon-btn sm vt-wgrail-head-new"
              aria-label={t('새 세션')}
              data-tip={t('새 세션')}
              data-tip-sub={viewHostOffline() ? t('호스트에 연결할 수 없습니다') : undefined}
              data-tip-side="bottom"
              disabled={viewHostOffline()}
              onClick={(e) => newSession(e)}
              innerHTML={icon('plus', 16, 2)}
            />
          </Show>
          {/* chevron 하나를 CSS로 돌린다(펼침 = ‹, 접힘 = ›). */}
          <button
            type="button"
            class="vt-icon-btn sm vt-wgrail-collapse"
            classList={{ collapsed: collapsed() }}
            onClick={toggleCollapse}
            aria-label={collapsed() ? t('펼치기') : t('접기')}
            data-tip={collapsed() ? t('세션 목록 펼치기') : t('세션 목록 접기')}
            data-tip-side="bottom"
            innerHTML={icon('chevron-down', 16, 2)}
          />
        </div>
      </div>
      <div class="vt-wgrail-body">
        <Show when={rows().length === 0 && !catalog()?.sessions.length && !collapsed() && !viewHostOffline()}>
          <div class="vt-wgrail-empty">
            {t('아직 세션이 없습니다.')}
            <button
              type="button"
              class="vt-btn sm vt-wgrail-empty-new"
              onClick={(e) => (props.deps.getAction('session.add-menu') as ((el?: HTMLElement, e?: MouseEvent) => void) | undefined)?.(e.currentTarget, e)}
            >+ {t('새 세션')}</button>
          </div>
        </Show>
        {/* 전환해 둔 맥이 꺼져 있으면 "빈 목록"과 "연결 안 됨"을 구분해서 보여준다. */}
        <Show when={viewHostOffline() && !collapsed()}>
          <div class="vt-wgrail-empty">{hostDetail(activeHost()!)}</div>
        </Show>
        <Show when={!viewHostOffline()}>
          {/* 접힌 레일(48px)은 구역 머리글이 없어 한 목록이다 — 개입 필요가 위, 나머지가 아래,
              펼친 가지 그래프와 같은 순서(repo-tree.ts flattenRows)이고 각 세션은 한 번만 나온다. */}
          <Show when={collapsed()}>
            <For each={compact().entries}>
              {(entry, i) => (
                <>
                  <Show when={compact().split > 0 && i() === compact().split}>
                    <div class="vt-wgrail-group-sep" role="separator" />
                  </Show>
                  <Show when={entry.kid} fallback={renderCompact(entry.row)}>
                    {/* 하위 세션: 부모 바로 아래 축소한 칸 + 왼쪽 가지선(펼침 가지 그래프의 위임 하위 칸과 같은 last·merged·failed). */}
                    <div class="vt-wgrail-kidcell" classList={{ last: entry.kid!.last, merged: entry.kid!.merged, failed: entry.kid!.failed, closed: entry.kid!.closed }}>
                      {renderCompact(entry.row, true)}
                    </div>
                  </Show>
                </>
              )}
            </For>
          </Show>
          {/* 개입 필요 — waiting 세션만. 접을 수 있고(제목 줄 전체가 토글), 레일 설정에서 끈다. */}
          <Show when={!collapsed() && !archiveOpen() && lists().attention.length > 0}>
            <div class="vt-wgrail-group-head is-wait">
              <button
                type="button"
                class="vt-wgrail-group-toggle"
                classList={{ collapsed: prefs().attentionCollapsed }}
                aria-expanded={!prefs().attentionCollapsed}
                onClick={toggleAttentionCollapsed}
              >
                <span class="vt-wgrail-group-caret" innerHTML={icon('chevron-down', 12, 2)} />
                <span class="vt-wgrail-group-label">{t('개입 필요')}</span>
                <span class="vt-wgrail-group-count">{lists().attention.length}</span>
              </button>
              {/* 눈 = 이 구역 숨기기(레일 설정의 「개입 필요」 끄기와 같은 값). waiting 행은 「실행 중」으로 내려간다. */}
              <button
                type="button"
                class="vt-icon-btn sm vt-wgrail-group-act"
                aria-label={t('이 구역 숨기기')}
                data-tip={t('이 구역 숨기기')}
                data-tip-sub={t('세션 목록 설정에서 다시 켭니다')}
                data-tip-side="bottom"
                onClick={hideAttention}
                innerHTML={shellIcon('eye', 14, 2)}
              />
            </div>
            <Show when={!prefs().attentionCollapsed || collapsed()}>
              <div class="vt-rg-flat">
                <For each={lists().attention}>{(row) => (
                  <SessionNode row={row} active={isActiveRow(row)} geometry={{ lane: 1, lines: '' }} {...attentionProps(row)} />
                )}</For>
              </div>
            </Show>
          </Show>
          {/* 보관함 — 탭이 아니라 같은 자리의 목록 전환이다. 위의 「최근 종료」 아래 한 줄이 여기로 온다. */}
          <Show when={!collapsed() && archiveOpen()}>
            <ArchiveView remote={viewHostId !== LOCAL_HOST} onBack={() => { setArchiveOpen(false); catalogPoll.kick(); }}
              onChanged={() => { catalogPoll.kick(); }} />
          </Show>
          {/* 저장소 가지 그래프 — 저장소 → (메인 · 워크트리 가지) → 세션 → 위임 하위, 맨 아래 「종료 N」. */}
          <Show when={!collapsed() && !archiveOpen()}>
            {/* 저장소는 열쇠(문자열)로 돈다 — 폴링마다 묶음 객체가 새로 와도 칸 DOM(펼친 종료 칸·열린 메뉴·포커스)이 남는다. */}
            <For each={tree().map((g) => g.key)}>{(key) => (
              <Show when={tree().find((g) => g.key === key)}>
                {(group) => (
                  <RepoBranch
                    group={group()}
                    collapsed={repoCollapsed(group())}
                    onToggle={() => toggleView('repo:' + repoKey(group()))}
                    isActive={isActiveRow}
                    nodeProps={nodeProps}
                    kidsCollapsed={kidsCollapsed}
                    afterNode={(row) => <NativeChildren row={row} />}
                    hasAfter={hasNativeChildren}
                    mark={markOf(prefs().marks, group().key)}
                    onMarkMenu={viewHostOffline() || !group().repository ? undefined : (e) => {
                      const head = (e.currentTarget as HTMLElement | null)?.getBoundingClientRect();
                      setMarkMenu({ x: head ? head.left + 8 : e.clientX, y: head ? head.bottom + 2 : e.clientY, id: group().key, name: group().name });
                    }}
                    onNew={viewHostOffline() ? undefined : (root) => {
                      (props.deps.getAction('session.create-in') as ((cwd: string) => void) | undefined)?.(root);
                    }}
                    hasEnded={viewHostId === LOCAL_HOST && group().endedCount > 0}
                    ended={() => <ProjectEnded projectId={group().key} count={group().endedCount} latest={group().lastActivity} cleanupDays={Number(catalog()?.ended_cleanup_days) || 7}
                      open={endedOpen(group())} onToggle={() => toggleView('ended:' + repoKey(group()))} />}
                  />
                )}
              </Show>
            )}</For>
          </Show>
          {/* 보관함 한 줄. 카탈로그가 없는 옛 호스트는 위의 실행 중 목록만 남는다. */}
          <Show when={!collapsed() && !archiveOpen() && catalog()}>
            <ArchiveEntry count={archivedCount()} onOpen={() => setArchiveOpen(true)} />
          </Show>
          <Show when={rows().length > lists().sessions.length && !collapsed()}>
            <div class="vt-wgrail-note">{t('세션 목록 설정에서 {n}개를 숨겼습니다.', { n: rows().length - lists().sessions.length })}</div>
          </Show>
        </Show>
        {/* §1 — 목록이 200개 상한에서 잘렸다. 여기 한 줄이 없으면 "몇 개가
            빠졌다"가 이번에 고친 깊이 버그와 똑같은 증상으로 보인다. */}
        <Show when={truncated() && !collapsed()}>
          <div class="vt-wgrail-note">{t('저장소가 200개를 넘어 일부만 표시합니다.')}</div>
        </Show>
      </div>
      {/* 2026-09-18(2차) — 설정 ⚙과 마이크는 여기 살다가 사용자 요청으로 반대편
          dock(Dock.tsx의 .vt-dock-tabs 아래)으로 옮겼다. 이 레일의 발자국을
          "+ 새 세션" 하나로 줄인다.
          ADR-29 C — 이 버튼의 동작이 "워크트리 만들기"에서 "새 세션"으로
          바뀌었다: 행이 다시 세션인데(B) 발자국은 여전히 워크트리를 만들고
          있으면 어긋난다. 워크트리 만들기는 저장소 시트(⚙, RepoVisibility.tsx)
          안으로 옮겨서, 어느 저장소에 만들지 먼저 고르게 한다 — 여기서는
          더 이상 "기본 저장소"를 추측하지 않는다. */}
      <div class="vt-wgrail-footer">
        {/* 2026-09-18 후속(사용자 요청) — "새 세션" 진입점을 상단 탭 바의
            #add-btn에서 이 버튼 하나로 합쳤다(#add-btn은 index.html에서
            지웠다). session.add-menu는 원격을 보고 있을 때 누르면 "맥에"
            세션이 생겨 화면과 결과가 어긋나므로 워크트리 만들기와 같은
            이유로 막는다. */}
        {/* 2026-09-28 — 다른 맥으로 전환해 있으면 이 버튼도 그 맥에 만든다(모든 API가
            그 맥으로 중계된다, core/host-route.js). 꺼진 맥에서만 막는다. */}
        <button
          type="button"
          class="vt-wgrail-new"
          disabled={viewHostOffline()}
          aria-label={t('새 세션')}
          data-tip={collapsed() ? t('새 세션') : undefined}
          data-tip-sub={viewHostOffline() ? t('호스트에 연결할 수 없습니다') : undefined}
          data-tip-side="right"
          onClick={(e) => newSession(e)}
        >
          <span class="vt-wgrail-new-mark" innerHTML={icon('plus', collapsed() ? 16 : 14, 2)} />
          <Show when={!collapsed()}><span class="vt-wgrail-new-label">{t('새 세션')}</span></Show>
        </button>
      </div>
      {/* 2026-09-21 — RepoVisibility와 같은 이유로 Portal로 body에 붙인다.
          `.vt-sidepanel`이 z-index:70짜리 쌓임 맥락을 만들어서, `.vt-menu`의
          z-index:520이 레일 밖의 더 높은 오버레이(예: 온보딩 z:500 이상의
          다른 화면)에 가려질 수 있었다 — 지금까지는 우연히 충돌 경로가 없어
          증상이 안 드러났을 뿐이다. x/y는 이미 뷰포트 좌표(클릭 좌표 또는
          버튼 bounding rect)라 Portal로 옮겨도 그대로 맞는다. */}
      <Show when={ctxMenu()}>
        {(m) => (
          <Portal>
            <Menu x={m().x} y={m().y} onClose={() => setCtxMenu(null)} items={ctxMenuItems()} summary={summaryOf(m().row)} />
          </Portal>
        )}
      </Show>
      <Show when={hostMenu()}>
        {(m) => (
          <Portal>
            <Menu x={m().x} y={m().y} onClose={() => setHostMenu(null)} items={hostMenuItems()} />
          </Portal>
        )}
      </Show>
      <Show when={markMenu()}>
        {(m) => (
          <Portal>
            <RepoMarkPicker x={m().x} y={m().y} name={m().name} mark={markOf(prefs().marks, m().id)}
              onChange={(mark) => setRepoMark(m().id, mark)} onClose={() => setMarkMenu(null)} />
          </Portal>
        )}
      </Show>
      {/* 2026-09-20 — **Portal로 body에 붙인다.** 이 시트는 레일 JSX 안에
          있었는데, `.vt-sidepanel`이 `position:fixed; z-index:70`이라 **쌓임
          맥락**을 만든다. 그 안에서는 시트 백드롭의 `z-index:600`이 레일 밖으로
          나가지 못해, 루트 맥락에 있는 `.vt-onboarding`(z:500)이 시트를 통째로
          덮었다 — 세션이 0개일 때(부팅 직후·마지막 탭을 닫은 직후) 시트가 화면에
          보이기는 하는데 클릭이 온보딩으로 가버린다. 실브라우저로 확인한 모습:
          시트 카드 중앙의 최상위 요소가 `DIV#onboarding.vt-onboarding`이었다.
          z-index 숫자를 올려도 소용없다 — 맥락 안의 값이라 바깥과 비교되지
          않는다. 맥락 밖으로 꺼내는 것이 유일한 해법이다. */}
      <Show when={repoSheet()}>
        <Portal>
          <RepoVisibility
            deps={props.deps}
            title={t('세션 목록 설정')}
            tabs={[
              { id: 'view', label: t('보기'), render: () => <RailViewSettings /> },
              // 정리(자동 보관 등)는 이 맥 서버의 값이다 — 다른 맥을 보고 있으면 숨긴다(그 맥의 값이 아니다).
              ...(viewHostId === LOCAL_HOST ? [{ id: 'cleanup', label: t('정리'), render: () => <RailCleanupSettings /> }] : []),
            ]}
            initialTab="view"
            projects={viewHostId === LOCAL_HOST}
            onClose={() => setRepoSheet(false)}
            onChanged={() => { reposPoll.kick(); catalogPoll.kick(); }}
          />
        </Portal>
      </Show>
    </aside>
  );
}
