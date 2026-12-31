// 레일 저장소 가지 그래프(세션 로직 점검 단계 5) — repo-tree.ts 모델, 둘째 줄 문장, 칸·묶음 DOM.
'use strict';
const { test, after } = require('node:test');
const assert = require('node:assert');
const { loadSolidBuild } = require('./helpers/solid-env');

const _envs = [];
after(() => { for (const e of _envs) { try { e.dom.window.close(); } catch (_) {} } });
async function mod() { const env = await loadSolidBuild(); _envs.push(env); return env; }

const row = (over) => ({
  sessionId: '', tmuxName: over.name, name: over.name, open: false, status: 'idle', unseen: false,
  since: null, tool: null, kind: null, badge: null, diffFiles: null, origin: 'local', viewLabel: null,
  otherScreens: 0, otherClients: 0, ...over,
});
const home = (name, root, id = 'p-' + name, over = {}) => ({ project_id: id, root, name, repository: true, kind: 'checkout', path: root, registered: true, hidden: false, ...over });
const ctx = (root, linked, repositoryRoot) => ({ status: 'ready', root, worktree: { kind: linked ? 'linked' : 'main', repositoryRoot } });
const names = (xs) => Array.from(xs, (r) => r.name);
const plain = (v) => JSON.parse(JSON.stringify(v));   // vm 컨텍스트 객체를 이 쪽 값으로

test('세션은 서버가 정한 자리(home — CLI 위치 또는 셸 위치)의 저장소 밑으로', async () => {
  const m = await mod();
  const tree = m.buildRepoTree({ rows: [
    row({ name: 'a', home: home('farshell', '/r/farshell'), context: ctx('/r/other', false, '/r/other') }),
    row({ name: 'b', home: home('farshell', '/r/farshell'), context: ctx('/r/farshell', false, '/r/farshell') }),
  ] });
  assert.strictEqual(tree.length, 1);
  assert.strictEqual(tree[0].name, 'farshell');
  assert.deepStrictEqual(names(tree[0].lanes[0].sessions.map((s) => s.row)).sort(), ['a', 'b']);
});

test('같은 저장소의 링크드 작업 트리에 있으면 워크트리 가지, 메인 가지가 먼저', async () => {
  const m = await mod();
  const tree = m.buildRepoTree({ rows: [
    row({ name: 'wt', branch: 'fix/x', home: home('farshell', '/r/farshell'), context: ctx('/r/farshell-wt', true, '/r/farshell') }),
    row({ name: 'main', home: home('farshell', '/r/farshell'), context: ctx('/r/farshell', false, '/r/farshell') }),
  ] });
  const lanes = tree[0].lanes;
  assert.strictEqual(lanes[0].worktree, null);
  assert.deepStrictEqual({ ...lanes[1].worktree }, { key: '/r/farshell-wt', name: 'farshell-wt', branch: 'fix/x' });
  assert.deepStrictEqual(names(lanes[1].sessions.map((s) => s.row)), ['wt']);
});

test('머리 브랜치 — /api/repos가 먼저, 없으면 메인 작업 트리에 있는 세션의 브랜치(워크트리·다른 곳에 있는 세션 브랜치는 안 씀)', async () => {
  const m = await mod();
  const rows = [
    row({ name: 'wt', branch: 'fix/x', home: home('farshell', '/r/farshell'), context: ctx('/r/farshell-wt', true, '/r/farshell') }),
    row({ name: 'away', branch: 'other', home: home('farshell', '/r/farshell'), context: ctx('/r/other', false, '/r/other') }),
  ];
  assert.strictEqual(m.buildRepoTree({ rows }).find((g) => g.name === 'farshell').mainBranch, null);
  const withMain = [...rows, row({ name: 'main', branch: 'dev', home: home('farshell', '/r/farshell'), context: ctx('/r/farshell', false, '/r/farshell') })];
  assert.strictEqual(m.buildRepoTree({ rows: withMain })[0].mainBranch, 'dev');
  assert.strictEqual(m.buildRepoTree({ rows: withMain, mainBranches: new Map([['/r/farshell', 'master']]) })[0].mainBranch, 'master');
  const listed = m.buildRepoTree({ rows: [], projects: [{ id: 'A', name: 'acme', path: '/r/acme', kind: 'git', branch: 'feat/auth' }] });
  assert.strictEqual(listed[0].mainBranch, 'feat/auth', '저장소 목록의 브랜치가 먼저');
});

test('git 저장소는 미등록이어도 이름으로 묶고(흐리게), 「저장소 밖」은 git이 아닌 폴더·숨김·자리 모름만', async () => {
  const m = await mod();
  const tree = m.buildRepoTree({ rows: [
    row({ name: 'tmp' }),
    row({ name: 'new', context: ctx('/r/acme', false, '/r/acme'), cwd: '/r/acme' }),
    row({ name: 'unreg', home: home('acme', '/r/acme', 'A', { registered: false }), cwd: '/r/acme' }),
    row({ name: 'plain', home: home('notes', '/r/notes', 'N', { registered: false, repository: false }), cwd: '/r/notes' }),
    row({ name: 'hid', home: home('beta', '/r/beta', 'B', { hidden: true }), cwd: '/r/beta' }),
    row({ name: 'ok', home: home('gamma', '/r/gamma') }),
  ] });
  assert.deepStrictEqual(plain(tree.map((g) => [g.name, g.repository, g.unlisted])), [['acme', true, true], ['gamma', true, false], ['', false, false]]);
  assert.strictEqual(tree[2].key, m.OUTSIDE_KEY);
  assert.deepStrictEqual(names(tree[0].lanes.flatMap((l) => l.sessions.map((s) => s.row))), ['unreg']);
  assert.deepStrictEqual(names(tree[2].lanes.flatMap((l) => l.sessions.map((s) => s.row))).sort(), ['hid', 'new', 'plain', 'tmp']);
});

test('같은 저장소가 목록에 있으면 미등록 행이 있어도 흐리지 않다', async () => {
  const m = await mod();
  const tree = m.buildRepoTree({
    rows: [row({ name: 'a', home: home('acme', '/r/acme', 'A', { registered: false }) })],
    projects: [{ id: 'A', name: 'acme', path: '/r/acme', kind: 'git' }],
  });
  assert.deepStrictEqual(plain(tree.map((g) => [g.name, g.unlisted])), [['acme', false]]);
});

test('저장소 밖 — 지금 폴더별 가지로 묶고(같은 폴더는 한 가지), 폴더를 모르면 가지 없이', async () => {
  const m = await mod();
  const tree = m.buildRepoTree({ rows: [
    row({ name: 'a', cwd: '/Users/me/Downloads/scratch' }),
    row({ name: 'b', cwd: '/Users/me/Downloads/scratch/' }),
    row({ name: 'c', cwd: '/Users/me' }),
    row({ name: 'd' }),
    row({ name: 'r', cwd: '/r/acme', home: home('acme', '/r/acme') }),
  ] });
  const out = tree.find((g) => g.key === m.OUTSIDE_KEY);
  const lanes = out.lanes.map((l) => [l.worktree ? l.worktree.folder : null, names(l.sessions.map((s) => s.row)).sort()]);
  assert.deepStrictEqual(plain(lanes.sort((x, y) => String(x[0]).localeCompare(String(y[0])))),
    [['/Users/me', ['c']], ['/Users/me/Downloads/scratch', ['a', 'b']], [null, ['d']]]);
  const acme = tree.find((g) => g.name === 'acme');
  assert.strictEqual(acme.lanes[0].worktree, null, '목록의 저장소 안 세션은 폴더 가지를 만들지 않는다');
});

test('저장소 밖 폴더 가지 — 머리는 폴더 아이콘과 ~로 줄인 경로, 전체 경로는 툴팁', async () => {
  const m = await mod();
  const root = m.document.createElement('div');
  m.document.body.appendChild(root);
  m.mountRepoBranch(root, { key: m.OUTSIDE_KEY, name: '', repository: false, kind: null, root: null, mainBranch: null, count: 1, attention: false,
    lastActivity: 0, endedCount: 0, registered: 0, lanes: [{ worktree: { key: 'dir:/Users/me/Downloads/scratch', name: 'scratch', branch: null, folder: '/Users/me/Downloads/scratch' },
      sessions: [{ row: row({ name: 'notes', cwd: '/Users/me/Downloads/scratch' }), kids: [] }] }] });
  const head = root.querySelector('.vt-rg-dir');
  assert.ok(head);
  assert.strictEqual(head.querySelector('.vt-rg-path').textContent, '~/Downloads/scratch');
  assert.strictEqual(head.getAttribute('data-tip'), '/Users/me/Downloads/scratch', '툴팁은 줄이지 않은 절대 경로');
  // 마지막 가지(뒤에 가지·종료가 없음)의 머리는 줄기를 아래로 잇지 않는다.
  assert.ok(!/y2="100%"/.test(head.querySelector('svg').innerHTML.split('<path')[0]), head.querySelector('svg').innerHTML);
  assert.ok(!/워크트리/.test(head.textContent));
});

test('정렬 — 기본은 세션 있는 저장소 먼저 → 이름순, 세션은 만든 순(최근 것 먼저), 기준은 여러 단계', async () => {
  const m = await mod();
  const rows = [
    row({ name: 'a1', created: 10, home: home('alpha', '/r/a', 'A') }), row({ name: 'a2', created: 30, home: home('alpha', '/r/a', 'A') }),
    row({ name: 'c1', created: 5, status: 'waiting', home: home('gamma', '/r/c', 'C') }),
  ];
  const projects = [{ id: 'A', name: 'alpha', path: '/r/a', kind: 'git', registered: 300, last_activity: 1 },
    { id: 'B', name: 'beta', path: '/r/b', kind: 'git', registered: 100, last_activity: 9 },
    { id: 'C', name: 'gamma', path: '/r/c', kind: 'directory', registered: 200, last_activity: 5 },
    { id: 'D', name: 'delta', path: '/r/d', kind: 'git', registered: 400, last_activity: 2 }];
  const tree = m.buildRepoTree({ rows, projects });
  assert.deepStrictEqual(plain(tree.map((g) => g.name)), ['alpha', 'gamma', 'beta', 'delta'], '세션 있는 저장소(이름순) → 없는 저장소(이름순)');
  assert.deepStrictEqual(names(tree[0].lanes[0].sessions.map((s) => s.row)), ['a2', 'a1'], '만든 순(최근 것 먼저)');
  const reg = m.buildRepoTree({ rows, projects, sort: { repos: ['registered'], sessions: 'name', waitingFirst: false } });
  assert.deepStrictEqual(plain(reg.map((g) => g.name)), ['delta', 'alpha', 'gamma', 'beta']);
  assert.deepStrictEqual(names(reg[1].lanes[0].sessions.map((s) => s.row)), ['a1', 'a2']);
  const act = m.buildRepoTree({ rows, projects, sort: { repos: ['activity'], sessions: 'activity', waitingFirst: false }, activityOf: (r) => ({ a1: 2, a2: 1 })[r.name] || 0 });
  assert.deepStrictEqual(plain(act.map((g) => g.name)), ['beta', 'gamma', 'alpha', 'delta'], '최근 활동 같으면(alpha 2 = delta 2) 이름순');
  assert.deepStrictEqual(names(act[2].lanes[0].sessions.map((s) => s.row)), ['a1', 'a2']);
  const wait = m.buildRepoTree({ rows, projects, sort: { repos: ['waiting', 'sessions', 'name'], sessions: 'created', waitingFirst: false } });
  assert.deepStrictEqual(plain(wait.map((g) => g.name)), ['gamma', 'alpha', 'beta', 'delta'], '입력 대기 → 세션 있음 → 이름');
});

test('저장소 밖은 세션이 살아 있는 마지막 저장소 바로 아래 — 정렬 기준과 상관없이', async () => {
  const m = await mod();
  const projects = [{ id: 'A', name: 'alpha', path: '/r/a', kind: 'git', registered: 1 },
    { id: 'B', name: 'beta', path: '/r/b', kind: 'git', registered: 2 },
    { id: 'Z', name: 'zeta', path: '/r/z', kind: 'git', registered: 3 }];
  const rows = [row({ name: 'z1', home: home('zeta', '/r/z', 'Z') }), row({ name: 'x', cwd: '/tmp/x' })];
  const keys = (tree) => plain(tree.map((g) => g.key === m.OUTSIDE_KEY ? '밖' : g.name));
  assert.deepStrictEqual(keys(m.buildRepoTree({ rows, projects })), ['zeta', '밖', 'alpha', 'beta']);
  assert.deepStrictEqual(keys(m.buildRepoTree({ rows, projects, sort: { repos: ['name'], sessions: 'created', waitingFirst: false } })),
    ['alpha', 'beta', 'zeta', '밖'], '이름순이면 세션 있는 zeta가 맨 끝 — 그 바로 아래');
  assert.deepStrictEqual(keys(m.buildRepoTree({ rows: [rows[1]], projects })), ['밖', 'alpha', 'beta', 'zeta'], '세션 있는 저장소가 없으면 맨 위');
});

test('수동 정렬 — 정한 순서대로, 순서에 없는 새 세션은 가지 맨 아래(먼저 만든 것 위), 입력 대기 먼저는 쓰지 않는다', async () => {
  const m = await mod();
  const h = home('alpha', '/r/a', 'A');
  const rows = [row({ name: 'n1', created: 1, home: h, catalogSessionId: 'c1' }), row({ name: 'n2', created: 2, home: h, catalogSessionId: 'c2', status: 'waiting' }),
    row({ name: 'n3', created: 3, home: h, catalogSessionId: 'c3' }), row({ name: 'n4', created: 4, home: h })];
  const tree = m.buildRepoTree({ rows, sort: { repos: ['name'], sessions: 'manual', waitingFirst: true }, order: ['c3', 'c1', 'gone'] });
  assert.deepStrictEqual(names(tree[0].lanes[0].sessions.map((s) => s.row)), ['n3', 'n1', 'n2', 'n4']);
  assert.strictEqual(m.orderKey(rows[3]), 'tmux:n4', '카탈로그 기록 전이면 tmux 이름');
});

test('moveInOrder — 대상의 앞·뒤로 옮기고, 안 보이는 세션의 자리는 지키고, 넘치면 안 보이는 것부터 버린다', async () => {
  const m = await mod();
  assert.deepStrictEqual(plain(m.moveInOrder([], ['a', 'b', 'c', 'd'], 'd', 'b', 'before')), ['a', 'd', 'b', 'c']);
  assert.deepStrictEqual(plain(m.moveInOrder([], ['a', 'b', 'c', 'd'], 'a', 'c', 'after')), ['b', 'c', 'a', 'd']);
  assert.deepStrictEqual(plain(m.moveInOrder([], ['a', 'b'], 'a', 'zz', 'after')), ['a', 'b'], '대상이 없으면 그대로');
  assert.deepStrictEqual(plain(m.moveInOrder(['a', 'h', 'b', 'c'], ['a', 'b', 'c', 'n'], 'c', 'a', 'before')), ['c', 'a', 'h', 'b', 'n'],
    '입력 대기로 빠진 h의 자리는 남고, 새 세션 n은 뒤에 붙는다');
  const stored = Array.from({ length: 600 }, (_, i) => 'old' + i);
  const out = m.moveInOrder(stored, ['x', 'y'], 'y', 'x', 'before');
  assert.strictEqual(out.length, 500);
  assert.deepStrictEqual(plain(out.slice(-2)), ['y', 'x'], '보이는 것은 남는다');
  assert.ok(!out.includes('old0'), '안 보이는 오래된 것부터 버린다');
});

test('위임 하위 세션은 부모 밑(만든 순서), 부모가 목록에 없으면 최상위로', async () => {
  const m = await mod();
  const lin = (parent, createdAt) => ({ delegation: 'd', parent, state: 'running', outcome: null, createdAt, task: '', summary: '' });
  const tree = m.buildRepoTree({ rows: [
    row({ name: 'p', home: home('x', '/r/x') }),
    row({ name: 'k2', lineage: lin('p', 2), home: home('x', '/r/x') }),
    row({ name: 'k1', lineage: lin('p', 1), home: home('x', '/r/x') }),
    row({ name: 'orphan', lineage: lin('gone', 1), home: home('x', '/r/x') }),
  ] });
  const s = tree[0].lanes[0].sessions;
  const p = s.find((e) => e.row.name === 'p');
  assert.deepStrictEqual(names(p.kids), ['k1', 'k2']);
  assert.ok(s.some((e) => e.row.name === 'orphan'), '부모 없는 하위는 최상위');
  assert.strictEqual(tree[0].count, 4);
  const flat = plain(Array.from(m.flattenRows(tree), (e) => [e.row.name, e.kid]));
  const at = flat.findIndex(([n]) => n === 'p');
  assert.deepStrictEqual(flat.slice(at, at + 3), [['p', false], ['k1', true], ['k2', true]], '접힌 띠도 하위가 부모 바로 밑');
});

test('여러 단계 위임 — 손자도 최상위 세션 밑에 깊이 우선으로, 고리는 한 번만', async () => {
  const m = await mod();
  const lin = (parent, createdAt) => ({ parent, createdAt, state: 'running' });
  const tree = m.buildRepoTree({ rows: [
    row({ name: 'p', home: home('x', '/r/x') }),
    row({ name: 'c2', lineage: lin('p', 2), home: home('x', '/r/x') }),
    row({ name: 'c1', lineage: lin('p', 1), home: home('x', '/r/x') }),
    row({ name: 'g1', lineage: lin('c1', 3), home: home('x', '/r/x'), status: 'waiting' }),
    row({ name: 'loopA', lineage: lin('loopB', 1), home: home('x', '/r/x') }),
    row({ name: 'loopB', lineage: lin('loopA', 1), home: home('x', '/r/x') }),
    row({ name: 'hang', lineage: lin('loopA', 2), home: home('x', '/r/x') }),
    row({ name: 'hang2', lineage: lin('hang', 3), home: home('x', '/r/x') }),
  ] });
  const p = tree[0].lanes[0].sessions.find((e) => e.row.name === 'p');
  assert.deepStrictEqual(names(p.kids), ['c1', 'g1', 'c2']);
  assert.ok(tree[0].attention, '손자가 입력 대기여도 저장소가 위로');
  const top = names(tree[0].lanes[0].sessions.map((e) => e.row)).sort();
  assert.deepStrictEqual(top, ['loopA', 'loopB', 'p'], '계보 고리(데이터 이상)는 최상위로 — 목록에서 사라지지 않는다');
  const a = tree[0].lanes[0].sessions.find((e) => e.row.name === 'loopA');
  assert.deepStrictEqual(names(a.kids), ['hang', 'hang2'], '고리에 매달린 자손은 그대로 하위');
  assert.strictEqual(tree[0].count, 8);
});

test('저장소 목록에서 묶음이 생긴다 — 세션이 없어도 남고, 「종료 N」은 끝난 대화 수', async () => {
  const m = await mod();
  const tree = m.buildRepoTree({
    rows: [row({ name: 'live', home: home('farshell', '/r/farshell', 'P') })],
    projects: [{ id: 'P', name: 'farshell', path: '/r/farshell', kind: 'git', ended_count: 12, registered: 2, last_activity: 50 },
      { id: 'Q', name: 'notes', path: '/r/notes', kind: 'directory', ended_count: 0, registered: 1 }],
  });
  assert.deepStrictEqual(plain(tree.map((g) => [g.name, g.count, g.endedCount, g.lanes.length])), [['farshell', 1, 12, 1], ['notes', 0, 0, 0]]);
});

test('nodeLine — 「유휴」 없이 할 말이 있을 때만: 대기 유형 · 도구 요약 · 끝남(확인 안 함) · 마지막 지시', async () => {
  const m = await mod();
  assert.strictEqual(m.nodeLine({ status: 'idle' }), null);
  assert.deepStrictEqual({ ...m.nodeLine({ status: 'idle', lastPrompt: '고쳐줘' }) }, { tone: 'muted', text: '「고쳐줘」', detail: null });
  assert.deepStrictEqual({ ...m.nodeLine({ status: 'waiting', kind: 'approval', summary: 'npm' }) }, { tone: 'waiting', text: '승인 요청', detail: 'npm' });
  assert.deepStrictEqual({ ...m.nodeLine({ status: 'working', tool: 'Edit', summary: 'a.ts' }) }, { tone: 'working', text: 'Edit', detail: 'a.ts' });
  assert.strictEqual(m.nodeLine({ status: 'done', unseen: true }).text, '끝남 · 확인 안 함');
  assert.strictEqual(m.nodeLine({ status: 'done', unseen: false }).tone, 'muted');
});

test('kidLabel — 보고가 왔는데 부모가 아직 안 읽었으면 「보고 도착」', async () => {
  const m = await mod();
  assert.strictEqual(m.kidLabel({ state: 'reported', outcome: 'succeeded', reportUnread: true }).text, '보고 도착');
  assert.strictEqual(m.kidLabel({ state: 'reported', outcome: 'succeeded', reportUnread: false }).text, '보고 · 성공');
  assert.strictEqual(m.kidLabel({ state: 'reported', outcome: 'failed', reportUnread: false }).tone, 'error');
  assert.strictEqual(m.kidLabel({ state: 'running' }).text, '진행 중');
});

test('normalizeHome — 모양이 다르면 없는 것으로', async () => {
  const m = await mod();
  assert.strictEqual(m.normalizeHome(null), null);
  assert.strictEqual(m.normalizeHome({ project_id: 1, root: '/r', name: 'x' }), null);
  assert.deepStrictEqual({ ...m.normalizeHome({ project_id: 'p', root: '/r', name: 'x', repository: true }) },
    { project_id: 'p', root: '/r', name: 'x', repository: true, workspace_id: undefined, kind: undefined, path: undefined, registered: true, hidden: false },
    '옛 서버(등록 칸 없음)는 git 저장소를 등록된 것으로 본다');
  assert.strictEqual(m.normalizeHome({ project_id: 'p', root: '/r', name: 'x', repository: true, registered: false }).registered, false);
});

test('가지선 — 마지막 세션은 마디에서 멈추고, 워크트리 가지는 x=35, 줄기는 뒤에 더 있을 때만', async () => {
  const m = await mod();
  assert.ok(!m.sessionLines(1, { more: false, moreInLane: false, kids: false }).includes('100%'));
  assert.ok(m.sessionLines(1, { more: true, moreInLane: false, kids: false }).includes('y2="100%"'));
  const l2 = m.sessionLines(2, { more: false, moreInLane: false, kids: false });
  assert.ok(l2.includes('x1="35"') && !l2.includes('x1="21"'));
  assert.ok(m.sessionLines(2, { more: true, moreInLane: false, kids: false }).includes('x1="21"'));
  assert.ok(m.kidLines(1, { more: false, continueParent: false }).includes('<path'));
});

// ── DOM ────────────────────────────────────────────────────────────────────

test('세션 칸 — 1줄 이름·경과·⋯(늘 있음), 2줄은 할 말이 있을 때만, 「유휴」·「직접 만듦」 없음', async () => {
  const m = await mod();
  const root = m.document.createElement('div');
  m.document.body.appendChild(root);
  const calls = [];
  m.mountSessionNode(root, {
    row: row({ name: '결제 버그', tmuxName: 'farshell', status: 'idle', origin: 'external', agent: 'claude' }),
    active: false, geometry: { lane: 1, lines: '' },
    onOpen: () => calls.push('open'), onContext: (e) => calls.push(e.type),
  });
  const text = root.textContent;
  assert.ok(root.querySelector('.vt-rg-name').textContent === '결제 버그');
  assert.ok(root.querySelector('.vt-rg-more'), '⋯는 호버 없이도 있다');
  assert.strictEqual(root.querySelector('.vt-rg-b'), null, '할 말이 없으면 둘째 줄 없음');
  assert.ok(!/유휴|직접 만듦|이 화면에서 만듦/.test(text));
  root.querySelector('.vt-rg-more').dispatchEvent(new m.window.MouseEvent('click', { bubbles: true }));
  assert.deepStrictEqual(calls, ['click'], '⋯는 메뉴만 열고 칸을 열지 않는다');
});

test('세션 칸 — 입력 대기는 유형과 요약, 다른 맥에서 만든 세션만 만든 곳 표시', async () => {
  const m = await mod();
  const root = m.document.createElement('div');
  m.document.body.appendChild(root);
  m.mountSessionNode(root, {
    row: row({ name: 'w', status: 'waiting', kind: 'approval', summary: 'npm', origin: 'peer', originHost: 'M5' }),
    active: false, geometry: { lane: 1, lines: '' }, onOpen() {}, onContext() {},
  });
  assert.match(root.querySelector('.vt-rg-sm').textContent, /승인 요청\s*npm/);
  assert.ok(root.querySelector('.vt-srow-origin[data-origin="peer"]'));
  assert.ok(root.querySelector('.vt-rg-node.is-waiting'));
});

test('저장소 묶음 — 머리(이름·메인 브랜치·수), 워크트리 가지 머리, 종료 접기, 머리 누르면 접기', async () => {
  const m = await mod();
  const root = m.document.createElement('div');
  m.document.body.appendChild(root);
  const calls = [];
  const group = {
    key: 'P', name: 'farshell', repository: true, root: '/r/farshell', mainBranch: 'dev', count: 2, attention: false, lastActivity: 0,
    lanes: [
      { worktree: null, sessions: [{ row: row({ name: 'a' }), kids: [] }] },
      { worktree: { key: '/r/wt', name: 'wt', branch: 'fix/x' }, sessions: [{ row: row({ name: 'b' }), kids: [] }] },
    ],
    endedCount: 1,
  };
  m.mountRepoBranch(root, group, { calls, endedCount: 1 });
  const head = root.querySelector('.vt-rg-head');
  assert.match(head.textContent, /farshell/);
  assert.match(head.textContent, /dev/);
  assert.match(head.textContent, /2/);
  assert.match(root.querySelector('.vt-rg-wt').textContent, /워크트리\s*fix\/x/);
  assert.ok(root.querySelector('.vt-rg-node.l2'), '워크트리 가지의 세션은 두 번째 가지');
  assert.match(root.querySelector('.vt-rg-fold').textContent, /종료 1/);
  head.click();
  assert.deepStrictEqual(calls, ['toggle']);
});

test('저장소 밖 묶음 — 머리 이름은 「저장소 밖」', async () => {
  const m = await mod();
  const root = m.document.createElement('div');
  m.document.body.appendChild(root);
  m.mountRepoBranch(root, { key: m.OUTSIDE_KEY, name: '', repository: false, root: null, mainBranch: null, count: 1, attention: false,
    lastActivity: 0, lanes: [{ worktree: null, sessions: [{ row: row({ name: 'n' }), kids: [] }] }], ended: [] });
  assert.match(root.querySelector('.vt-rg-rn').textContent, /저장소 밖/);
  assert.ok(root.querySelector('.vt-rg.outside'));
});

// ── 교차 검토(Codex)에서 나온 보강 ─────────────────────────────────────────────

const lin = (parent) => ({ delegation: 'd', parent, state: 'running', outcome: null, createdAt: 1, task: '', summary: '' });
const groupWithKid = (stamp = 0) => ({
  key: 'P', name: 'farshell', repository: true, root: '/r/f', mainBranch: 'dev', count: 2, attention: false, lastActivity: stamp,
  lanes: [{ worktree: null, sessions: [{ row: row({ name: 'p', since: stamp }), kids: [row({ name: 'k', lineage: lin('p'), since: stamp })] }] }],
  ended: [],
});

test('하위 칸도 ⋯ 메뉴 버튼(키보드)·이름 편집을 받는다', async () => {
  const m = await mod();
  const root = m.document.createElement('div');
  m.document.body.appendChild(root);
  const calls = [];
  m.mountRepoBranch(root, groupWithKid(), { calls, editing: 'k' });
  const kid = root.querySelector('.vt-rg-kid');
  assert.ok(kid.querySelector('input.vt-wgrail-name-edit'), '하위 칸도 제자리 편집 입력창');
  kid.querySelector('.vt-rg-more').click();
  assert.deepStrictEqual(calls, ['menu:k']);
});

test('폴링으로 새 묶음 객체가 와도 같은 열쇠의 칸 DOM은 그대로다(편집 입력창·열린 메뉴가 안 뜯긴다)', async () => {
  const m = await mod();
  const root = m.document.createElement('div');
  m.document.body.appendChild(root);
  const { setGroup } = m.mountRepoBranch(root, groupWithKid(1));
  const before = [root.querySelector('.vt-rg-node'), root.querySelector('.vt-rg-kid')];
  setGroup(groupWithKid(2));
  const after = [root.querySelector('.vt-rg-node'), root.querySelector('.vt-rg-kid')];
  assert.strictEqual(after[0], before[0]);
  assert.strictEqual(after[1], before[1]);
});

test('종료 칸(대화) — 칸은 버튼이 아니고, 펼치기·이어서·메뉴가 형제 버튼이다', async () => {
  const m = await mod();
  const root = m.document.createElement('div');
  m.document.body.appendChild(root);
  m.mountConversationItem(root, { conversation: { id: 'c', provider: 'claude', title: '끝난 일', activity: 1 }, last: true });
  const er = root.querySelector('.vt-rg-er');
  assert.strictEqual(er.getAttribute('role'), null);
  const toggle = er.querySelector('button.vt-rg-er-toggle');
  assert.strictEqual(toggle.getAttribute('aria-expanded'), 'false');
  assert.ok(!toggle.querySelector('button'), '버튼 안에 버튼이 없다');
  assert.ok(er.querySelector('button.vt-rg-rs'), '「이어서」는 늘 보인다');
  assert.ok(er.querySelector('button.vt-rg-more'));
});

test('입력 대기 먼저 — 대기 세션이 있는 워크트리 가지가 메인 가지보다 위로', async () => {
  const m = await mod();
  const rows = [
    row({ name: 'main', created: 9, home: home('farshell', '/r/f', 'P'), context: ctx('/r/f', false, '/r/f') }),
    row({ name: 'wt', created: 1, status: 'waiting', branch: 'fix/x', home: home('farshell', '/r/f', 'P'), context: ctx('/r/f-wt', true, '/r/f') }),
  ];
  const off = m.buildRepoTree({ rows });
  assert.strictEqual(off[0].lanes[0].worktree, null, '끄면 메인 가지가 먼저');
  const on = m.buildRepoTree({ rows, sort: { repos: 'registered', sessions: 'created', waitingFirst: true } });
  assert.strictEqual(on[0].lanes[0].worktree.branch, 'fix/x');
});

test('질문이 온(waiting) 세션이 저장소 묶음에 남으면 그 저장소는 「세션 있는 저장소」로 제자리다 — 개입 필요에 올라가도 사라지지 않는다', async () => {
  const m = await mod();
  const projects = [
    { id: 'A', name: 'acme', path: '/r/acme', kind: 'git', registered: 1 },        // 세션 없음, 이름순으로는 먼저
    { id: 'B', name: 'farshell', path: '/r/farshell', kind: 'git', registered: 2 },
  ];
  const waitingRow = row({ name: 'w', status: 'waiting', home: home('farshell', '/r/farshell', 'B'), context: ctx('/r/farshell', false, '/r/farshell') });
  // 예전 동작(2.13.1까지): 묶음에서 질문 온 세션을 빼면 farshell이 세션 없는 저장소가 되어 acme 뒤로 밀린다.
  const without = m.buildRepoTree({ rows: [], projects });
  assert.deepStrictEqual(plain(without.map((g) => g.name)), ['acme', 'farshell']);
  // 지금: 묶음에 그대로 두면 세션 있는 저장소가 먼저고, 머리에 「질문 있음」 표시가 켜진다.
  const kept = m.buildRepoTree({ rows: [waitingRow], projects });
  assert.deepStrictEqual(plain(kept.map((g) => g.name)), ['farshell', 'acme']);
  assert.strictEqual(kept[0].attention, true);
  assert.deepStrictEqual(names(kept[0].lanes[0].sessions.map((s) => s.row)), ['w']);
});

test('저장소 머리의 입력 대기 수 — 하위 세션까지 세고, 접은 머리에서만 칩으로 보인다', async () => {
  const m = await mod();
  const projects = [{ id: 'B', name: 'farshell', path: '/r/farshell', kind: 'git', registered: 1 }];
  const mk = (name, status) => row({ name, status, home: home('farshell', '/r/farshell', 'B'), context: ctx('/r/farshell', false, '/r/farshell') });
  const tree = m.buildRepoTree({ rows: [mk('a', 'waiting'), mk('b', 'working'), mk('c', 'idle')], projects });
  assert.strictEqual(tree[0].count, 3);
  assert.strictEqual(tree[0].waiting, 1);
  const none = m.buildRepoTree({ rows: [mk('a', 'working')], projects });
  assert.strictEqual(none[0].waiting, 0);
});

// 2026-12 — 세션 밑 내부 서브에이전트 묶음이 가지선과 어긋나던 문제(묶음이 x=19 1px로 따로 긋고, 지나가는 줄기를 끊었다).
const subs = (n) => ({ parent_id: 'p', items: Array.from({ length: n }, (_, i) => ({ id: `a${i}000000`, label: `agent-${i}`, state: 'working', started_at: i })) });
test('afterLines — 묶음을 지나는 줄기·가지는 아래로 더 있을 때만, 워크트리 가지는 바깥 줄기도', async () => {
  const m = await mod();
  assert.strictEqual(m.afterLines(1, { more: false, below: false }), '');
  assert.match(m.afterLines(1, { more: false, below: true }), /x1="21"[^>]*y2="100%"/);
  assert.strictEqual(m.afterLines(2, { more: false, below: false }), '');
  const l2 = m.afterLines(2, { more: true, below: true });
  assert.match(l2, /x1="21"[^>]*y2="100%"/);
  assert.match(l2, /x1="35"[^>]*y2="100%"/);
});

test('서브에이전트 묶음 — 가지 그래프의 칸으로 감싸고 갈래 x를 넘기며, 마디 아래 선과 지나가는 선을 잇는다', async () => {
  const m = await mod();
  const root = m.document.createElement('div');
  m.document.body.appendChild(root);
  const group = {
    key: 'P', name: 'farshell', repository: true, root: '/r/farshell', mainBranch: 'dev', count: 3, attention: false, lastActivity: 0,
    lanes: [
      { worktree: null, sessions: [{ row: row({ name: 'a', tmuxName: 'a', subagents: subs(2) }), kids: [] }, { row: row({ name: 'b', tmuxName: 'b', subagents: subs(1) }), kids: [] }] },
      { worktree: { key: '/r/wt', name: 'wt', branch: 'fix/x' }, sessions: [{ row: row({ name: 'c', tmuxName: 'c', subagents: subs(1) }), kids: [] }] },
    ],
    endedCount: 0,
  };
  m.mountRepoBranch(root, group, { natives: true });
  const afters = [...root.querySelectorAll('.vt-rg-after')];
  assert.strictEqual(afters.length, 3);
  assert.deepStrictEqual(afters.map((a) => a.style.getPropertyValue('--vt-rg-x')), ['21px', '21px', '35px']);
  for (const a of afters) assert.ok(a.querySelector('.vt-native-children'), '묶음 안에 서브에이전트 목록');
  const nodes = [...root.querySelectorAll('.vt-rg-node')];
  const lines = (el) => el.querySelector('.vt-rg-ln').innerHTML;
  // a: 아래에 b가 있어 줄기가 묶음을 지난다. b: 메인 가지 끝이지만 워크트리 가지가 더 있어 줄기가 이어진다.
  assert.match(lines(afters[0]), /x1="21"[^>]*y2="100%"/);
  assert.match(lines(afters[1]), /x1="21"[^>]*y2="100%"/);
  // c: 저장소 맨 끝 — 묶음을 지나는 선은 없지만, 마디 아래로는 서브에이전트 갈래까지 선이 이어진다.
  assert.strictEqual(lines(afters[2]), '');
  assert.match(lines(nodes[2]), /x1="35" y1="22"[^>]*y2="100%"/);
  // 서브에이전트가 없는 세션은 감싸지 않는다(빈 칸이 생기지 않게).
  const root2 = m.document.createElement('div');
  m.document.body.appendChild(root2);
  m.mountRepoBranch(root2, { ...group, lanes: [{ worktree: null, sessions: [{ row: row({ name: 'd', tmuxName: 'd' }), kids: [] }] }] }, { natives: true });
  assert.strictEqual(root2.querySelectorAll('.vt-rg-after').length, 0);
  assert.ok(!lines(root2.querySelector('.vt-rg-node')).includes('100%'));
});


test('Claude와 Codex 기본 관리 워크트리는 같은 저장소의 아래 가지로 묶인다', async () => {
  const m = await mod();
  const repo = '/r/sample';
  const paths = ['/r/sample/.claude/worktrees/change', '/home/alice/.codex/worktrees/abcd/sample'];
  const tree = m.buildRepoTree({ rows: paths.map((path, i) => row({ name: ['claude', 'codex'][i],
    home: home('sample', repo), context: ctx(path, true, repo), branch: i ? null : 'worktree-change' })) });
  assert.strictEqual(tree.length, 1);
  assert.strictEqual(tree[0].lanes.length, 2);
  assert.deepStrictEqual(new Set(tree[0].lanes.map((l) => l.worktree.key)), new Set(paths));
  assert.ok(tree[0].lanes.every((l) => l.sessions.length === 1));
});
