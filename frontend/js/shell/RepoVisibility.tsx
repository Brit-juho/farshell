import { pushScope } from '../core/keyboard-scopes.js';
// 98-rail-repos-2.1.6.md §3 → ADR-29 C — 「저장소 표시」였던 시트가 **저장소→
// 워크트리→세션** 3단 관리 시트로 넓어졌다. ADR-29 B가 레일 행을 세션으로
// 되돌리면서 레일에서 워크트리 만들기·삭제·열기가 설 자리를 잃었다 — 그 셋을
// 여기로 옮긴다. 표시(숨김) 토글은 그대로 이 시트의 몫이다.
//
// 왜 필요한가(§3 원문): `~/powerlevel10k`(zsh 테마)나 `_tp-qa2-*`(QA 임시
// 워크트리)는 탐색에 걸리지만 프로젝트가 아니다. 지금까지는 `VT_BROWSE_ROOTS`로
// **경계를 통째로 좁히는 것** 말고 손쓸 방법이 없었는데, 그러면 진짜 프로젝트
// 까지 같이 사라진다(실제로 그 맞바꿈이 §1 버그의 원인이었다).
//
// 숨김은 **서버에 저장한다**(`~/.vt/repos.json`, 2.1 D1부터). 그룹 접힘(§2,
// device 스코프)과 반대 판단이다 — 접힘은 화면 상태고, "이게 내 프로젝트인가"는
// 사람의 판단이라 폰에서 숨긴 것이 맥에서도 숨겨져야 한다. 반대로 저장소
// 펼침/접힘(어느 저장소의 워크트리 목록을 보고 있는가)은 이 시트를 열 때마다
// 다시 판단해도 되는 화면 상태라 device·서버 어느 쪽에도 저장하지 않는다.
//
// ⚠ Rail.tsx 안에서만 마운트되는 자식이라 window 브리지 제약(Rail.tsx 상단
// 주석)은 없다 — Rail이 이미 가진 deps(vtFetch)를 그대로 받고, 세션 열기/깨우기
// 는 Rail.tsx의 openRow와 같은 방식으로 window 브리지(attachTmux/switchTo/
// allSessions)를 직접 부른다.
import { createSignal, onCleanup, onMount, For, Show, type JSX } from 'solid-js';

import { openWorktree, deleteWorktreeRow, type RailDeps } from './rail-fetch.js';
import { WorktreeDialog } from './WorktreeDialog.js';
import { t } from '../core/i18n.js';
import { historyApi } from '../history/api.js';
import { confirmDialog } from '../core/dialog-lazy.js';
import { Portal } from 'solid-js/web';
import { createRailPrefs } from './rail-prefs.js';
import { RepoMarkPicker } from './RepoMarkPicker.js';
import { MARKS_KEY, encodeRepoMarks, markIconHtml, markOf, markStyle, withMark, type RepoMark } from './repo-marks.js';

export interface RepoVisibilityDeps extends RailDeps {}

interface WorktreeItem {
  id: string;
  repo: string;
  repoName: string;
  branch: string;
  isMain: boolean;
  /** FarShell이 만든 워크트리(서버 판정). 없으면(옛 서버) 만든 것으로 본다. */
  owned?: boolean;
  path: string;
  sessions: string[];
}

interface RepoGroup {
  id: string;
  host: string;
  path: string;
  name: string;
  hidden: boolean;
  worktrees: WorktreeItem[];
  /** 폴더가 지워졌는데 git 등록만 남은 워크트리 수(`git worktree prune` 대상). */
  prunable?: number;
  /** 저장소 2차 — 목록의 저장소(CLI를 켠 곳)면 그 id. 숨김·제거를 이 id로 한다. */
  projectId?: string;
  kind?: string;
}

interface Props {
  deps: RepoVisibilityDeps;
  /** 시트 제목. 기본은 「저장소 관리」 — 레일은 「레일 설정」으로 쓴다. */
  title?: string;
  /** 저장소 탭 말고 더 둘 탭(레일 설정의 「보기」·「정리」). 있으면 머리 아래에 탭 줄이 생기고, 저장소 탭이 맨 앞이다. */
  tabs?: { id: string; label: string; render: () => JSX.Element }[];
  /** 처음 열 탭(기본 「저장소」). */
  initialTab?: string;
  onClose: () => void;
  /** 숨김·워크트리 구성이 바뀌면 레일을 다시 불러오라는 신호. */
  onChanged: () => void;
  /** 저장소 2차: 이 맥을 보고 있으면 「CLI를 켠 저장소」 목록(보이기·제거). 다른 맥이면 그 맥의 폴더 스캔 목록(예전 방식) —
   * 저장소 목록 API는 중계되지 않는다. */
  projects?: boolean;
}

/** 홈 밑이면 `~/…`로 줄인다. 목록의 관심사는 "어디 있는 것인가"이지 절대경로가
 * 아니고, 440px 시트에서 `/Users/<name>/`은 매 행에서 같은 폭을 낭비한다. */
function shortenPath(path: string, roots: string[]): string {
  for (const root of roots) {
    if (root && path.startsWith(root + '/')) {
      const rest = path.slice(root.length + 1);
      const cut = rest.lastIndexOf('/');
      return cut > 0 ? rest.slice(0, cut) : '~';
    }
  }
  const cut = path.lastIndexOf('/');
  return cut > 0 ? path.slice(0, cut) : path;
}

export function RepoVisibility(props: Props) {
  const [tab, setTab] = createSignal(props.initialTab || 'repos');
  const tabList = () => [{ id: 'repos', label: t('저장소') }, ...(props.tabs || [])];
  const [groups, setGroups] = createSignal<RepoGroup[]>([]);
  const [roots, setRoots] = createSignal<string[]>([]);
  const [loading, setLoading] = createSignal(true);
  const [errorMsg, setErrorMsg] = createSignal<string | null>(null);
  // 서버 왕복 중인 대상. 연타로 같은 행을 두 번 보내면 마지막 응답이 이기는
  // 경합이 생긴다 — 그 행만 잠근다(시트 전체를 잠그면 목록 전체가 굳는다).
  // 저장소 숨김은 path로, 워크트리 조작은 id로 키를 잡는다(서로 다른 API).
  const [busyRepo, setBusyRepo] = createSignal<Record<string, boolean>>({});
  const [busyWt, setBusyWt] = createSignal<Record<string, boolean>>({});
  // "+ 워크트리" — 이 값이 있으면 WorktreeDialog가 그 저장소를 기본값으로
  // 띄운다. Rail.tsx가 예전에 하던 "기본 저장소 추측"을 여기서는 안 한다 —
  // 사용자가 이미 어느 저장소 카드에서 눌렀는지로 정해진다.
  // 외부 워크트리(FarShell 밖에서 만든 것)를 펼친 저장소(path). 기본은 접힘 — 저장소 목록이 워크트리로 넘치지 않게.
  const [openExternal, setOpenExternal] = createSignal<Record<string, boolean>>({});
  const [wtDialogRepo, setWtDialogRepo] = createSignal<{ path: string } | null>(null);
  // 저장소 표식(레일·폰 머리 아이콘) — 그 맥의 전역 설정(repo-marks.ts). 목록의 저장소(projectId)만 고를 수 있다.
  const { prefs, set: setPref } = createRailPrefs();
  const [markMenu, setMarkMenu] = createSignal<{ x: number; y: number; id: string; name: string } | null>(null);
  const setRepoMark = (id: string, mark: Partial<RepoMark> | null) => setPref(MARKS_KEY, encodeRepoMarks(withMark(prefs().marks, id, mark)));

  const load = async () => {
    try {
      // 설정 화면이므로 **숨긴 것까지** 받는다 — 되돌릴 수 없으면 숨김은
      // 일방통행이 된다(§3 수용 기준).
      const data = (await props.deps.vtFetch('/api/repos?include_hidden=1')) as
        { repos?: RepoGroup[]; roots?: string[] } | null;
      setRoots(data?.roots || []);
      if (props.projects) {
        // 저장소 = CLI를 켠 곳. git 저장소는 폴더 스캔 결과에서 워크트리를 붙인다(만들기·지우기·워크트리에서 새 세션은 그대로).
        const list = await historyApi('/api/session-catalog/projects?include_hidden=true');
        const scanned = new Map((data?.repos || []).map((r) => [r.path, r]));
        setGroups((list?.projects || []).map((p: any): RepoGroup => {
          const repo = scanned.get(p.path);
          return {
            id: p.id, projectId: p.id, kind: p.kind, host: 'local', path: p.path, name: p.name, hidden: Number(p.hidden) !== 0,
            prunable: repo?.prunable || 0,
            worktrees: repo?.worktrees?.length ? repo.worktrees
              : [{ id: '', repo: p.path, repoName: p.name, branch: p.branch || '', isMain: true, path: p.path, sessions: [] }],
          };
        }).sort((a: RepoGroup, b: RepoGroup) => a.name.localeCompare(b.name)));
        return;
      }
      const repos = [...(data?.repos || [])].sort((a, b) => a.name.localeCompare(b.name));
      setGroups(repos);
    } catch (e: any) {
      setErrorMsg(e?.data?.error || e?.message || t('저장소 목록을 불러오지 못했습니다'));
    } finally {
      setLoading(false);
    }
  };

  onMount(load);

  const toggleHidden = async (group: RepoGroup) => {
    const nextHidden = !group.hidden;
    setBusyRepo((b) => ({ ...b, [group.path]: true }));
    // 낙관적 갱신 — 토글은 되돌리기 쉬운 조작이라 왕복을 기다리면 손맛만 죽는다.
    // 실패하면 아래에서 되돌리고 이유를 적는다.
    setGroups((list) => list.map((x) => (x.path === group.path ? { ...x, hidden: nextHidden } : x)));
    try {
      if (group.projectId) {
        await historyApi(`/api/session-catalog/projects/${encodeURIComponent(group.projectId)}`, { body: { hidden: nextHidden } });
      } else {
        await props.deps.vtFetch('/api/worktrees/hidden', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: group.path, hidden: nextHidden }),
        });
      }
      setErrorMsg(null);
      props.onChanged();
    } catch (e: any) {
      setGroups((list) => list.map((x) => (x.path === group.path ? { ...x, hidden: !nextHidden } : x)));
      setErrorMsg(e?.data?.reason || e?.data?.error || e?.message || t('저장에 실패했습니다'));
    } finally {
      setBusyRepo((b) => { const n = { ...b }; delete n[group.path]; return n; });
    }
  };

  // 세션 하나를 연다/깨운다 — Rail.tsx의 openRow와 같은 두 갈래(웹 세션이
  // 이미 있으면 전환, 없으면 attach). 여기서는 항상 클릭 = 열기이므로 행
  // 자체가 그룹/수면 개념을 가질 필요가 없다(이 시트의 일은 탐색이 아니라
  // 관리 — 주 탐색은 레일이 한다).
  // 2026-09-18 후속(그룹 재정의) — 이미 웹 세션이 있으면(깨어있으면) 그
  // 세션이 지금 떠 있는 화면(탭)부터 연다(Rail.tsx의 openRow와 같은
  // 이유). 옛 groupId 인자(저장소 sha1을 탭 정체성으로 억지로 썼다)는
  // 없앴다 — 그룹은 이제 화면(pane 트리)에서 도출되지 탭에 붙는 태그가
  // 아니다.
  const openSession = async (tmuxName: string, worktreeId: string) => {
    const w = window as any;
    const all = w.allSessions ? w.allSessions() : {};
    let sid: string | null = null;
    for (const [id, s] of Object.entries<any>(all)) {
      const tn = s.tmuxName || s.tmux_name;
      if (tn === tmuxName) { sid = id; break; }
    }
    // 레일 클릭과 같은 한 곳(term/session-actions.js openSessionFromRail) — 열린 세션이면 그 칸으로, 닫힌 묶음의
    // 일원이면 묶음을 통째로, 아니면 새 뷰로. 예전에는 여기만 revealSession/attachTmux를 따로 불러 묶음을 무시했다.
    if (w.vtOpenSessionFromRail) await w.vtOpenSessionFromRail({ sessionId: sid, tmuxName });
    else if (sid) w.revealSession?.(sid);
    else await w.attachTmux?.(tmuxName);
    props.onClose();
  };

  // 저장소 2차 — 목록에서 제거. 대화 기록은 지우지 않는다(보관함·대화 보관함). 그 자리에서 CLI를 다시 켜면 되살아난다.
  const removeProject = async (group: RepoGroup) => {
    if (!group.projectId) return;
    if (!await confirmDialog(t('「{name}」을 세션 목록에서 제거합니다. 대화 기록은 지우지 않고, 이 폴더에서 CLI를 다시 켜면 다시 나타납니다.', { name: group.name }),
      { title: t('저장소 제거'), okLabel: t('제거') })) return;
    setBusyRepo((b) => ({ ...b, [group.path]: true }));
    try {
      await historyApi(`/api/session-catalog/projects/${encodeURIComponent(group.projectId)}`, { body: { removed: true } });
      setErrorMsg(null);
      await load();
      props.onChanged();
    } catch (e: any) {
      setErrorMsg(e?.message || t('저장에 실패했습니다'));
    } finally {
      setBusyRepo((b) => { const n = { ...b }; delete n[group.path]; return n; });
    }
  };

  const newSessionIn = async (wt: WorktreeItem) => {
    if (!wt.id) {
      // 폴더 저장소(git 아님)·스캔에 없는 저장소 — 그 폴더에서 새 tmux 세션(저장소 머리 「+」와 같은 동작).
      (props.deps.getAction('session.create-in') as ((cwd: string) => void) | undefined)?.(wt.path);
      props.onClose();
      return;
    }
    setBusyWt((b) => ({ ...b, [wt.id]: true }));
    try {
      const tmuxName = await openWorktree(props.deps, wt.id);
      if (!tmuxName) { setErrorMsg(t('세션을 여는 데 실패했습니다')); return; }
      setErrorMsg(null);
      // 방금 만든 세션이라 아직 화면(탭)이 없다 — 지금 활성 탭에 그냥
      // 얹힌다(switchTo/attachTmux의 기본 동작, Rail.tsx의 열려 있지 않은 세션
      // 깨우기와 같다).
      await (window as any).attachTmux?.(tmuxName);
      props.onChanged();
      props.onClose();
    } finally {
      setBusyWt((b) => { const n = { ...b }; delete n[wt.id]; return n; });
    }
  };

  const removeWorktree = async (wt: WorktreeItem) => {
    setBusyWt((b) => ({ ...b, [wt.id]: true }));
    try {
      const label = wt.isMain ? wt.repoName : `${wt.repoName}/${wt.branch}`;
      const result = await deleteWorktreeRow(props.deps, wt.id, label, wt.sessions.length > 0);
      if (result.error) { setErrorMsg(t('워크트리 삭제 실패: {error}', { error: result.error })); return; }
      if (result.ok) { setErrorMsg(null); await load(); props.onChanged(); }
    } finally {
      setBusyWt((b) => { const n = { ...b }; delete n[wt.id]; return n; });
    }
  };

  // 폴더가 지워진 워크트리의 git 등록 정리(`git worktree prune`). 폴더가 남은 워크트리는 git이 건드리지 않는다.
  const pruneRepo = async (group: RepoGroup) => {
    setBusyRepo((b) => ({ ...b, [group.path]: true }));
    try {
      await props.deps.vtFetch('/api/worktrees/prune', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ repo: group.path }),
      });
      setErrorMsg(null);
      await load();
      props.onChanged();
    } catch (e: any) {
      setErrorMsg(e?.data?.error || e?.message || t('정리에 실패했습니다'));
    } finally {
      setBusyRepo((b) => { const n = { ...b }; delete n[group.path]; return n; });
    }
  };

  const onWorktreeCreated = async (result: any) => {
    setWtDialogRepo(null);
    const tmuxName = result?.opened?.tmux_session || null;
    setErrorMsg(null);
    await load();
    props.onChanged();
    if (tmuxName) {
      // 방금 만든 세션 — 아직 화면(탭)이 없으므로 지금 활성 탭에 그냥
      // 얹힌다(newSessionIn과 같은 이유, 2026-09-18 후속).
      await (window as any).attachTmux?.(tmuxName);
      props.onClose();
    }
  };

  const onDocKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !wtDialogRepo()) props.onClose(); };
  let scopeElement!: HTMLDivElement;
  const disposeKeys = pushScope({ element: () => scopeElement, id: 'RepoVisibility', modal: true, onKey: (e: KeyboardEvent) => {
    if (e.key === 'Escape') { onDocKey(e); return true; }
  } });
  onCleanup(disposeKeys);

  const onBackdropClick = (e: MouseEvent) => { if (e.target === e.currentTarget) props.onClose(); };

  return (
    <>
      <div ref={scopeElement} class="vt-viewer-backdrop vt-wtd-backdrop" onClick={onBackdropClick}>
        <div class="vt-viewer-card vt-wtd-card vt-repovis-card" role="dialog" aria-modal="true" aria-label={props.title || t('저장소 관리')}>
          <div class="vt-wtd-head">
            <span class="vt-wtd-title">{props.title || t('저장소 관리')}</span>
            <button type="button" class="vt-btn sm quiet vt-wtd-x" onClick={props.onClose} aria-label={t('닫기')}>×</button>
          </div>
          <Show when={(props.tabs || []).length > 0}>
            <div class="vt-repovis-tabs" role="tablist" aria-label={props.title || t('저장소 관리')}>
              <For each={tabList()}>{(x) => (
                <button type="button" role="tab" class="vt-segment vt-repovis-tab" id={`vt-repovis-tab-${x.id}`} aria-selected={tab() === x.id}
                  aria-controls="vt-repovis-panel" onClick={() => setTab(x.id)}>{x.label}</button>
              )}</For>
            </div>
          </Show>
          <Show when={tab() !== 'repos'}>
            <div class="vt-wtd-body vt-repovis-body" role="tabpanel" id="vt-repovis-panel" aria-labelledby={`vt-repovis-tab-${tab()}`}>
              {(props.tabs || []).find((x) => x.id === tab())?.render()}
            </div>
          </Show>
          <Show when={tab() === 'repos'}>
          <div class="vt-wtd-body vt-repovis-body" role={(props.tabs || []).length ? 'tabpanel' : undefined} id="vt-repovis-panel"
            aria-labelledby={(props.tabs || []).length ? 'vt-repovis-tab-repos' : undefined}>
            <Show when={loading()}><div class="vt-repovis-empty">{t('불러오는 중…')}</div></Show>
            <Show when={!loading() && groups().length === 0}>
              <div class="vt-repovis-empty">{props.projects
                ? t('CLI를 켠 저장소가 아직 없습니다. 폴더에서 Claude Code나 Codex를 켜면 여기에 생깁니다.')
                : t('탐색 경계 안에 git 저장소가 없습니다.')}</div>
            </Show>
            {/* ⚠ 숨김 표시 클래스를 `hidden`으로 두면 안 된다. 사용자 브라우저에서
                그 행이 통째로 사라지는 것을 실제로 봤다 — 확장 프로그램이 주입한
                사용자 스타일시트(`document.styleSheets`에 안 잡힌다)에
                `.hidden { display:none }`이 있었다. 숨긴 저장소를 **되돌릴 수 있는
                것**이 이 화면의 존재 이유라, 흔한 유틸리티 이름을 피해 `off`를 쓴다.
                2026-09-18 후속 — 저장소를 접었다 펴는 계층을 없앴다: 실제로
                다른 건 숨기기(저장소 단위)와 "+ 워크트리" 진입점뿐이었고,
                대부분 저장소는 워크트리가 본체 하나뿐이라 그 계층이 거의
                항상 워크트리 목록과 같았다. 이제 워크트리가 곧 카드이고,
                본체 카드가 저장소 표시 체크박스를 겸한다. */}
            {/* 워크트리는 저장소의 하위 개념이다 — 저장소마다 카드 하나, 그 안에 워크트리를 한 줄씩. FarShell이 만든 워크트리와
                세션이 열린 워크트리만 기본으로 보이고, 밖에서 만든 워크트리는 「외부 워크트리 N개」로 접어 둔다. */}
            <div class="vt-repovis-list">
              <For each={groups()}>
                {(group) => {
                  const main = () => group.worktrees.find((w) => w.isMain) || group.worktrees[0];
                  const linked = () => group.worktrees.filter((w) => !w.isMain);
                  const shown = () => linked().filter((w) => w.owned !== false || w.sessions.length > 0);
                  const external = () => linked().filter((w) => w.owned === false && w.sessions.length === 0);
                  const sessionChips = (wt: WorktreeItem) => (
                    <Show when={wt.sessions.length > 0}>
                      <span class="vt-repovis-sessions">
                        <For each={wt.sessions}>
                          {(name) => (
                            <button type="button" class="vt-repovis-session" onClick={() => openSession(name, wt.id)}>{name}</button>
                          )}
                        </For>
                      </span>
                    </Show>
                  );
                  const wtRow = (wt: WorktreeItem) => (
                    <div class="vt-repovis-wtrow">
                      <span class="vt-repovis-wt-branch" data-tip={wt.path}>{wt.branch || t('(분리된 HEAD)')}</span>
                      {sessionChips(wt)}
                      <span class="vt-repovis-wtrow-actions">
                        <button type="button" class="vt-btn sm quiet" disabled={!!busyWt()[wt.id]} onClick={() => newSessionIn(wt)}>+ {t('새 세션')}</button>
                        <button type="button" class="vt-btn sm quiet danger" disabled={!!busyWt()[wt.id]} onClick={() => removeWorktree(wt)}>{t('삭제')}</button>
                      </span>
                    </div>
                  );
                  return (
                    <div class="vt-repovis-wt" classList={{ off: !!group.hidden }}>
                      <div class="vt-repovis-wt-head">
                        <input
                          type="checkbox"
                          checked={!group.hidden}
                          disabled={!!busyRepo()[group.path]}
                          aria-label={t('{name} 표시', { name: group.name })}
                          onChange={() => toggleHidden(group)}
                        />
                        <Show when={group.projectId}>
                          <button type="button" class="vt-icon-btn sm vt-repovis-mark"
                            style={markStyle(markOf(prefs().marks, group.projectId))}
                            aria-label={t('{name} 표식 바꾸기', { name: group.name })} data-tip={t('{name} 표식 바꾸기', { name: group.name })}
                            onClick={(e) => {
                              const r = e.currentTarget.getBoundingClientRect();
                              setMarkMenu({ x: r.left, y: r.bottom + 2, id: group.projectId!, name: group.name });
                            }}
                            innerHTML={markIconHtml(markOf(prefs().marks, group.projectId)?.icon || 'folder', 14, 2)} />
                        </Show>
                        <span class="vt-repovis-wt-branch">{group.name}</span>
                        <span class="vt-repovis-path" data-tip={group.path}>{shortenPath(group.path, roots())}</span>
                        <button type="button" class="vt-btn sm quiet" disabled={!!busyWt()[main().id]} onClick={() => newSessionIn(main())}>+ {t('새 세션')}</button>
                        <Show when={group.kind !== 'directory'}>
                          <button type="button" class="vt-btn sm quiet vt-repovis-add-wt" onClick={() => setWtDialogRepo({ path: group.path })}>+ {t('워크트리')}</button>
                        </Show>
                        <Show when={group.projectId}>
                          <button
                            type="button"
                            class="vt-btn sm quiet danger"
                            disabled={!!busyRepo()[group.path]}
                            aria-label={t('{name} 제거', { name: group.name })}
                            onClick={() => { void removeProject(group); }}
                          >{t('제거')}</button>
                        </Show>
                      </div>
                      {sessionChips(main())}
                      <Show when={shown().length > 0 || external().length > 0 || (group.prunable || 0) > 0}>
                        <div class="vt-repovis-wtlist">
                          <For each={shown()}>{(wt) => wtRow(wt)}</For>
                          <Show when={external().length > 0}>
                            <button type="button" class="vt-btn sm quiet vt-repovis-more" aria-expanded={!!openExternal()[group.path]}
                              onClick={() => setOpenExternal((m) => ({ ...m, [group.path]: !m[group.path] }))}>
                              {openExternal()[group.path] ? t('외부 워크트리 접기') : t('외부 워크트리 {n}개', { n: external().length })}
                            </button>
                            <Show when={openExternal()[group.path]}>
                              <For each={external()}>{(wt) => wtRow(wt)}</For>
                            </Show>
                          </Show>
                          <Show when={(group.prunable || 0) > 0}>
                            <button type="button" class="vt-btn sm quiet vt-repovis-more" disabled={!!busyRepo()[group.path]}
                              data-tip={t('폴더가 지워진 워크트리의 git 등록만 지웁니다(git worktree prune)')}
                              onClick={() => { void pruneRepo(group); }}>
                              {t('폴더 없는 워크트리 {n}개 정리', { n: group.prunable || 0 })}
                            </button>
                          </Show>
                        </div>
                      </Show>
                    </div>
                  );
                }}
              </For>
            </div>
          </div>
          <Show when={errorMsg()}><div class="vt-wtd-error vt-repovis-error">{errorMsg()}</div></Show>
          {/* §3 — "왜 이것들이 목록에 있나"의 답. 지금까지 화면 어디에도 없었다.
              경계 자체는 **읽기 전용**이다: `~/.vt.env`는 `lib/vt_env.sh`가 단일
              소유자이고, 설정 파일을 다른 경로로 고쳐 쓰지 않는다는 규칙이 있다. */}
          {/* 구역 「탐색 경계」 — 예전에는 시트 바닥 한 줄이었다. 구역 머리(12/600 + 선) + 경로마다 한 줄. 읽기 전용. */}
          <section class="vt-repovis-sec">
            <h3 class="vt-repovis-sec-head">{t('탐색 경계')}</h3>
            <Show when={roots().length} fallback={<div class="vt-repovis-root">—</div>}>
              <For each={roots()}>
                {(root) => <div class="vt-repovis-root" data-tip="VT_BROWSE_ROOTS" data-tip-sub="~/.vt.env">{root}</div>}
              </For>
            </Show>
          </section>
          </Show>
        </div>
      </div>
      <Show when={markMenu()}>
        {(m) => (
          <Portal>
            <RepoMarkPicker x={m().x} y={m().y} name={m().name} mark={markOf(prefs().marks, m().id)}
              onChange={(mark) => setRepoMark(m().id, mark)} onClose={() => setMarkMenu(null)} />
          </Portal>
        )}
      </Show>
      <Show when={wtDialogRepo()}>
        {(target) => (
          <WorktreeDialog
            deps={props.deps}
            defaultRepo={target().path}
            onClose={() => setWtDialogRepo(null)}
            onCreated={onWorktreeCreated}
          />
        )}
      </Show>
    </>
  );
}
