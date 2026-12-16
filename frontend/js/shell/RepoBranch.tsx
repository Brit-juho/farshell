// 저장소 한 묶음의 가지 그래프(세션 로직 점검 단계 5, 시안 5차 데스크톱 P1·P2).
//
//   [폴더] farshell  ⑂ dev                     2   ← 머리(누르면 접기)
//     ○ 세션                                       ← 메인 작업 트리
//     ╰ 워크트리 fix/x                             ← 같은 저장소의 다른 작업 트리
//         ○ 세션
//           ╰ ▣ 위임 하위 세션 · 보고 도착
//     ◌ 종료 2 · 마지막 3시간 전                    ← EndedFold
//
// 가지선은 칸마다 거터 SVG로 긋는다(시안과 같은 좌표: 줄기 x=21, 워크트리 가지 x=35, 마디 중심 y=14 — 마디 22px이 칸 위 3px에서 시작한다, 72-rail-graph.css).
// 칸 사이가 끊기지 않게 각 칸은 위로 0부터, 아래로 100%까지 선을 잇고, 마지막 칸만 마디에서 멈춘다.
import { For, Show, type JSX } from 'solid-js';
import { t } from '../core/i18n.js';
import { icon } from '../ui/icons.js';
import { shellIcon } from '../ui/icons-shell.js';
import type { RepoGroup, Lane } from './repo-tree.js';
import type { SessionRow } from './rail-data.js';
import { SessionNode, KidNode } from './SessionNode.js';
import { shortenPath } from './rail-hover-card.js';
import { markIconHtml, markStyle, type RepoMark } from './repo-marks.js';

export const X1 = 21;
export const X2 = 35;
const v = (x: number, y1: number | string, y2: number | string) => `<line x1="${x}" y1="${y1}" x2="${x}" y2="${y2}"/>`;

/** 세션 칸의 가지선. more = 이 저장소에서 이 칸 아래로 무언가(다른 세션·가지·종료) 더 있다. */
export function sessionLines(lane: 1 | 2, opts: { more: boolean; moreInLane: boolean; kids: boolean }): string {
  if (lane === 1) return v(X1, 0, 6) + (opts.more || opts.kids ? v(X1, 22, '100%') : '');
  return (opts.more ? v(X1, 0, '100%') : '') + v(X2, 0, 6) + (opts.moreInLane || opts.kids ? v(X2, 22, '100%') : '');
}
/** 세션 칸 바로 밑 내부 서브에이전트 묶음(.vt-rg-after)을 지나가는 선 — 묶음 높이 전체를 위에서 아래까지 잇는다.
 * 묶음 자기 갈래(부모 마디 x에서 행마다 꺾이는 선)는 CSS(.vt-native-row::before)가 같은 x에 긋는다(--vt-rg-x).
 * below = 이 세션의 같은 가지에서 묶음 아래로 더 있다(다음 세션·위임 하위). more = 저장소 줄기가 더 이어진다. */
export function afterLines(lane: 1 | 2, opts: { more: boolean; below: boolean }): string {
  if (lane === 1) return opts.below ? v(X1, 0, '100%') : '';
  return (opts.more ? v(X1, 0, '100%') : '') + (opts.below ? v(X2, 0, '100%') : '');
}
/** 위임 하위 칸의 가지선 — 부모 마디의 x에서 굽어 나온다. */
export function kidLines(lane: 1 | 2, opts: { more: boolean; continueParent: boolean }): string {
  const x = lane === 2 ? X2 : X1;
  const trunk = lane === 2 && opts.more ? v(X1, 0, '100%') : '';
  return trunk + `<path d="M${x} 0V5C${x} 13 ${x + 3} 13 ${x + 9} 13"/>` + (opts.continueParent ? v(x, 0, '100%') : '');
}
/** 워크트리 가지 머리 — 줄기에서 x=35로 굽어 나간다. */
export function worktreeLines(more: boolean): string {
  return (more ? v(X1, 0, '100%') : v(X1, 0, 2)) + `<path d="M${X1} 0C${X1} 14 ${X2} 6 ${X2} 22"/>`;
}
export function headLines(hasBody: boolean): string {
  return hasBody ? v(X1, 23, '100%') : '';
}
export function endLines(last: boolean): string {
  return v(X1, 0, last ? 9 : '100%');
}

const laneKey = (l: Lane<SessionRow>) => l.worktree?.key ?? '';
const rowKey = (r: SessionRow) => r.tmuxName || r.sessionId || r.name;

export interface RepoBranchProps {
  group: RepoGroup<SessionRow>;
  collapsed: boolean;
  onToggle: () => void;
  isActive: (row: SessionRow) => boolean;
  /** 세션 칸에 넘길 나머지(편집·메뉴·열기·위임 접기 …) — Rail.tsx가 정한다. */
  nodeProps: (row: SessionRow, kids?: SessionRow[]) => Omit<Parameters<typeof SessionNode>[0], 'row' | 'active' | 'geometry'>;
  kidsCollapsed: (row: SessionRow) => boolean;
  /** 「종료 N」 칸들. 마지막 칸 여부를 받아 그린다. */
  ended?: (last: boolean) => JSX.Element;
  hasEnded: boolean;
  /** 저장소 머리의 「+」 — 그 저장소(메인 작업 트리)에서 새 세션. 없으면 버튼이 없다(원격 맥 등). */
  onNew?: (root: string) => void;
  /** 세션 칸 바로 밑(내부 서브에이전트 목록). */
  afterNode?: (row: SessionRow) => JSX.Element;
  /** 그 세션 밑에 afterNode가 실제로 무엇을 그리는가 — 그래야 마디 아래 선과 묶음을 지나는 선을 잇는다. */
  hasAfter?: (row: SessionRow) => boolean;
  /** 이 저장소의 표식(repo-marks.ts) — 없으면 폴더. */
  mark?: RepoMark | null;
  /** 머리 우클릭 — 표식 선택판을 연다(저장소 밖·원격 맥이면 없다). */
  onMarkMenu?: (e: MouseEvent) => void;
}

export function RepoBranch(p: RepoBranchProps) {
  const g = () => p.group;
  const lanes = () => g().lanes;
  const waiting = () => Number(g().waiting) || 0;
  // 열었을 때 보일 것(세션 가지·「종료 N」)이 없으면 여닫는 표시와 동작을 없앤다.
  const foldable = () => lanes().length > 0 || p.hasEnded;
  const hasBody = () => !p.collapsed && foldable();
  const title = () => (g().repository ? g().name : t('저장소 밖'));
  // 이 가지(lane) 뒤에 다른 가지나 종료 칸이 있는가 — 줄기(x=21)를 계속 그을지.
  const moreAfterLane = (li: number) => li < lanes().length - 1 || p.hasEnded;
  return (
    <section class="vt-rg" classList={{ outside: !g().repository, unlisted: g().unlisted, collapsed: p.collapsed }} aria-label={title()}>
      {/* 머리 = 접기 버튼 + (저장소면) 「+」 새 세션 버튼. 둘은 형제다 — 버튼 안에 버튼을 두지 않는다. */}
      <div class="vt-rg-headrow">
      <button type="button" class="vt-rg-row vt-rg-head" aria-expanded={foldable() ? !p.collapsed : undefined}
        onClick={() => { if (foldable()) p.onToggle(); }}
        onContextMenu={(e) => { if (!p.onMarkMenu || !g().repository) return; e.preventDefault(); p.onMarkMenu(e); }}
        data-tip={g().root || undefined} data-tip-side="right">
        <span class="vt-rg-gut">
          <svg class="vt-rg-ln" aria-hidden="true" innerHTML={headLines(hasBody())} />
          <span class="vt-rg-ic" style={g().repository ? markStyle(p.mark ?? null) : undefined}
            innerHTML={g().repository ? markIconHtml(p.mark?.icon || 'folder', 13, 2) : shellIcon('home', 13, 2)} />
        </span>
        <span class="vt-rg-body vt-rg-a">
          <span class="vt-rg-rn">{title()}</span>
          <Show when={g().mainBranch}>
            <span class="vt-rg-rb" data-tip={g().mainBranch!} data-tip-sub={t('메인 작업 트리의 브랜치')} data-tip-side="right">
              <span innerHTML={icon('git-branch', 12, 2)} /><span class="vt-rg-rbn">{g().mainBranch}</span>
            </span>
          </Show>
          <span class="vt-rg-sp" />
          <Show when={g().count > 0}>
            {/* 접은 머리에서는 살아 있는 세션 수와 그중 입력 대기 수를 함께 보인다(「3 · 1」) — 펼치면 세션이 보이므로 수만. */}
            <span class="vt-rg-tm vt-rg-live" classList={{ 'has-waiting': p.collapsed && waiting() > 0 }}
              data-tip={p.collapsed ? t('실행 중 {n} · 입력 대기 {w}', { n: g().count, w: waiting() }) : undefined} data-tip-side="right">
              {g().count}
              <Show when={p.collapsed && waiting() > 0}>
                <span class="vt-rg-live-sep" aria-hidden="true">·</span><span class="vt-rg-live-w c-waiting">{waiting()}</span>
              </Show>
            </span>
          </Show>
          <Show when={foldable()}><span class="vt-rg-caret" innerHTML={icon('chevron-down', 12, 2)} /></Show>
        </span>
      </button>
      <Show when={p.onNew && g().repository && g().root}>
        <button type="button" class="vt-icon-btn sm vt-rg-new" aria-label={t('{name}에서 새 세션', { name: title() })}
          data-tip={t('{name}에서 새 세션', { name: title() })} data-tip-side="left"
          onClick={() => p.onNew!(g().root!)} innerHTML={icon('plus', 14, 2)} />
      </Show>
      </div>
      <Show when={!p.collapsed}>
        {/* 갈래·세션은 열쇠(문자열)로 돈다 — 폴링마다 새 객체가 와도 칸 DOM(편집 중 입력창·열린 메뉴·포커스)이 그대로다. */}
        <For each={lanes().map(laneKey)}>{(key, li) => (
          <Show when={lanes().find((l) => laneKey(l) === key)}>
            {(lane) => <LaneView lane={lane()} more={moreAfterLane(li())} {...p} />}
          </Show>
        )}</For>
        <Show when={p.hasEnded}>{p.ended?.(true)}</Show>
      </Show>
    </section>
  );
}

function LaneView(props: RepoBranchProps & { lane: Lane<SessionRow>; more: boolean }) {
  const lane2 = () => !!props.lane.worktree;
  const laneNo = (): 1 | 2 => (lane2() ? 2 : 1);
  const sessions = () => props.lane.sessions;
  return (
    <>
      <Show when={props.lane.worktree}>
        {(w) => (
          <Show when={w().folder} fallback={
            <div class="vt-rg-row vt-rg-wt" data-tip={w().key} data-tip-side="right">
              <span class="vt-rg-gut"><svg class="vt-rg-ln" aria-hidden="true" innerHTML={worktreeLines(props.more)} /></span>
              <span class="vt-rg-body">
                <span class="vt-rg-wtl">{t('워크트리')}</span>
                <span class="vt-rg-name">{w().branch || w().name}</span>
              </span>
            </div>
          }>
            {/* 저장소 밖의 폴더 가지 — 워크트리 가지와 같은 모양, 이름 자리에 경로(홈은 ~, 길면 가운데 줄임 · 툴팁은 줄이지 않은 절대 경로 — 다른 맥에서 사용자 이름이 달라도 구별된다). */}
            <div class="vt-rg-row vt-rg-wt vt-rg-dir" data-tip={w().folder!} data-tip-side="right">
              <span class="vt-rg-gut"><svg class="vt-rg-ln" aria-hidden="true" innerHTML={worktreeLines(props.more)} /></span>
              <span class="vt-rg-body">
                <span class="vt-rg-dirico" innerHTML={shellIcon('folder', 12, 2)} />
                <span class="vt-rg-name vt-rg-path">{shortenPath(w().folder!, 34)}</span>
              </span>
            </div>
          </Show>
        )}
      </Show>
      <For each={sessions().map((x) => rowKey(x.row))}>{(key, si) => {
        const entry = () => sessions().find((x) => rowKey(x.row) === key);
        const lastInLane = () => si() === sessions().length - 1;
        const kidsShown = () => { const e = entry(); return !e || props.kidsCollapsed(e.row) ? [] : e.kids; };
        // 메인 가지(lane 1)는 줄기 자체가 가지라 「아래에 더 있음」에 같은 가지의 다음 세션도 든다.
        const more = () => (lane2() ? props.more : !lastInLane() || props.more);
        const after = () => { const e = entry(); return !!(e && props.afterNode && props.hasAfter?.(e.row)); };
        // 서브에이전트 묶음 아래로 같은 가지가 더 이어지는가(위임 하위 · 같은 가지의 다음 세션 · 메인 가지면 저장소 줄기).
        const belowAfter = () => kidsShown().length > 0 || (lane2() ? !lastInLane() : more());
        return (
          <Show when={entry()}>
            {(s) => <>
              <SessionNode
                row={s().row}
                active={props.isActive(s().row)}
                geometry={{ lane: laneNo(), lines: sessionLines(laneNo(), { more: more(), moreInLane: !lastInLane(), kids: kidsShown().length > 0 || after() }) }}
                {...props.nodeProps(s().row, s().kids)}
              />
              <Show when={after()}>
                {/* 서브에이전트 묶음도 가지 그래프의 한 칸 — 같은 x에 갈래를 긋고(--vt-rg-x), 지나가는 줄기·가지를 묶음 끝까지 잇는다.
                    선 SVG는 내용 뒤에 둬 행 호버 바탕이 선을 덮지 않게 한다. */}
                <div class="vt-rg-after" classList={{ l2: lane2() }} style={{ '--vt-rg-x': `${lane2() ? X2 : X1}px` }}>
                  {props.afterNode!(s().row)}
                  <svg class="vt-rg-ln" aria-hidden="true" innerHTML={afterLines(laneNo(), { more: props.more, below: belowAfter() })} />
                </div>
              </Show>
              <For each={kidsShown().map(rowKey)}>{(kk, ki) => (
                <Show when={kidsShown().find((k) => rowKey(k) === kk)}>
                  {(kid) => (
                    <KidNode
                      row={kid()}
                      active={props.isActive(kid())}
                      lane={laneNo()}
                      lines={kidLines(laneNo(), {
                        more: props.more,
                        continueParent: ki() < kidsShown().length - 1 || (lane2() ? !lastInLane() : more()),
                      })}
                      {...props.nodeProps(kid())}
                    />
                  )}
                </Show>
              )}</For>
            </>}
          </Show>
        );
      }}</For>
    </>
  );
}
