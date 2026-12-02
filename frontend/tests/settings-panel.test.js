// S4 — 설정 화면. 스키마에서 그리는지(항목 하드코딩 금지), 변경이 즉시
// 스토어로 가는지, 키맵 재바인딩·충돌 표시가 실제로 동작하는지를 본다.
const { test, after } = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { createDomEnv } = require('./helpers/dom-env');
const { importFresh } = require('./helpers/vm-esm');

const INDEX_HTML = fs.readFileSync(path.join(__dirname, '../index.html'), 'utf8')
  .replace(/<script(?![^>]*\bsrc=)[^>]*>[\s\S]*?<\/script>/g, '');

const SETTINGS_PANEL_JS = path.join(__dirname, '../js/panels/settings.js');
const SETTINGS_JS = path.join(__dirname, '../js/core/settings.js');
const KEYMAP_JS = path.join(__dirname, '../js/core/keymap.js');
const TOAST_JS = path.join(__dirname, '../js/ui/toast.js');

const _doms = [];
after(() => { for (const d of _doms) { try { d.window.close(); } catch (_) {} } });

async function build({ hooks = { ok: true, events: { PreToolUse: 'ok', PostToolUse: 'ok', Stop: 'ok' } }, fetchExtra, compact = false, platform } = {}) {
  const env = createDomEnv(INDEX_HTML);
  _doms.push(env.dom);
  const { window } = env;
  // jsdom의 UA는 `(${process.platform})`을 담는다 — 기본 platform(빈 문자열)일 때 /Win/이 맥의 "darwin"에도
  // 걸려 OS 판정이 호스트마다 달라진다. OS에 기대는 시험은 platform을 명시해 고정한다.
  if (platform) Object.defineProperty(window.navigator, 'platform', { value: platform, configurable: true });
  window.API_BASE = '';
  window._tokenQuery = '';
  window.fitAndResize = () => {};
  const puts = [];
  const posts = [];
  window.fetch = (url, opts) => {
    const u = String(url);
    if (opts && opts.method === 'PUT') {
      puts.push(JSON.parse(opts.body));
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ ok: true }) });
    }
    if (opts && opts.method === 'POST') posts.push(u);
    if (u.includes('/api/hooks/status')) return Promise.resolve({ ok: true, json: () => Promise.resolve(hooks) });
    if (fetchExtra) {
      const r = fetchExtra(u, opts);
      if (r) return r;
    }
    return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
  };
  window.matchMedia = (q) => ({ matches: compact && /max-width:\s*719px/.test(q), addEventListener() {}, removeEventListener() {} });
  const cache = new Map();
  await importFresh(TOAST_JS, env.context, cache);
  const S = await importFresh(SETTINGS_JS, env.context, cache);
  const K = await importFresh(KEYMAP_JS, env.context, cache);
  const P = await importFresh(SETTINGS_PANEL_JS, env.context, cache);
  return { window, document: window.document, S, K, P, puts, posts };
}

const flush = () => new Promise((r) => setImmediate(r));

function sectionButton(document, label) {
  return Array.from(document.querySelectorAll('.vt-set-navitem')).find((b) => b.textContent === label);
}
function rowByLabel(document, label) {
  return Array.from(document.querySelectorAll('.vt-set-row'))
    .find((r) => r.querySelector('.vt-set-label')?.firstChild.textContent === label);
}

test('열기 — 섹션 목록과 첫 섹션이 그려진다', async () => {
  const { document, P } = await build();
  P.showSettings();
  assert.ok(document.getElementById('vt-settings'), '패널이 열려야 한다');
  assert.deepEqual(
    Array.from(document.querySelectorAll('.vt-set-navitem')).map((b) => b.textContent),
    ['터미널', '음성 및 알림', '에이전트', '에이전트 계정', '키맵', '모양', '상태 막대 · 활동 막대', '대화 보관', '권한', '계정 및 보안', '업데이트', '정보 및 진단'],
  );
  assert.ok(rowByLabel(document, '글자 크기'), '첫 섹션(터미널)이 그려져야 한다');
});

test('토글 — 다시 부르면 닫힌다', async () => {
  const { document, P } = await build();
  P.showSettings();
  P.showSettings();
  assert.strictEqual(document.getElementById('vt-settings'), null);
});

test('컨트롤은 스키마에서 그린다 — 커서 모양 옵션이 스키마 values와 같다', async () => {
  const { document, P, S } = await build();
  P.showSettings();
  // 선택지 3개 이하 + 짧은 글자 = 세그먼트(role=radiogroup). 값 목록은 그대로 스키마에서 온다.
  const seg = rowByLabel(document, '커서 모양').querySelector('[role="radiogroup"]');
  assert.deepEqual(
    Array.from(seg.querySelectorAll('[role="radio"]')).map((o) => o.dataset.value),
    S.SCHEMA['terminal.cursorStyle'].values,
  );
});

test('range 컨트롤의 min/max도 스키마에서 온다', async () => {
  const { document, P, S } = await build();
  P.showSettings();
  const input = rowByLabel(document, '글자 크기').querySelector('input[type="range"]');
  assert.strictEqual(Number(input.min), S.SCHEMA['terminal.fontSize'].min);
  assert.strictEqual(Number(input.max), S.SCHEMA['terminal.fontSize'].max);
});

test('접근성 — 행 라벨과 도움말이 주 컨트롤에 연결된다', async () => {
  const { document, P } = await build();
  P.showSettings();
  const sliderRow = rowByLabel(document, '글자 크기');
  const slider = sliderRow.querySelector('input[type="range"]');
  assert.strictEqual(slider.getAttribute('aria-labelledby'), sliderRow.querySelector('.vt-set-label').id);
  assert.strictEqual(slider.getAttribute('aria-valuetext'), '14px');
  const selectRow = rowByLabel(document, '스크린 리더 모드');
  const select = selectRow.querySelector('select');
  assert.strictEqual(select.getAttribute('aria-labelledby'), selectRow.querySelector('.vt-set-label').id);
  assert.strictEqual(select.getAttribute('aria-describedby'), selectRow.querySelector('.vt-set-help').id);
});

test('설정 범위 — device/global이 행에서 글자로 구분된다', async () => {
  const { document, P } = await build({ platform: 'Win32' });
  P.showSettings();
  assert.strictEqual(rowByLabel(document, '글자 크기').querySelector('.vt-set-scope').textContent, 'Windows');
  assert.strictEqual(rowByLabel(document, '커서 모양').querySelector('.vt-set-scope').textContent, '모든 기기');
});

test('기본값과 다른 설정은 행에서 바로 되돌릴 수 있다', async () => {
  const { document, P, S } = await build();
  S.set('terminal.cursorBlink', false);
  P.showSettings();
  const row = rowByLabel(document, '커서 깜빡임');
  const reset = row.querySelector('.vt-set-default');
  assert.strictEqual(reset.hidden, false);
  reset.click();
  assert.strictEqual(S.get('terminal.cursorBlink'), true);
  assert.strictEqual(row.querySelector('[role="switch"]').getAttribute('aria-checked'), 'true');
  assert.strictEqual(reset.hidden, true);
});

test('스크롤백은 자주 쓰는 값으로 한 번에 바꿀 수 있다', async () => {
  const { document, P, S } = await build();
  P.showSettings();
  const row = rowByLabel(document, '스크롤백 줄 수');
  const preset = Array.from(row.querySelectorAll('.vt-range-presets button')).find((b) => b.textContent === '5,000줄');
  preset.click();
  assert.strictEqual(S.get('terminal.scrollback'), 5000);
  assert.strictEqual(row.querySelector('.vt-range-number').value, '5000');
});

test('검색 결과에서 원하는 설정이 있는 섹션으로 이동한다', async () => {
  const { document, P } = await build();
  P.showSettings();
  const search = document.querySelector('.vt-set-search-input');
  search.value = '로그아웃';
  search.dispatchEvent(new document.defaultView.Event('input', { bubbles: true }));
  const result = document.querySelector('.vt-set-search-result');
  assert.match(result.textContent, /로그아웃.*계정 및 보안/);
  result.click();
  await flush();
  assert.strictEqual(document.querySelector('.vt-set-title').textContent, '계정 및 보안');
});

test('MCP는 설정 목록과 설정 검색에 나타나지 않는다', async () => {
  const { document, P } = await build();
  P.showSettings();
  assert.strictEqual(sectionButton(document, 'MCP'), undefined);
  const search = document.querySelector('.vt-set-search-input');
  search.value = 'MCP';
  search.dispatchEvent(new document.defaultView.Event('input', { bubbles: true }));
  assert.strictEqual(document.querySelector('.vt-set-search-result'), null);
});

test('검색은 사용자가 흔히 쓰는 동의어도 찾고 해당 행으로 포커스를 옮긴다', async () => {
  const { document, P } = await build();
  P.showSettings();
  const search = document.querySelector('.vt-set-search-input');
  search.value = '폰트';
  search.dispatchEvent(new document.defaultView.Event('input', { bubbles: true }));
  document.querySelector('.vt-set-search-result').click();
  await flush();
  assert.strictEqual(document.activeElement, rowByLabel(document, '글자 크기').querySelector('.vt-set-label'));
});

test('compact — 더보기 첫 화면에 도구와 설정 진입점이 나온다 (상태 막대는 HUD가 없어 뺀다)', async () => {
  const { document, P } = await build({ compact: true });
  P.showSettings();
  const links = Array.from(document.querySelectorAll('.vt-set-mobile-link strong')).map((e) => e.textContent);
  assert.deepEqual(links, ['파일', '포트', '사용량', '기록', '터미널', '음성 및 알림', '에이전트', '에이전트 계정', '키맵', '모양', '대화 보관', '권한', '계정 및 보안', '업데이트', '정보 및 진단']);
  assert.strictEqual(document.querySelector('.vt-set-nav'), null, 'compact 첫 화면은 숨은 가로 탭을 만들지 않는다');
});

test('compact — 상세에서 돌아오면 검색 입력으로 포커스가 복귀한다', async () => {
  const { document, P } = await build({ compact: true });
  P.showSettings();
  Array.from(document.querySelectorAll('.vt-set-mobile-link strong')).find((e) => e.textContent === '터미널').closest('button').click();
  document.querySelector('.vt-set-back').click();
  await flush();
  assert.strictEqual(document.activeElement, document.querySelector('.vt-set-search-input'));
});

// 2.1.6 — 불리언 컨트롤이 네이티브 체크박스에서 [ON][OFF] 세그먼트
// (button[role=switch])로 바뀌었다. 검사하는 것은 그대로다: 누르면 스토어에
// 즉시 반영되고 서버로 나간다. aria-checked까지 보는 이유는, 이 토글이 상태를
// **글자와 aria 둘 다로** 말하기로 한 컴포넌트이기 때문이다 — 하나만 바뀌면
// 눈으로는 켜졌는데 스크린리더는 꺼졌다고 읽는다.
test('불리언 토글 변경 → 스토어에 즉시 반영되고 서버로 나간다', async () => {
  const { document, P, S, puts } = await build();
  P.showSettings();
  sectionButton(document, '터미널').click();
  const tg = rowByLabel(document, '앱에 마우스 이벤트 전달').querySelector('.vt-switch');
  assert.strictEqual(tg.getAttribute('role'), 'switch');
  assert.strictEqual(tg.getAttribute('aria-checked'), 'true');
  tg.click();
  await flush();
  assert.strictEqual(tg.getAttribute('aria-checked'), 'false');
  assert.strictEqual(S.get('mouse.forwardToApp'), false);
  assert.strictEqual(puts.at(-1).settings['mouse.forwardToApp'], false);
});

test('접근성 — screenReaderMode가 UI에 노출된다(S4 이전엔 콘솔로만 가능했다)', async () => {
  const { document, P } = await build();
  P.showSettings();
  sectionButton(document, '터미널').click();
  const row = rowByLabel(document, '스크린 리더 모드');
  assert.ok(row, '항목이 있어야 한다');
  assert.match(row.querySelector('.vt-set-help').textContent, /새로 여는 탭부터/,
    '런타임에 못 바꾸는 항목은 그 사실을 함께 보여준다');
});

test('키맵 — 현재 바인딩과 passthrough 체크가 그려진다', async () => {
  const { document, P } = await build();
  P.showSettings();
  sectionButton(document, '키맵').click();
  const row = rowByLabel(document, '스크롤백 검색');
  assert.ok(row.querySelector('.vt-set-combo').textContent.length > 0);
  assert.strictEqual(row.querySelector('.vt-set-pt').value, 'app');
});

test('키맵 — 기본 붙여넣기는 브라우저 이벤트를 쓰므로 터미널 전달 토글을 숨긴다', async () => {
  const { document, P } = await build();
  P.showSettings();
  sectionButton(document, '키맵').click();
  const row = rowByLabel(document, '붙여넣기');
  assert.strictEqual(row.querySelector('.vt-set-pt'), null);
  assert.match(row.querySelector('.vt-set-help').textContent, /브라우저 붙여넣기를 우선/);
});

test('키맵 — passthrough 체크가 레지스트리에 반영된다', async () => {
  const { document, P, K } = await build();
  P.showSettings();
  sectionButton(document, '키맵').click();
  // N40/N46 — `search`는 이제 「스크롤백 검색」. 인페인 검색바는 `searchInPane`
  // (라벨 「터미널 내 검색」)로 내려갔다. 이 테스트 환경은 navigator.platform이
  // 비어 있어 비-mac 기본값(search=Ctrl+Shift+F)이 적용된다.
  const box = rowByLabel(document, '스크롤백 검색').querySelector('.vt-set-pt');
  box.value = 'app-and-terminal';
  box.dispatchEvent(new document.defaultView.Event('change', { bubbles: true }));
  await flush();
  assert.strictEqual(K.list().find((b) => b.id === 'search').passthrough, true);
});

test('키맵 — 재바인딩: 버튼을 누르고 조합을 입력하면 저장된다', async () => {
  const { document, window, P, K } = await build();
  P.showSettings();
  sectionButton(document, '키맵').click();
  const btn = rowByLabel(document, '스크롤백 검색').querySelector('.vt-set-combo');
  btn.click();
  assert.ok(btn.classList.contains('recording'), '녹화 상태가 보여야 한다');
  // 비어 있는 조합으로 고른다 — Ctrl+Shift+G는 이제 비-mac의 「파일 내용 검색」 기본값이라 겹침으로 거절된다.
  document.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'y', ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true }));
  await flush();
  assert.strictEqual(K.normalize(K.list().find((b) => b.id === 'search').combo), 'mod+shift+y');
});

test('키맵 — 수식키만 누르면 확정되지 않는다', async () => {
  const { document, window, P, K } = await build();
  P.showSettings();
  sectionButton(document, '키맵').click();
  const btn = rowByLabel(document, '스크롤백 검색').querySelector('.vt-set-combo');
  btn.click();
  document.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Shift', shiftKey: true, bubbles: true, cancelable: true }));
  await flush();
  assert.ok(btn.classList.contains('recording'), '아직 기다려야 한다');
  assert.strictEqual(K.normalize(K.list().find((b) => b.id === 'search').combo), 'mod+shift+f');
});

test('키맵 — Escape로 재바인딩을 취소한다', async () => {
  const { document, window, P, K } = await build();
  P.showSettings();
  sectionButton(document, '키맵').click();
  rowByLabel(document, '스크롤백 검색').querySelector('.vt-set-combo').click();
  document.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
  await flush();
  assert.strictEqual(K.normalize(K.list().find((b) => b.id === 'search').combo), 'mod+shift+f');
});

test('키맵 — 충돌하면 행에 표시하고 이유를 적는다', async () => {
  const { document, P, K } = await build();
  // 비-mac 기본값 기준 — search의 현재 조합을 그대로 palette에 걸어 충돌을 만든다.
  await K.setBinding('palette', 'Mod+Shift+F');
  P.showSettings();
  sectionButton(document, '키맵').click();
  const row = rowByLabel(document, '스크롤백 검색');
  assert.ok(row.classList.contains('conflict'));
  assert.match(row.querySelector('.vt-set-help').textContent, /충돌/);
});

test('정보 — 훅이 전부 등록돼 있으면 그대로 보여준다', async () => {
  const { document, P } = await build();
  P.showSettings();
  sectionButton(document, '정보 및 진단').click();
  await flush();
  const block = document.querySelectorAll('.vt-set-about')[0];
  const rows = Array.from(block.querySelectorAll('.vt-set-hookrow')).map((r) => `${r.querySelector('.vt-set-hkev').textContent} — ${r.querySelector('.vt-set-hkst').textContent}`);
  assert.deepEqual(rows, ['PreToolUse — 등록됨', 'PostToolUse — 등록됨', 'Stop — 등록됨']);
});

test('정보 — Claude Code와 Codex 훅을 도구별로 모두 보여준다', async () => {
  const hooks = {
    ok: false,
    events: { PreToolUse: 'ok', PostToolUse: 'ok', Stop: 'ok' },
    tools: {
      claude: {
        ok: true,
        events: { PreToolUse: 'ok', PostToolUse: 'ok', Stop: 'ok' },
      },
      codex: {
        ok: false,
        events: {
          PreToolUse: 'ok', PermissionRequest: 'add', PostToolUse: 'ok',
          UserPromptSubmit: 'ok', Stop: 'ok', SessionEnd: 'ok',
        },
      },
    },
  };
  const { document, P } = await build({ hooks });
  P.showSettings();
  sectionButton(document, '정보 및 진단').click();
  await flush();
  const block = document.querySelectorAll('.vt-set-about')[0];
  const titles = Array.from(block.querySelectorAll('.vt-set-hksum b')).map((r) => r.textContent);
  assert.deepEqual(titles, ['Claude Code', 'Codex']);
  const line = (ev) => Array.from(block.querySelectorAll('.vt-set-hookrow')).find((r) => r.querySelector('.vt-set-hkev').textContent === ev);
  assert.match(line('PermissionRequest').textContent, /미등록/);
  assert.strictEqual(line('PermissionRequest').dataset.state, 'add', '문제 행만 호박색(add)');
  assert.match(line('SessionEnd').textContent, /등록됨/);
  assert.strictEqual(line('SessionEnd').dataset.state, 'ok');
  assert.match(block.textContent, /fsh hooks install/);
  assert.match(block.querySelector('.vt-set-hkcount').textContent, /3 \/ 3 등록됨/);
  assert.ok(block.querySelector('.vt-set-code-copy'), '명령 복사 버튼');
});

test('정보 — 서버 점검 결과(health)의 이유와 마지막 확인 시각을 보여준다', async () => {
  const hooks = {
    ok: false,
    events: { PreToolUse: 'ok', Stop: 'add' },
    tools: {
      claude: { ok: false, events: { PreToolUse: 'ok', Stop: 'add' } },
      codex: { ok: false, events: { PreToolUse: 'update' } },
    },
    health: {
      claude: { state: 'missing', missing: ['Stop'], mismatch: [], transient: false },
      codex: { state: 'mismatch', missing: [], mismatch: ['PreToolUse'], transient: true },
    },
    checkedAt: 1760000000,
    monitor: true,
  };
  const { document, P } = await build({ hooks });
  P.showSettings();
  sectionButton(document, '정보 및 진단').click();
  await flush();
  const block = document.querySelectorAll('.vt-set-about')[0];
  const why = Array.from(block.querySelectorAll('.vt-set-hookwhy')).map((r) => r.textContent);
  assert.match(why[0], /빠진 훅: Stop/);
  assert.match(why[1], /다른 경로로 등록된 훅: PreToolUse.*runtime-\*/);
  assert.match(block.querySelector('.vt-set-hookchecked').textContent, /서버가 .* 마지막으로 확인했습니다/);
  assert.match(block.textContent, /fsh hooks install/);
});

// U1 회귀 — clauth가 schema 2로 올라가자 사용량이 통째로, 아무 말 없이 꺼졌다.
// 게이팅상 탭도 칩도 사라지므로 「정보」가 유일하게 이유를 볼 수 있는 곳이다.
function capsFetch(usage) {
  return (u) => (u.includes('/api/capabilities')
    ? Promise.resolve({ ok: true, json: () => Promise.resolve({ usage }) })
    : null);
}

test('정보 — 사용량 소스가 켜져 있으면 프로필 수까지 보여준다', async () => {
  const { document, P } = await build({
    fetchExtra: capsFetch({ available: true, provider: 'clauth', profiles: 2 }),
  });
  P.showSettings();
  sectionButton(document, '정보 및 진단').click();
  await flush();
  const block = Array.from(document.querySelectorAll('.vt-set-about')).at(-1);
  assert.match(block.textContent, /clauth.*사용 중 \(프로필 2개\)/);
  assert.strictEqual(block.querySelector('.vt-set-help'), null, '켜져 있으면 안내가 없어야 한다');
});

test('정보 — 모르는 피드 schema면 본 값과 지원 범위를 적는다', async () => {
  const { document, P } = await build({
    fetchExtra: capsFetch({
      available: false, provider: 'clauth', reason: 'schema',
      schema_seen: 3, schema_supported: [1, 2],
    }),
  });
  P.showSettings();
  sectionButton(document, '정보 및 진단').click();
  await flush();
  const help = Array.from(document.querySelectorAll('.vt-set-about .vt-set-help')).at(-1);
  assert.match(help.textContent, /스키마 3/);
  assert.match(help.textContent, /1, 2/);
});

test('정보 — 훅이 빠져 있으면 해결 방법을 함께 안내한다', async () => {
  const { document, P } = await build({ hooks: { ok: false, events: { PreToolUse: 'add', PostToolUse: 'add', Stop: 'update' } } });
  P.showSettings();
  sectionButton(document, '정보 및 진단').click();
  await flush();
  assert.match(document.querySelector('.vt-set-about').textContent, /fsh hooks install/);
});

test('정보 — 훅 상태 조회가 실패해도 패널이 죽지 않는다', async () => {
  const env = createDomEnv(INDEX_HTML);
  _doms.push(env.dom);
  env.window.API_BASE = '';
  env.window._tokenQuery = '';
  env.window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
  env.window.fetch = (url, opts) => (opts && opts.method === 'PUT'
    ? Promise.resolve({ ok: true, json: () => Promise.resolve({}) })
    : Promise.reject(new Error('offline')));
  const cache = new Map();
  await importFresh(TOAST_JS, env.context, cache);
  await importFresh(SETTINGS_JS, env.context, cache);
  await importFresh(KEYMAP_JS, env.context, cache);
  const P = await importFresh(SETTINGS_PANEL_JS, env.context, cache);
  P.showSettings();
  sectionButton(env.window.document, '정보 및 진단').click();
  await flush();
  assert.match(env.window.document.querySelector('.vt-set-about').textContent, /확인할 수 없습니다/);
});

// N42(60-settings-palette.md §7) — 설정 → 음성 탭: 알림·음성 진단 5항목.
test('음성 — 유지한 기능이 그려진다', async () => {
  const { document, P } = await build();
  P.showSettings();
  sectionButton(document, '음성 및 알림').click();
  for (const label of ['웹 푸시', '모델 상태']) {
    assert.ok(rowByLabel(document, label), `${label} 행이 있어야 한다`);
  }
});

test('음성 — 웹 푸시 상태가 /api/push/status에서 채워진다', async () => {
  const { document, P } = await build({
    fetchExtra: (u) => (u.includes('/api/push/status')
      ? Promise.resolve({ ok: true, json: () => Promise.resolve({ available: true, configured: true, subscriptions: 2 }) })
      : null),
  });
  P.showSettings();
  sectionButton(document, '음성 및 알림').click();
  await flush();
  const stat = rowByLabel(document, '웹 푸시').nextElementSibling;
  assert.match(stat.textContent, /구독 2대 · VAPID 확인됨/);
  assert.strictEqual(stat.dataset.state, 'ok', '정상은 조용한 회색 체크');
});

test('음성 — 웹 푸시 테스트 발송 버튼이 실호출 + 토스트를 낸다', async () => {
  const toasts = [];
  const { document, window, P } = await build({
    fetchExtra: (u) => (u.includes('/api/push/test')
      ? Promise.resolve({ ok: true, json: () => Promise.resolve({ ok: true, sent: 1 }) })
      : null),
  });
  window.showToast = (msg) => toasts.push(msg);
  P.showSettings();
  sectionButton(document, '음성 및 알림').click();
  // 2026-09-18 — 웹 푸시 행에 구독 켜기/끄기(#push-btn, 이식된 pushui.js
  // 버튼)가 테스트 발송 앞에 추가됐다. 라벨로 정확히 고른다.
  const btn = Array.from(rowByLabel(document, '웹 푸시').querySelectorAll('button'))
    .find((b) => b.textContent === '테스트 발송');
  assert.ok(btn, '테스트 발송 버튼을 찾아야 한다');
  btn.click();
  await flush();
  assert.ok(toasts.some((m) => /발송됨/.test(m)));
});

test('음성 — 구독 켜기/끄기 버튼(#push-btn)이 이식됐고 pushui.js 계약 id를 유지한다', async () => {
  // 2026-09-18 — 이 버튼은 legacy rail 플라이아웃(옛 레일 설정 패널, 9단계에 삭제) 안에만
  // 있다가, 그 플라이아웃을 열던 ⚙가 새 레일로 대체되며 화면에서 완전히
  // 도달 불가능해졌다. 이 섹션으로 이식한 게 유일한 복구 경로다.
  const { document, P } = await build({});
  P.showSettings();
  sectionButton(document, '음성 및 알림').click();
  const subBtn = rowByLabel(document, '웹 푸시').querySelector('#push-btn');
  assert.ok(subBtn, '#push-btn id가 유지돼야 한다(pushui.js가 getElementById로 찾는다)');
  assert.ok(subBtn.querySelector('#push-label'), '#push-label id가 유지돼야 한다');
});

test('음성 — 세션 미선택이면 안내하고 외부 알림을 TTS 테스트로 호출하지 않는다', async () => {
  const { document, P, posts } = await build();
  P.showSettings(); sectionButton(document, '음성 및 알림').click(); await flush();
  assert.match(document.getElementById('vt-set-body').textContent, /tmux 세션을 선택/);
  assert.ok(!posts.some((u) => u.includes('/api/notify/test')));
});

test('음성 — 모델 상태에 따라 적재/내리기 버튼이 토글된다', async () => {
  const { document, P } = await build({
    fetchExtra: (u) => (u.includes('/voice/stt/status')
      ? Promise.resolve({ ok: true, json: () => Promise.resolve({ available: true, loaded: true, engine: 'mlx_qwen3', model: 'm1', loaded_model: 'm1', rss_mb: 1200 }) })
      : null),
  });
  P.showSettings();
  sectionButton(document, '음성 및 알림').click();
  await flush();
  const row = rowByLabel(document, '모델 상태');
  assert.match(row.nextElementSibling.textContent, /메모리에 올라가 있음/);
  const [preload, unload] = row.querySelectorAll('button');
  assert.strictEqual(preload.disabled, true, '이미 적재돼 있으면 미리 적재는 비활성');
  assert.strictEqual(unload.disabled, false);
});

test('음성 — 서버 로컬 마이크 기능은 표시하지 않는다', async () => {
  const { document, P, posts } = await build();
  P.showSettings(); sectionButton(document, '음성 및 알림').click(); await flush();
  assert.strictEqual(rowByLabel(document, '맥에서 음성만 쓰기'), undefined);
  assert.ok(!posts.some((u) => u.includes('/voice/local/')));
});

test('음성 — 다른 탭으로 이동해도 죽지 않는다(clients.js 폴링 정리 경로)', async () => {
  const { document, P } = await build();
  P.showSettings();
  sectionButton(document, '음성 및 알림').click();
  sectionButton(document, '터미널').click();
  assert.ok(rowByLabel(document, '글자 크기'), '터미널 섹션으로 정상 전환돼야 한다');
});

test('음성 — 패널을 닫아도 죽지 않는다(onClose cleanup 경로)', async () => {
  const { document, P } = await build();
  P.showSettings();
  sectionButton(document, '음성 및 알림').click();
  P.showSettings();
  assert.strictEqual(document.getElementById('vt-settings'), null);
});

// N9/N45(80-multihost-agents.md §2) — 감지 커버리지 표.
const COVERAGE_ROWS = [
  { cli: 'claude', path: 'pty', patternLines: 24, states: ['waiting'], trust: 'mid' },
  { cli: 'codex', path: 'none', patternLines: 4, states: [], trust: 'low' },
];

test('에이전트 — 커버리지 표가 API 응답으로 그려진다', async () => {
  const { document, P } = await build({
    fetchExtra: (u) => (u.includes('/api/agents/coverage')
      ? Promise.resolve({ ok: true, json: () => Promise.resolve(COVERAGE_ROWS) })
      : null),
  });
  P.showSettings();
  sectionButton(document, '에이전트').click();
  await flush();
  const table = document.querySelector('.vt-set-covtable');
  assert.ok(table, '표가 그려져야 한다');
  const rows = Array.from(table.querySelectorAll('tbody tr'));
  assert.strictEqual(rows.length, 2);
  assert.strictEqual(rows[0].querySelector('.vt-set-covcli').firstChild.textContent, 'claude');
  assert.strictEqual(rows[0].querySelector('.vt-set-covtrust').dataset.trust, 'mid');
  assert.strictEqual(rows[1].querySelector('.vt-set-covtrust').dataset.trust, 'low');
});

test('에이전트 — "보통 이하" 경고 문장이 그대로 노출된다', async () => {
  const { document, P } = await build({
    fetchExtra: (u) => (u.includes('/api/agents/coverage')
      ? Promise.resolve({ ok: true, json: () => Promise.resolve(COVERAGE_ROWS) })
      : null),
  });
  P.showSettings();
  sectionButton(document, '에이전트').click();
  await flush();
  const texts = Array.from(document.querySelectorAll('.vt-set-note')).map((e) => e.textContent);
  assert.ok(texts.some((t) => t.startsWith('정확도가 「보통」 이하면 사이드바에서 입력 대기를 놓칠 수 있습니다.')));
  // N9 — 훅이 없는 CLI에도 올라갈 길이 있다는 사실을 같은 자리에서 알려준다.
  assert.ok(texts.some((t) => t.includes('fsh pane report')));
});

test('에이전트 — 조회가 끝나기 전에는 본문을 숨기고 「불러오는 중」만 보이다가 한 번에 보여 준다', async () => {
  let release;
  const gate = new Promise((r) => { release = r; });
  const { document, P } = await build({
    fetchExtra: (u) => (u.includes('/api/agents/coverage')
      ? gate.then(() => ({ ok: true, json: () => Promise.resolve(COVERAGE_ROWS) }))
      : null),
  });
  P.showSettings();
  sectionButton(document, '에이전트').click();
  await flush();
  const content = document.querySelector('.vt-set-content');
  assert.ok(content.classList.contains('is-loading'), '기다리는 동안 is-loading');
  assert.ok(content.querySelector('.vt-set-loadnote'), '로드 중 표시');
  release();
  await flush(); await flush();
  assert.ok(!content.classList.contains('is-loading'));
  assert.ok(!content.querySelector('.vt-set-loadnote'));
  assert.ok(content.querySelector('.vt-set-covtable'));
});

test('에이전트 — API 실패 시 표 대신 안내 문구', async () => {
  const { document, P } = await build({
    fetchExtra: (u) => (u.includes('/api/agents/coverage')
      ? Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({}) })
      : null),
  });
  P.showSettings();
  sectionButton(document, '에이전트').click();
  await flush();
  assert.ok(!document.querySelector('.vt-set-covtable'));
});


// ── 「보안」(60 §2) — 비밀번호 · OTP · 기기 · 승격 상태. 전부 읽기 전용.
const SEC_DEVICES = {
  devices: [
    { id: 'a1b2c3d4', label: 'iPhone', added_at: 1757000000, last_seen: 1757100000, current: true },
    { id: 'ff00aa11', label: 'MacBook', added_at: 1756000000, last_seen: 0, current: false },
  ],
};

function securityFetch({ status = {}, devices = SEC_DEVICES, elevation = {} } = {}) {
  return (u) => {
    if (u.includes('/api/auth/status')) return Promise.resolve({ ok: true, json: () => Promise.resolve(status) });
    if (u.includes('/api/auth/elevation')) return Promise.resolve({ ok: true, json: () => Promise.resolve(elevation) });
    if (u.includes('/api/devices')) return Promise.resolve({ ok: true, json: () => Promise.resolve(devices) });
    return null;
  };
}

async function openSecurity(opts) {
  const built = await build({ fetchExtra: securityFetch(opts) });
  built.P.showSettings();
  sectionButton(built.document, '계정 및 보안').click();
  await flush();
  await flush();
  return built;
}

const secStates = (document) => Array.from(document.querySelectorAll('.vt-set-secrow')).map((r) => [
  r.querySelector('.vt-set-label').firstChild.textContent,
  r.querySelector('.vt-set-secstate').textContent,
  r.querySelector('.vt-set-secstate').dataset.state,
]);

test('보안 — 비밀번호·OTP 미설정이면 CLI 명령을 안내한다', async () => {
  const { document } = await openSecurity({ status: { protected: false, password_set: false, otp_enabled: false } });
  const rows = secStates(document);
  assert.deepEqual(rows[0], ['웹 로그인 비밀번호', '설정 안 됨', 'off']);
  assert.deepEqual(rows[1], ['OTP (새 기기 등록 관문)', '비활성', 'off']);
  const helps = Array.from(document.querySelectorAll('.vt-set-help')).map((e) => e.textContent);
  assert.ok(helps.some((t) => t.includes('fsh password')));
  assert.ok(helps.some((t) => t.includes('fsh otp setup')));
});

test('보안 — 설정돼 있으면 활성 배지', async () => {
  const { document } = await openSecurity({ status: { protected: true, password_set: true, otp_enabled: true } });
  const rows = secStates(document);
  assert.deepEqual(rows[0].slice(1), ['설정됨', 'on']);
  assert.deepEqual(rows[1].slice(1), ['활성', 'on']);
});

test('보안 — 기기 목록과 "이 기기" 배지', async () => {
  const { document } = await openSecurity();
  const trs = Array.from(document.querySelectorAll('.vt-set-devtable tbody tr'));
  assert.strictEqual(trs.length, 2);
  assert.strictEqual(trs[0].dataset.current, '1');
  assert.ok(trs[0].querySelector('.vt-set-devme'), '현재 기기에 배지가 있어야 한다');
  assert.strictEqual(trs[1].querySelector('.vt-set-devme'), null);
  assert.strictEqual(trs[1].children[3].textContent, '기록 없음');
});

test('보안 — 기간 열: 임시·만료·영구를 구분하고, 접속 정보는 기기 셀 보조 줄에', async () => {
  const now = Math.floor(Date.now() / 1000);
  const { document } = await openSecurity({ devices: { devices: [
    { id: 'a1b2c3d4', label: 'Android', added_at: now - 60, last_seen: now, current: true,
      expires_at: now + 3 * 3600 + 30, expired: false, kind: 'temporary',
      os: 'Android 15', browser: 'Chrome 140', ip_last: '203.0.113.5', via: 'tunnel' },
    { id: 'ff00aa11', label: 'Windows', added_at: now - 9000, last_seen: now - 9000, current: false,
      expires_at: now - 100, expired: true, kind: 'temporary' },
    { id: '0011aabb', label: 'Mac', added_at: now - 86400, last_seen: now, current: false,
      expires_at: now + 10 * 86400 + 30, expired: false, kind: 'persistent' },
  ] } });
  const trs = Array.from(document.querySelectorAll('.vt-set-devtable tbody tr'));
  const life = trs.map((tr) => [tr.children[4].textContent, tr.children[4].dataset.state]);
  assert.deepEqual(life, [['임시 · 3시간 남음', 'temp'], ['만료됨', 'expired'], ['10일 남음', 'persistent']]);
  assert.strictEqual(trs[1].dataset.expired, '1');
  assert.strictEqual(trs[0].querySelector('.vt-set-devmeta').textContent,
    'Android 15 · Chrome 140 · 203.0.113.5 (터널)');
  assert.strictEqual(trs[2].querySelector('.vt-set-devmeta'), null, '정보가 없는 예전 기기는 보조 줄을 그리지 않는다');
  const helps = Array.from(document.querySelectorAll('.vt-set-help')).map((e) => e.textContent);
  assert.ok(helps.some((t) => t.includes('fsh device prune')), '만료 기기가 있으면 정리 명령을 안내한다');
});

test('보안 — 만료 기기가 없으면 정리 안내를 띄우지 않는다', async () => {
  const { document } = await openSecurity();
  const helps = Array.from(document.querySelectorAll('.vt-set-help')).map((e) => e.textContent);
  assert.ok(!helps.some((t) => t.includes('fsh device prune')));
});

test('보안 — 설정 변경 UI(입력·버튼)를 두지 않는다', async () => {
  const { document } = await openSecurity();
  const content = document.querySelector('.vt-set-content');
  assert.strictEqual(content.querySelector('input'), null);
  assert.strictEqual(content.querySelector('button'), null);
});

test('보안 — 중요한 작업의 비밀번호 재확인 안내가 나온다', async () => {
  const { document } = await openSecurity({ elevation: { elevated: false, elevated_until: 0, unused: true } });
  const row = Array.from(document.querySelectorAll('.vt-set-secrow'))
    .find((r) => r.querySelector('.vt-set-label').firstChild.textContent === '승격 세션');
  assert.ok(row);
  assert.strictEqual(row.querySelector('.vt-set-secstate').textContent, '승격 안 됨');
  assert.ok(row.querySelector('.vt-set-help').textContent.includes('자동 업데이트 설정 변경'));
});

test('보안 — 승격 중이면 남은 시간을 분으로 보여준다', async () => {
  const until = Math.floor(Date.now() / 1000) + 9 * 60;
  const { document } = await openSecurity({ elevation: { elevated: true, elevated_until: until } });
  const row = Array.from(document.querySelectorAll('.vt-set-secrow'))
    .find((r) => r.querySelector('.vt-set-label').firstChild.textContent === '승격 세션');
  assert.match(row.querySelector('.vt-set-secstate').textContent, /승격됨 · 9분 남음/);
});

test('보안 — API 실패 시 표 대신 안내 문구', async () => {
  const { document, P } = await build({
    fetchExtra: (u) => ((u.includes('/api/devices') || u.includes('/api/auth/'))
      ? Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({}) })
      : null),
  });
  P.showSettings();
  sectionButton(document, '계정 및 보안').click();
  await flush();
  await flush();
  assert.strictEqual(document.querySelector('.vt-set-devtable'), null);
  const helps = Array.from(document.querySelectorAll('.vt-set-help')).map((e) => e.textContent);
  assert.ok(helps.some((t) => t.includes('인증 상태를 확인할 수 없습니다')));
  assert.ok(helps.some((t) => t.includes('기기 목록을 확인할 수 없습니다')));
  assert.ok(helps.some((t) => t.includes('승격 상태를 확인할 수 없습니다')));
});

// ADR-43(2.3.0)으로 「스크롤백」 섹션의 영속화 토글(N13)이 통째로 없어졌다 —
// 여기 있던 테스트 3개(토글 왕복·디스크 사용량 표시·API 실패 안내)도 함께
// 지웠다. 줄 수 프리셋 테스트(132행 "스크롤백은 자주 쓰는 값…")는 별개
// 기능(xterm.js 버퍼)이라 그대로 남는다.

test('음성 — 음성 전용 모드 버튼(#voiceonly-btn)이 이식됐고 media-session.js 계약 id를 유지한다', async () => {
  // 2026-09-18 — legacy rail 플라이아웃 도달 불가 사고로 이 섹션에 옮긴 것.
  const { document, P } = await build({});
  P.showSettings();
  sectionButton(document, '음성 및 알림').click();
  const btn = rowByLabel(document, '음성 전용 모드').querySelector('#voiceonly-btn');
  assert.ok(btn, '#voiceonly-btn id가 유지돼야 한다(toggleVoiceOnly가 getElementById로 찾는다)');
  assert.strictEqual(btn.textContent, '켜기');
});

test('모양 — 기본 스킨 9개가 #theme-row 칩으로 나온다', async () => {
  // 2026-09-18 — 이 칩들이 살던 legacy rail 플라이아웃이 통째로 도달
  // 불가능해진 사고를 고친 자리. 커맨드 팔레트(Palette.tsx)도 이제 DOM이
  // 아니라 theme.js의 vtSkins()를 직접 읽으므로, 이 섹션이 열려 있지 않아도
  // 팔레트의 "테마 · X" 목록은 별개로 살아있다(palette.test.js 참고).
  // 2026-09-24 — warp/linear/vercel 3개 추가(2.1 D6).
  const { document, P } = await build({});
  P.showSettings();
  sectionButton(document, '모양').click();
  const row = document.getElementById('theme-row');
  assert.ok(row, '#theme-row가 렌더돼야 한다');
  const chips = Array.from(row.querySelectorAll('.theme-chip'));
  assert.strictEqual(chips.length, 9);
  assert.deepStrictEqual(chips.map((c) => c.dataset.skin),
    ['farshell', 'macos', 'catppuccin', 'windows', 'vscode', 'notepad', 'warp', 'linear', 'vercel']);
  assert.ok(chips.find((c) => c.dataset.skin === 'farshell').classList.contains('sel'),
    '기본 스킨(farshell)이 선택 표시돼야 한다');
});


test('모양 — 자주 쓰는 설정을 먼저 두고 스킨은 마지막 공용 묶음으로 표시한다', async () => {
  // 2026-11-10 실기기 — 스킨 제목이 떠 있는 .vt-set-label 이라 머리 줄에 붙어 다른 섹션보다 위 여백이 좁았다.
  const { document, P } = await build({});
  P.showSettings();
  sectionButton(document, '모양').click();
  const content = document.querySelector('.vt-set-content');
  const first = content.querySelector('.vt-set-intro').nextElementSibling;
  assert.ok(first.classList.contains('vt-set-group'), `첫 묶음이 group() 이어야 한다: ${first.className}`);
  assert.strictEqual(first.querySelector('.vt-set-group-title').textContent, '언어');
  assert.ok(content.querySelector('.vt-set-group:last-child #theme-row'), '스킨은 마지막 묶음에 있다');
  assert.strictEqual(content.querySelectorAll(':scope > .vt-set-label').length, 0, '묶음 밖에 떠 있는 제목이 없다');
});

test('전용 숫자 스피너는 저장·슬라이더·기본값 복원과 동기화된다', async () => {
  const { document, P, S, window, puts } = await build();
  P.showSettings();
  const row = rowByLabel(document, '글자 크기');
  const spinner = row.querySelector('.vt-number-spinner');
  const number = spinner.querySelector('input');
  const slider = row.querySelector('input[type=range]');
  assert.strictEqual(spinner.querySelector('.up').getAttribute('aria-label'), '글자 크기 늘리기');
  spinner.querySelector('.up').click();
  await flush();
  assert.strictEqual(S.get('terminal.fontSize'), 15);
  assert.strictEqual(slider.value, '15');
  assert.strictEqual(number.value, '15');
  assert.strictEqual(puts.length, 1);
  slider.value = '28'; slider.dispatchEvent(new window.Event('input'));
  slider.dispatchEvent(new window.Event('change'));
  await flush();
  assert.strictEqual(number.value, '28');
  assert.ok(spinner.querySelector('.up').disabled);
  row.querySelector('.vt-set-default').click();
  await flush();
  assert.strictEqual(number.value, '14');
  assert.strictEqual(slider.value, '14');
  assert.ok(!spinner.querySelector('.up').disabled);
});

// ── 상태 막대(HUD) 구성 — 2026-10-23, 리디자인 2단계에서 메뉴바 → 상태 막대 ─────────────────────────────
// 규칙(parse/move/step)은 hud.test.js가 잠근다. 여기서는 화면이 그 규칙을 부르고 저장하는지만 본다.
// 에이전트 칩은 맨 왼쪽 고정(세대 3) — 「왼쪽」 맨 위에 손잡이·선택·버튼 없는 고정 행으로만 나온다.

const hudItem = (document, kind) => document.querySelector(`.vt-hudcfg-item[data-kind="${kind}"]`);
const hudZone = (document, zone) => Array.from(document.querySelectorAll(`.vt-hudcfg-zone[data-zone="${zone}"] .vt-hudcfg-item`))
  .map((li) => li.dataset.kind);
const layoutOf = (S) => JSON.parse(S.get('ui.hud.layout'));
const previewKinds = (document) => Array.from(document.querySelectorAll('.vt-hudcfg-preview .vt-hud-chip')).map((c) => c.dataset.chip);

// 「계정」 — 도구별 기본 계정 지정/해제와 목록(인증·사용률·리셋·출처). 데이터는 선택기 목록(/api/agent-profiles/read/picker) 그대로다.
const ACCOUNTS_PICKER = {
  profiles: [
    { id: 'a'.repeat(32), name: 'alice', tool: 'claude', purpose: 'work', auth: 'ok', selectable: true, reason: null, default: true,
      usage: { windows: [{ id: 'five_hour', label: '5h', pct: 80, resets_in_sec: 7200 }, { id: 'seven_day', label: 'weekly', pct: 20, resets_in_sec: 90000 }], checked_at: 1000, stale: false, source: 'statusline' } },
    { id: 'b'.repeat(32), name: 'work', tool: 'claude', purpose: 'work', auth: 'ok', selectable: true, reason: null, default: false, usage: null },
    { id: 'c'.repeat(32), name: 'personal', tool: 'codex', purpose: 'work', auth: 'ok', selectable: true, reason: null, default: false,
      usage: { windows: [{ id: 'primary', label: '5h', pct: 95, resets_in_sec: 60 }], checked_at: 1000, stale: false, source: 'app-server' } },
    { id: 'd'.repeat(32), name: 'blank', tool: 'claude', purpose: 'work', auth: 'missing', selectable: false, reason: 'not signed in here', default: false, usage: null },
  ],
  defaults: { claude: { id: 'a'.repeat(32), valid: true } },
};
function accountsFetch(picker = ACCOUNTS_PICKER) {
  const calls = [];
  const fetchExtra = (u, opts) => {
    if (u.includes('/api/agent-profiles/read/picker')) return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(picker) });
    if (u.includes('/api/agent-profiles/default')) { calls.push(JSON.parse(opts.body)); return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) }); }
    return null;
  };
  return { fetchExtra, calls };
}

test('계정 — 도구별로 묶어 기본 표시·인증·사용률·리셋·출처를 보이고, 쓸 수 없는 계정은 사유와 함께 지정만 막는다', async () => {
  const { fetchExtra } = accountsFetch();
  const { document, P } = await build({ fetchExtra });
  P.showSettings();
  sectionButton(document, '에이전트 계정').click();
  await flush(); await flush();
  const titles = Array.from(document.querySelectorAll('.vt-set-group-title')).map((h) => h.firstChild.textContent);
  assert.deepEqual(titles, ['Claude 기본 계정', 'Codex 기본 계정', '계정 추가']);
  const alice = rowByLabel(document, 'alice');
  assert.strictEqual(alice.dataset.default, 'true');
  assert.strictEqual(alice.querySelector('.vt-set-scope').textContent, '기본');
  assert.match(alice.textContent, /5시간 80% · .* 뒤 리셋 · 주간 20%/);
  assert.match(alice.textContent, /출처 statusline/);
  assert.strictEqual(alice.querySelector('.vt-set-help').dataset.tone, 'warn', '75%부터 주의 색(상태 막대 칩과 같은 기준)');
  assert.strictEqual(alice.querySelector('button').textContent, '해제');
  assert.strictEqual(rowByLabel(document, 'personal').querySelector('.vt-set-help').dataset.tone, 'err', '90%부터 경고 색');
  assert.strictEqual(rowByLabel(document, 'work').querySelector('button').textContent, '기본으로 지정');
  assert.match(rowByLabel(document, 'work').textContent, /사용량 알 수 없음/, '값이 없으면 지어내지 않는다');
  const blank = rowByLabel(document, 'blank');
  assert.strictEqual(blank.querySelector('button').disabled, true);
  assert.match(blank.textContent, /로그인 안 됨 · not signed in here/);
  assert.match(document.body.textContent, /본인 계정만 등록하세요/);
  assert.ok(Array.from(document.querySelectorAll('.vt-set-content button')).some((b) => b.textContent === '실행 프로필 관리 ›'));
});

test('계정 — 「기본으로 지정」·「해제」는 도구별 기본 계정 요청을 보낸다(세션 만들기 메뉴가 아니라 여기서)', async () => {
  const { fetchExtra, calls } = accountsFetch();
  const { document, P } = await build({ fetchExtra });
  P.showSettings();
  sectionButton(document, '에이전트 계정').click();
  await flush(); await flush();
  rowByLabel(document, 'work').querySelector('button').click();
  await flush(); await flush();
  assert.deepEqual(calls[0], { tool: 'claude', profile_id: 'b'.repeat(32) });
  rowByLabel(document, 'alice').querySelector('button').click();
  await flush(); await flush();
  assert.deepEqual(calls[1], { tool: 'claude', profile_id: null });
});

test('계정 — 등록된 계정이 없으면 안내만, 폰(compact)에서도 섹션이 목록에 있다', async () => {
  const { fetchExtra } = accountsFetch({ profiles: [], defaults: {} });
  const { document, P } = await build({ fetchExtra, compact: true });
  P.showSettings();
  Array.from(document.querySelectorAll('.vt-set-mobile-link strong')).find((e) => e.textContent === '에이전트 계정').closest('button').click();
  await flush(); await flush();
  assert.match(document.querySelector('.vt-set-content').textContent, /등록된 계정이 없습니다/);
  assert.strictEqual(document.querySelector('.vt-set-group-title').textContent, '계정 추가', '프로필 추가·로그인 링크는 계정이 없어도 있다');
});

test('상태 막대 — 기본 배치가 구역별 목록과 미리보기로 그려진다 (에이전트 고정, 서버는 사용 안 함)', async () => {
  const { document, P } = await build();
  P.showSettings();
  sectionButton(document, '상태 막대 · 활동 막대').click();
  assert.deepEqual(hudZone(document, 'left'), ['agents', 'e2e', 'safe-mode', 'screens']);
  assert.deepEqual(hudZone(document, 'right'), ['cpu', 'gpu', 'ram', 'net', 'account', 'usage', 'push', 'version', 'clock']);
  assert.deepEqual(hudZone(document, 'off'), ['server']);
  const pinned = hudItem(document, 'agents');
  assert.ok(pinned.classList.contains('pinned'));
  assert.strictEqual(pinned.querySelector('select'), null, '고정 칩은 구역을 바꿀 수 없다');
  assert.strictEqual(pinned.querySelectorAll('.vt-icon-btn').length, 0, '고정 칩은 순서 버튼이 없다');
  assert.strictEqual(pinned.draggable, false, '고정 칩은 끌 수 없다');
  assert.strictEqual(pinned.querySelector('.vt-hudcfg-pin').textContent, '고정');
  assert.strictEqual(previewKinds(document).length, 13, '미리보기는 켜진 칩만 그린다');
  assert.strictEqual(previewKinds(document)[0], 'agents', '미리보기도 에이전트가 맨 왼쪽');
  assert.strictEqual(document.querySelector('.vt-hudcfg-preview').getAttribute('aria-label'), '상태 막대 미리보기');
  assert.strictEqual(document.querySelector('.vt-hudcfg-foot .vt-btn').disabled, true, '기본이면 되돌릴 게 없다');
});

test('상태 막대 — 구역 선택을 바꾸면 저장되고 목록·미리보기가 즉시 바뀐다', async () => {
  const { document, P, S } = await build();
  P.showSettings();
  sectionButton(document, '상태 막대 · 활동 막대').click();
  const sel = hudItem(document, 'server').querySelector('select');
  sel.value = 'left';
  sel.dispatchEvent(new document.defaultView.Event('change', { bubbles: true }));
  assert.deepEqual(hudZone(document, 'left'), ['agents', 'e2e', 'safe-mode', 'screens', 'server']);
  assert.deepEqual(layoutOf(S).left, ['e2e', 'safe-mode', 'screens', 'server'], '저장값에는 고정 칩이 없다');
  assert.strictEqual(layoutOf(S).v, 4);
  assert.strictEqual(previewKinds(document).length, 14);
});

test('상태 막대 — 위/아래 버튼은 같은 구역 안에서 한 칸 옮기고 끝에서는 눌리지 않는다(고정 칩 위로는 못 간다)', async () => {
  const { document, P, S } = await build();
  P.showSettings();
  sectionButton(document, '상태 막대 · 활동 막대').click();
  const [up, down] = hudItem(document, 'safe-mode').querySelectorAll('.vt-icon-btn');
  assert.strictEqual(up.disabled, false);
  up.click();
  assert.deepEqual(hudZone(document, 'left'), ['agents', 'safe-mode', 'e2e', 'screens']);
  assert.deepEqual(layoutOf(S).left, ['safe-mode', 'e2e', 'screens']);
  const [firstUp] = hudItem(document, 'safe-mode').querySelectorAll('.vt-icon-btn');
  assert.strictEqual(firstUp.disabled, true, '고정 칩 바로 아래(배치의 맨 위)에서는 위로 버튼이 비활성');
  assert.ok(down);
  assert.strictEqual(hudItem(document, 'server').querySelectorAll('.vt-icon-btn').length, 0, '사용 안 함 칩에는 순서 버튼이 없다');
});

test('상태 막대 — 기본값으로 버튼은 저장값을 비우고 기본 배치로 돌린다', async () => {
  const { document, P, S } = await build();
  P.showSettings();
  sectionButton(document, '상태 막대 · 활동 막대').click();
  hudItem(document, 'cpu').querySelectorAll('.vt-icon-btn')[1].click();
  assert.notStrictEqual(S.get('ui.hud.layout'), '');
  const reset = document.querySelector('.vt-hudcfg-foot .vt-btn');
  assert.strictEqual(reset.disabled, false);
  reset.click();
  assert.strictEqual(S.get('ui.hud.layout'), '');
  assert.deepEqual(hudZone(document, 'right'), ['cpu', 'gpu', 'ram', 'net', 'account', 'usage', 'push', 'version', 'clock']);
});

test('상태 막대 — 옮길 수 있는 칩을 모두 꺼도 화면이 죽지 않고, 에이전트 칩만 남는다', async () => {
  const { document, P, S } = await build();
  P.showSettings();
  sectionButton(document, '상태 막대 · 활동 막대').click();
  S.set('ui.hud.layout', JSON.stringify({ v: 3, left: [], right: [] }));
  sectionButton(document, '모양').click();
  sectionButton(document, '상태 막대 · 활동 막대').click();
  assert.deepEqual(previewKinds(document), ['agents']);
  assert.deepEqual(hudZone(document, 'left'), ['agents']);
  assert.strictEqual(hudZone(document, 'off').length, 13);
  assert.ok(document.querySelector('.vt-hudcfg-zone[data-zone="right"] .vt-hudcfg-empty'), '빈 구역은 끌어 놓으라고 알린다');
});

test('상태 막대 — 배치는 이 기기에만 저장된다(device 스코프)', async () => {
  const { S } = await build();
  assert.strictEqual(S.scopeOf('ui.hud.layout'), 'device');
});

// ── 활동 막대 순서(시안 O05 오른쪽 칸) ─────────────────────────────────────────
// 규칙(parse/move/step/hidden)은 activity-layout.test.js가 잠근다. 여기서는 편집기가 그 규칙을 부르고 저장하는지,
// 같은 편집기가 오른쪽 칸(넓은 창)과 구역 아래(좁은 창) 두 자리에 그려지고 서로 맞는지만 본다.

const actItems = (root, group) => Array.from(root.querySelectorAll(`.vt-actcfg-list[data-group="${group}"] .vt-actcfg-item`))
  .map((li) => li.dataset.activity);
const sideEditor = (document) => document.querySelector('.vt-set-side-actcfg .vt-actcfg');
const inlineEditor = (document) => document.querySelector('.vt-hudcfg .vt-actcfg-inline');

test('활동 막대 순서 — 오른쪽 칸과 구역 아래에 같은 목록, 세션은 고정·숨김 단추 없음, 아래쪽은 순서만', async () => {
  const { document, P } = await build();
  P.showSettings();
  sectionButton(document, '상태 막대 · 활동 막대').click();
  const side = sideEditor(document);
  const inline = inlineEditor(document);
  assert.ok(side && inline, '두 자리 모두 그린다(보이는 쪽은 CSS가 고른다)');
  const all = ['sessions', 'scm', 'dir', 'queue', 'files', 'snippets', 'ports', 'usage', 'system'];
  assert.deepEqual(actItems(side, 'order'), all);
  assert.deepEqual(actItems(inline, 'order'), all);
  assert.deepEqual(actItems(side, 'bottom'), ['mcp', 'mic', 'settings']);
  const sessions = side.querySelector('.vt-actcfg-item[data-activity="sessions"]');
  assert.ok(sessions.classList.contains('pinned'));
  assert.strictEqual(sessions.draggable, false);
  assert.strictEqual(sessions.querySelectorAll('button').length, 0, '고정 행에는 단추가 없다');
  assert.strictEqual(sessions.querySelector('.vt-actcfg-tag').textContent, '맨 위 고정');
  const mcp = side.querySelector('.vt-actcfg-item[data-activity="mcp"]');
  assert.strictEqual(mcp.querySelector('[aria-pressed]'), null, '아래쪽은 숨김 단추가 없다');
  assert.strictEqual(mcp.querySelectorAll('button').length, 2, '↑↓만');
  assert.strictEqual(side.querySelector('.vt-actcfg-reset').disabled, true, '기본이면 되돌릴 게 없다');
  assert.strictEqual(document.querySelector('.vt-set-side-actcfg').getAttribute('aria-label'), '활동 막대 순서');
});

test('활동 막대 순서 — 숨기기·↑↓가 저장되고 두 자리가 함께 바뀐다, 기본값으로는 저장값을 비운다', async () => {
  const { document, P, S } = await build();
  P.showSettings();
  sectionButton(document, '상태 막대 · 활동 막대').click();
  const item = (root, id) => root.querySelector(`.vt-actcfg-item[data-activity="${id}"]`);
  const hide = item(sideEditor(document), 'queue').querySelector('[aria-pressed]');
  assert.strictEqual(hide.getAttribute('aria-pressed'), 'false');
  assert.strictEqual(hide.getAttribute('aria-label'), '큐 활동 막대에서 숨기기');
  hide.click();
  assert.deepEqual(JSON.parse(S.get('ui.activity.layout')).hidden, ['queue']);
  assert.ok(item(sideEditor(document), 'queue').classList.contains('off'));
  assert.ok(item(inlineEditor(document), 'queue').classList.contains('off'), '다른 자리도 따라 바뀐다');
  assert.strictEqual(item(sideEditor(document), 'queue').querySelector('[aria-pressed]').getAttribute('aria-pressed'), 'true');
  // ↑ — 세션 바로 아래(변경)는 위로 단추가 비활성.
  const [up] = item(sideEditor(document), 'scm').querySelectorAll('button:not([aria-pressed])');
  assert.strictEqual(up.disabled, true);
  item(inlineEditor(document), 'dir').querySelectorAll('button:not([aria-pressed])')[0].click();
  assert.deepEqual(actItems(sideEditor(document), 'order').slice(0, 3), ['sessions', 'dir', 'scm']);
  item(sideEditor(document), 'settings').querySelectorAll('button')[0].click();
  assert.deepEqual(JSON.parse(S.get('ui.activity.layout')).bottom, ['mcp', 'settings', 'mic']);
  const reset = sideEditor(document).querySelector('.vt-actcfg-reset');
  assert.strictEqual(reset.disabled, false);
  reset.click();
  assert.strictEqual(S.get('ui.activity.layout'), '');
  assert.deepEqual(actItems(inlineEditor(document), 'order'), ['sessions', 'scm', 'dir', 'queue', 'files', 'snippets', 'ports', 'usage', 'system']);
});

test('활동 막대 순서 — 섹션을 떠나면 오른쪽 칸이 사라지고, 떨어져 나간 구역 아래 사본은 다시 그리지 않는다', async () => {
  const { document, P, S } = await build();
  P.showSettings();
  sectionButton(document, '상태 막대 · 활동 막대').click();
  const oldInline = inlineEditor(document);
  sectionButton(document, '모양').click();
  assert.strictEqual(sideEditor(document), null);
  S.set('ui.activity.layout', JSON.stringify({ v: 1, hidden: ['ports'] }));
  assert.ok(!oldInline.querySelector('.vt-actcfg-item.off'), '떨어져 나간 사본은 다시 그리지 않는다');
});

test('설정 검색 — 「활동 막대 순서」로 상태 막대 · 활동 막대 섹션을 찾는다', async () => {
  const { document, P } = await build();
  P.showSettings();
  const input = document.querySelector('.vt-set-search-input');
  input.value = '활동 막대 순서';
  input.dispatchEvent(new document.defaultView.Event('input'));
  const hit = document.querySelector('.vt-set-search-result');
  assert.ok(hit && hit.textContent.includes('상태 막대 · 활동 막대'));
});

// ── 모양 › 집중 모드 미리보기(시안 O04-B 오른쪽) ─────────────────────────────

test('집중 모드 미리보기 — 가장자리 띠와 알약이 토글을 따르고 설명이 바뀐다', async () => {
  const { document, P, S } = await build();
  P.showSettings();
  sectionButton(document, '모양').click();
  const fm = document.querySelector('.vt-set-preview .vt-setpv-focus');
  assert.ok(fm, '스킨 미리보기 아래에 집중 모드 미리보기');
  const edges = () => Array.from(fm.querySelectorAll('.vt-setpv-fm-edge')).filter((e) => !e.hidden).map((e) => e.dataset.side);
  const pill = () => fm.querySelector('.vt-setpv-fm-pill');
  const foot = () => fm.querySelector('.vt-setpv-foot').textContent;
  assert.deepEqual(edges(), ['left', 'top', 'bottom']);
  assert.strictEqual(pill().hidden, false);
  assert.strictEqual(pill().textContent, '개입 1');
  assert.match(foot(), /250ms 머무르면/);
  S.set('ui.focus.edgeDelay', '0');
  assert.match(foot(), /닿는 즉시/);
  S.set('ui.focus.edgeReveal', false);
  assert.deepEqual(edges(), []);
  assert.match(foot(), /가장자리에서 막대가 나오지 않습니다/);
  S.set('ui.focus.pill', false);
  assert.strictEqual(pill().hidden, true);
  assert.match(foot(), /알약을 띄우지 않습니다/);
  assert.strictEqual(fm.querySelector('.vt-setpv-fm').getAttribute('role'), 'img');
});


test('음성 하위 메뉴는 한 화면만 열고 검색 대상이 속한 메뉴를 드러낸다', async () => {
  const { document, P } = await build();
  P.showSettings(); sectionButton(document, '음성 및 알림').click(); await flush();
  const pages = [...document.querySelectorAll('.vt-voice-settings-page')];
  const links = [...document.querySelectorAll('.vt-voice-settings-link')];
  assert.equal(pages.length, 5);
  assert.deepEqual(pages.filter((p) => !p.hidden).map((p) => p.id), ['vt-voice-settings-input']);
  assert.ok(pages[0].contains(rowByLabel(document, '폰 마이크 버튼 표시')));
  links[2].click();
  assert.deepEqual(pages.filter((p) => !p.hidden).map((p) => p.id), ['vt-voice-settings-models']);
  assert.equal(links[2].getAttribute('aria-current'), 'page');
  assert.equal(links[0].hasAttribute('aria-current'), false);
  document.querySelector('.vt-voice-settings-pages').vtRevealTarget(rowByLabel(document, '폰 마이크 버튼 표시'));
  assert.equal(pages[0].hidden, false);
  assert.equal(pages[2].hidden, true);
});


test('미사용 CLI는 훅 오류 수에 넣지 않고 읽기 실패는 별도 문제로 표시한다', async () => {
  for (const state of ['absent', 'unreadable']) {
    const { document, P } = await build({ hooks: {
      tools: { claude: { events: { Stop: 'add', PreToolUse: 'add' } } },
      health: { claude: { state } },
    } });
    P.showSettings(); sectionButton(document, '정보 및 진단').click(); await flush();
    const hooks = document.querySelector('.vt-set-hooks');
    assert.equal(hooks.querySelectorAll('.vt-set-hookrow').length, 0);
    assert.equal(hooks.querySelector('.vt-set-hooknote'), null);
    assert.match(hooks.textContent, state === 'absent' ? /점검할 에이전트가 없습니다/ : /훅 1개에 문제가 있습니다/);
  }
});

test('키맵은 분류하고 검색·사용자 변경 필터를 함께 적용한다', async () => {
  const { document, P, K } = await build();
  await K.setDelivery('search', 'terminal');
  P.showSettings(); sectionButton(document, '키맵').click(); await flush();
  const filter = rowByLabel(document, '변경한 항목만 보기').querySelector('[role="switch"]'); filter.click();
  const visible = () => [...document.querySelectorAll('.vt-set-group .vt-set-row')].filter((row) => !row.hidden);
  assert.equal(visible().length, 1); assert.ok(visible()[0].textContent.includes('스크롤백 검색'));
  const search = document.querySelector('[aria-label="단축키 검색"]');
  search.value = '없는 단축키'; search.dispatchEvent(new document.defaultView.Event('input'));
  assert.equal(visible().length, 0);
  assert.equal([...document.querySelectorAll('.vt-set-note')].find((el) => el.textContent === '조건에 맞는 단축키가 없습니다.').hidden, false);
  search.value = ''; search.dispatchEvent(new document.defaultView.Event('input'));
  visible()[0].querySelector('.vt-set-reset').click(); await flush(); await flush();
  assert.equal(K.getBinding('search').isDefault, true);
  assert.equal(document.querySelector('[aria-label="단축키 검색"]').value, '');
  assert.equal(document.querySelectorAll('.vt-set-group:not([hidden])').length, 0);
});

test('누락됐던 설정을 검색하면 실제 항목에 포커스한다', async () => {
  for (const query of ['OSC 52', 'Mac Option', '높은 권한', '로그인과 OTP', '단축키 검색']) {
    const { document, P } = await build(); P.showSettings();
    const input = document.querySelector('.vt-set-search-input'); input.value = query;
    input.dispatchEvent(new document.defaultView.Event('input'));
    const result = document.querySelector('.vt-set-search-result'); assert.ok(result, query);
    result.click(); for (let i = 0; i < 8; i++) await flush();
    assert.notEqual(document.activeElement, document.querySelector('.vt-set-title'), query);
    if (query === '단축키 검색') assert.equal(document.activeElement.tabIndex, 0);
  }
});

test('대화 보관은 수동 적용을 안내하고 검색한 하위 메뉴를 연다', async () => {
  const { document, P } = await build({ fetchExtra: (u) => u.includes('/api/session-history/status')
    ? Promise.resolve({ ok: true, json: async () => ({ sources: [], replication: [], checkpoints: [], quota_bytes: 20 * 1024 ** 3, replica_quota_bytes: 50 * 1024 ** 3 }) }) : null });
  P.showSettings(); sectionButton(document, '대화 보관').click(); for (let i = 0; i < 8; i++) await flush();
  assert.match(document.querySelector('#vt-set-save').textContent, /저장·실행 버튼/);
  assert.equal(document.querySelectorAll('.vt-set-subpage:not([hidden])').length, 1);
  assert.equal(document.querySelector('.vt-set-details').open, false);
  const input = document.querySelector('.vt-set-search-input'); input.value = '백업';
  input.dispatchEvent(new document.defaultView.Event('input')); document.querySelector('.vt-set-search-result').click();
  for (let i = 0; i < 8; i++) await flush();
  assert.equal(document.querySelector('.vt-set-subpage:not([hidden])').getAttribute('aria-label'), '백업');
});


test('훅 점검 시간 초과를 정상 등록 상태로 표시하지 않는다', async () => {
  const { document, P } = await build({ hooks: { error: 'unknown', reason: 'check_timeout', events: {} } });
  P.showSettings(); sectionButton(document, '정보 및 진단').click(); await flush();
  const hooks = document.querySelector('.vt-set-hooks');
  assert.match(hooks.textContent, /훅 상태를 확인할 수 없습니다/);
  assert.equal(hooks.querySelector('.vt-set-hkgroup'), null);
});
