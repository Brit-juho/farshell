// 저장소 표식(2026-11) — 레일·폰 저장소 머리의 폴더 아이콘을 저장소마다 다른 아이콘·색으로 바꾼다(구분용).
//
// 정본은 **그 맥의 전역 설정** `rail.repoMarks`(core/settings.js, `/api/workspace`) — 정렬(rail.sort)과 같은 자리라
// 그 맥을 보는 모든 기기가 같은 표식을 본다. 값은 `{"marks":{"<저장소 id>":{"icon":"code","color":"blue"}}}`.
// 저장소 id는 카탈로그의 projects.id(무작위 32자 hex, 경로가 같으면 그대로 — session_catalog/db.py 형식 v4).
//
// 아이콘·색은 **정해진 목록의 이름만** 저장한다. 모르는 이름은 읽을 때 버린다(기본 폴더로 그린다) — 저장된 값이
// innerHTML·style로 흘러가지 않는다. 아이콘 path는 Lucide(ISC, lucide-static 0.460.0)의 24x24 stroke 좌표를
// 그대로 옮긴 고정 데이터다. 색은 테마마다 대비를 맞춘 터미널 색 토큰(--color-term-*)을 빌린다.
import { t } from '../core/i18n.js';
import { shellIcon } from '../ui/icons-shell.js';

export const MARKS_KEY = 'rail.repoMarks';
/** 저장소 상한(server/repo_store.py MAX_REPOS와 같은 수). 넘으면 오래 전에 정한 것부터 빠진다. */
export const MARKS_MAX = 200;

/** 고를 수 있는 아이콘. 'folder'(기본)는 icons.js에 있어 여기 path가 없다. */
const MARK_PATHS: Record<string, string> = {
  code: '<polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/>',
  server: '<rect width="20" height="8" x="2" y="2" rx="2" ry="2"/><rect width="20" height="8" x="2" y="14" rx="2" ry="2"/><line x1="6" x2="6.01" y1="6" y2="6"/><line x1="6" x2="6.01" y1="18" y2="18"/>',
  globe: '<circle cx="12" cy="12" r="10"/><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/><path d="M2 12h20"/>',
  smartphone: '<rect width="14" height="20" x="5" y="2" rx="2" ry="2"/><path d="M12 18h.01"/>',
  database: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5V19A9 3 0 0 0 21 19V5"/><path d="M3 12A9 3 0 0 0 21 12"/>',
  cloud: '<path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z"/>',
  layers: '<path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/><path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65"/><path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/>',
  'book-open': '<path d="M12 7v14"/><path d="M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z"/>',
  wrench: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
  'flask-conical': '<path d="M10 2v7.527a2 2 0 0 1-.211.896L4.72 20.55a1 1 0 0 0 .9 1.45h12.76a1 1 0 0 0 .9-1.45l-5.069-10.127A2 2 0 0 1 14 9.527V2"/><path d="M8.5 2h7"/><path d="M7 16h10"/>',
  briefcase: '<path d="M16 20V4a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/><rect width="20" height="14" x="2" y="6" rx="2"/>',
  'gamepad-2': '<line x1="6" x2="10" y1="11" y2="11"/><line x1="8" x2="8" y1="9" y2="13"/><line x1="15" x2="15.01" y1="12" y2="12"/><line x1="18" x2="18.01" y1="10" y2="10"/><path d="M17.32 5H6.68a4 4 0 0 0-3.978 3.59c-.006.052-.01.101-.017.152C2.604 9.416 2 14.456 2 16a3 3 0 0 0 3 3c1 0 1.5-.5 2-1l1.414-1.414A2 2 0 0 1 9.828 16h4.344a2 2 0 0 1 1.414.586L17 18c.5.5 1 1 2 1a3 3 0 0 0 3-3c0-1.545-.604-6.584-.685-7.258-.007-.05-.011-.1-.017-.151A4 4 0 0 0 17.32 5z"/>',
  music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
  star: '<path d="M11.525 2.295a.53.53 0 0 1 .95 0l2.31 4.679a2.123 2.123 0 0 0 1.595 1.16l5.166.756a.53.53 0 0 1 .294.904l-3.736 3.638a2.123 2.123 0 0 0-.611 1.878l.882 5.14a.53.53 0 0 1-.771.56l-4.618-2.428a2.122 2.122 0 0 0-1.973 0L6.396 21.01a.53.53 0 0 1-.77-.56l.881-5.139a2.122 2.122 0 0 0-.611-1.879L2.16 9.795a.53.53 0 0 1 .294-.906l5.165-.755a2.122 2.122 0 0 0 1.597-1.16z"/>',
  heart: '<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/>',
  zap: '<path d="M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z"/>',
  // 2026-12 추가 — 같은 Lucide 0.460.0에서 옮겼다.
  terminal: '<polyline points="4 17 10 11 4 5"/><line x1="12" x2="20" y1="19" y2="19"/>',
  cpu: '<rect width="16" height="16" x="4" y="4" rx="2"/><rect width="6" height="6" x="9" y="9" rx="1"/><path d="M15 2v2"/><path d="M15 20v2"/><path d="M2 15h2"/><path d="M2 9h2"/><path d="M20 15h2"/><path d="M20 9h2"/><path d="M9 2v2"/><path d="M9 20v2"/>',
  bot: '<path d="M12 8V4H8"/><rect width="16" height="12" x="4" y="8" rx="2"/><path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/>',
  brain: '<path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z"/><path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z"/><path d="M15 13a4.5 4.5 0 0 1-3-4 4.5 4.5 0 0 1-3 4"/><path d="M17.599 6.5a3 3 0 0 0 .399-1.375"/><path d="M6.003 5.125A3 3 0 0 0 6.401 6.5"/><path d="M3.477 10.896a4 4 0 0 1 .585-.396"/><path d="M19.938 10.5a4 4 0 0 1 .585.396"/><path d="M6 18a4 4 0 0 1-1.967-.516"/><path d="M19.967 17.484A4 4 0 0 1 18 18"/>',
  rocket: '<path d="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09z"/><path d="m12 15-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z"/><path d="M9 12H4s.55-3.03 2-4c1.62-1.08 5 0 5 0"/><path d="M12 15v5s3.03-.55 4-2c1.08-1.62 0-5 0-5"/>',
  shield: '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
  lock: '<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  key: '<path d="m15.5 7.5 2.3 2.3a1 1 0 0 0 1.4 0l2.1-2.1a1 1 0 0 0 0-1.4L19 4"/><path d="m21 2-9.6 9.6"/><circle cx="7.5" cy="15.5" r="5.5"/>',
  palette: '<circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/><circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/><circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/><circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.926 0 1.648-.746 1.648-1.688 0-.437-.18-.835-.437-1.125-.29-.289-.438-.652-.438-1.125a1.64 1.64 0 0 1 1.668-1.668h1.996c3.051 0 5.555-2.503 5.555-5.554C21.965 6.012 17.461 2 12 2z"/>',
  camera: '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3"/>',
  film: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M7 3v18"/><path d="M3 7.5h4"/><path d="M3 12h18"/><path d="M3 16.5h4"/><path d="M17 3v18"/><path d="M17 7.5h4"/><path d="M17 16.5h4"/>',
  'shopping-cart': '<circle cx="8" cy="21" r="1"/><circle cx="19" cy="21" r="1"/><path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12"/>',
  coffee: '<path d="M10 2v2"/><path d="M14 2v2"/><path d="M16 8a1 1 0 0 1 1 1v8a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4V9a1 1 0 0 1 1-1h14a4 4 0 1 1 0 8h-1"/><path d="M6 2v2"/>',
  leaf: '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.48 19 2c1 2 2 4.18 2 8 0 5.5-4.78 10-10 10Z"/><path d="M2 21c0-3 1.85-5.36 5.08-6C9.5 14.52 12 13 13 12"/>',
  flame: '<path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z"/>',
  puzzle: '<path d="M15.39 4.39a1 1 0 0 0 1.68-.474 2.5 2.5 0 1 1 3.014 3.015 1 1 0 0 0-.474 1.68l1.683 1.682a2.414 2.414 0 0 1 0 3.414L19.61 15.39a1 1 0 0 1-1.68-.474 2.5 2.5 0 1 0-3.014 3.015 1 1 0 0 1 .474 1.68l-1.683 1.682a2.414 2.414 0 0 1-3.414 0L8.61 19.61a1 1 0 0 0-1.68.474 2.5 2.5 0 1 1-3.014-3.015 1 1 0 0 0 .474-1.68l-1.683-1.682a2.414 2.414 0 0 1 0-3.414L4.39 8.61a1 1 0 0 1 1.68.474 2.5 2.5 0 1 0 3.014-3.015 1 1 0 0 1-.474-1.68l1.683-1.682a2.414 2.414 0 0 1 3.414 0z"/>',
  package: '<path d="M11 21.73a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73z"/><path d="M12 22V12"/><path d="m3.3 7 7.703 4.734a2 2 0 0 0 1.994 0L20.7 7"/><path d="m7.5 4.27 9 5.15"/>',
  'git-branch': '<line x1="6" x2="6" y1="3" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/>',
  'chart-bar': '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M7 16h8"/><path d="M7 11h12"/><path d="M7 6h3"/>',
  calendar: '<path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/>',
  'message-circle': '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  'graduation-cap': '<path d="M21.42 10.922a1 1 0 0 0-.019-1.838L12.83 5.18a2 2 0 0 0-1.66 0L2.6 9.08a1 1 0 0 0 0 1.832l8.57 3.908a2 2 0 0 0 1.66 0z"/><path d="M22 10v6"/><path d="M6 12.5V16a6 3 0 0 0 12 0v-3.5"/>',
  bug: '<path d="m8 2 1.88 1.88"/><path d="M14.12 3.88 16 2"/><path d="M9 7.13v-1a3.003 3.003 0 1 1 6 0v1"/><path d="M12 20c-3.3 0-6-2.7-6-6v-3a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v3c0 3.3-2.7 6-6 6"/><path d="M12 20v-9"/><path d="M6.53 9C4.6 8.8 3 7.1 3 5"/><path d="M6 13H2"/><path d="M3 21c0-2.1 1.7-3.9 3.8-4"/><path d="M20.97 5c0 2.1-1.6 3.8-3.5 4"/><path d="M22 13h-4"/><path d="M17.2 17c2.1.1 3.8 1.9 3.8 4"/>',
};

/** 선택판 순서. 맨 앞 'folder'가 기본(표식 없음과 같다). */
export const MARK_ICONS: string[] = ['folder', ...Object.keys(MARK_PATHS)];

/** 색 이름 → CSS 값. ''(기본)은 지금처럼 본문 색. 선택판에서 색상환 순서로 보인다.
 * 2026-12 추가 색(orange·lime·teal·indigo·pink)은 테마마다 대비를 맞춘 터미널 색 두 개를 섞어 만든다 — 테마를 따로 손대지 않아도
 * 그 테마의 밝기를 따라간다. gray는 보조 글자색. */
export const MARK_COLORS: Record<string, string> = {
  red: 'var(--color-term-red)',
  orange: 'color-mix(in srgb, var(--color-term-red) 55%, var(--color-term-amber))',
  amber: 'var(--color-term-amber)',
  lime: 'color-mix(in srgb, var(--color-term-green) 55%, var(--color-term-amber))',
  green: 'var(--color-term-green)',
  teal: 'color-mix(in srgb, var(--color-term-green) 50%, var(--color-term-cyan))',
  cyan: 'var(--color-term-cyan)',
  blue: 'var(--color-term-blue)',
  indigo: 'color-mix(in srgb, var(--color-term-blue) 55%, var(--color-term-mag))',
  mag: 'var(--color-term-mag)',
  pink: 'color-mix(in srgb, var(--color-term-mag) 50%, var(--color-term-red))',
  gray: 'var(--color-sub)',
};
export const MARK_COLOR_NAMES: string[] = ['', ...Object.keys(MARK_COLORS)];

export interface RepoMark { icon: string; color: string }
export type RepoMarks = Record<string, RepoMark>;

// 저장소 id는 hex라 이 모양이면 충분하다. 밑줄을 빼 `__proto__`가 열쇠가 될 수 없게 한다.
const ID_RE = /^[A-Za-z0-9:.-]{1,128}$/;
const own = (o: object, k: string) => Object.prototype.hasOwnProperty.call(o, k);

function cleanMark(v: unknown): RepoMark | null {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return null;
  const o = v as Record<string, unknown>;
  const icon = typeof o.icon === 'string' && MARK_ICONS.includes(o.icon) ? o.icon : 'folder';
  const color = typeof o.color === 'string' && own(MARK_COLORS, o.color) ? o.color : '';
  return icon === 'folder' && !color ? null : { icon, color };
}

/** 설정 문자열 → 저장소 id별 표식. 깨진 값·모르는 이름은 버린다. */
export function parseRepoMarks(v: unknown): RepoMarks {
  const out: RepoMarks = Object.create(null);
  if (typeof v !== 'string' || !v) return out;
  let o: any;
  try { o = JSON.parse(v); } catch { return out; }
  const marks = o && typeof o === 'object' && !Array.isArray(o) ? o.marks : null;
  if (!marks || typeof marks !== 'object' || Array.isArray(marks)) return out;
  let n = 0;
  for (const id of Object.keys(marks)) {
    if (n >= MARKS_MAX) break;
    if (!ID_RE.test(id)) continue;
    const m = cleanMark(marks[id]);
    if (m) { out[id] = m; n += 1; }
  }
  return out;
}

export function encodeRepoMarks(marks: RepoMarks): string {
  const clean: Record<string, RepoMark> = Object.create(null);
  const ids = Object.keys(marks).filter((id) => ID_RE.test(id));
  // 상한을 넘으면 앞(오래 전에 정한 것)부터 뺀다 — withMark가 새로 정한 것을 끝에 붙인다.
  for (const id of ids.slice(Math.max(0, ids.length - MARKS_MAX))) {
    const m = cleanMark(marks[id]);
    if (m) clean[id] = m;
  }
  return JSON.stringify({ marks: clean });
}

/** 한 저장소의 표식을 바꾼 새 묶음. 기본(폴더·기본 색)이면 지운다. 바꾼 것은 끝으로 옮긴다. */
export function withMark(marks: RepoMarks, id: string, mark: Partial<RepoMark> | null): RepoMarks {
  const out: RepoMarks = Object.create(null);
  for (const k of Object.keys(marks)) if (k !== id) out[k] = marks[k];
  if (!ID_RE.test(id) || !mark) return out;
  const m = cleanMark({ ...(marks[id] || { icon: 'folder', color: '' }), ...mark });
  if (m) out[id] = m;
  return out;
}

export function markOf(marks: RepoMarks, id: string | null | undefined): RepoMark | null {
  return id && own(marks, id) ? marks[id] : null;
}

/** 아이콘 SVG 문자열(고정 데이터만 — 이름은 목록에서 골라 쓴다). */
export function markIconHtml(name: string, size: number, strokeWidth = 2): string {
  const body = own(MARK_PATHS, name) ? MARK_PATHS[name] : null;
  if (!body) return shellIcon('folder', size, strokeWidth);
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 24 24" `
    + `fill="none" stroke="currentColor" stroke-width="${strokeWidth}" stroke-linecap="round" stroke-linejoin="round" `
    + `aria-hidden="true" focusable="false">${body}</svg>`;
}

/** 머리 아이콘 칸의 style — 색이 있으면 아이콘을 그 색으로, withBg면 칸 바탕도 그 색을 옅게(레일의 22px 칸).
 * 바탕 칸이 없는 곳(폰 머리)은 withBg=false로 글자색만. */
export function markStyle(mark: RepoMark | null, withBg = true): Record<string, string> | undefined {
  const c = mark?.color && own(MARK_COLORS, mark.color) ? MARK_COLORS[mark.color] : '';
  if (!c) return undefined;
  return withBg ? { color: c, background: `color-mix(in srgb, ${c} 16%, var(--color-bg-3))` } : { color: c };
}

/** 사람이 읽는 이름(선택판 aria-label·툴팁). 언어가 바뀔 수 있어 부를 때마다 만든다. */
export function markColorLabel(name: string): string {
  const L: Record<string, string> = {
    '': t('기본 색'), blue: t('파랑'), cyan: t('청록'), green: t('초록'), amber: t('노랑'), red: t('빨강'), mag: t('보라'),
    orange: t('주황'), lime: t('연두'), teal: t('옥색'), indigo: t('남색'), pink: t('분홍'), gray: t('회색'),
  };
  return own(L, name) ? L[name] : name;
}
export function markIconLabel(name: string): string {
  const L: Record<string, string> = {
    folder: t('폴더'), code: t('코드'), server: t('서버'), globe: t('웹'), smartphone: t('앱'), database: t('데이터베이스'),
    cloud: t('클라우드'), layers: t('라이브러리'), 'book-open': t('문서'), wrench: t('도구'), 'flask-conical': t('실험'),
    briefcase: t('업무'), 'gamepad-2': t('게임'), music: t('음악'), star: t('별'), heart: t('하트'), zap: t('번개'),
    terminal: t('터미널'), cpu: t('하드웨어'), bot: t('봇'), brain: t('인공지능'), rocket: t('출시'), shield: t('보안'),
    lock: t('잠금'), key: t('열쇠'), palette: t('디자인'), camera: t('사진'), film: t('영상'), 'shopping-cart': t('쇼핑'),
    coffee: t('커피'), leaf: t('자연'), flame: t('불꽃'), puzzle: t('플러그인'), package: t('패키지'), 'git-branch': t('브랜치'),
    'chart-bar': t('통계'), calendar: t('일정'), 'message-circle': t('채팅'), users: t('팀'), 'graduation-cap': t('공부'), bug: t('버그'),
  };
  return own(L, name) ? L[name] : name;
}
