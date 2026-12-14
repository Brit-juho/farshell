// 설정 「음성 및 알림」 › 「알림」 › 「푸시 알림 규칙」 — 종류 여섯 × (켜기/끄기 + 생략 조건). 전역 키로 /api/workspace에 저장한다.
// 기존 셋(승인 대기·작업 완료·접근 요청)은 기본 「보고 있는 세션이면 생략」, 예전에 항상 보내던 새 셋(위임·큐 막힘·ntfy)은 「항상 보냄」.
const { test, after } = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { createDomEnv } = require('./helpers/dom-env');
const { importFresh } = require('./helpers/vm-esm');

const INDEX_HTML = fs.readFileSync(path.join(__dirname, '../index.html'), 'utf8')
  .replace(/<script(?![^>]*\bsrc=)[^>]*>[\s\S]*?<\/script>/g, '');
const J = (p) => path.join(__dirname, p);
const _doms = [];
after(() => { for (const d of _doms) { try { d.window.close(); } catch (_) {} } });
const flush = async () => { for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r)); };

async function build() {
  const env = createDomEnv(INDEX_HTML);
  _doms.push(env.dom);
  const { window } = env;
  window.API_BASE = ''; window._tokenQuery = ''; window.fitAndResize = () => {};
  const puts = [];
  window.fetch = (url, opts) => {
    const u = String(url);
    const res = (b) => Promise.resolve({ ok: true, json: () => Promise.resolve(b) });
    if (opts && opts.method === 'PUT') { puts.push({ u, body: JSON.parse(opts.body) }); return res({ ok: true }); }
    if (u.includes('/voice/stt/catalog')) return res({ env: {}, models: [], unsupported: [], setup: null });
    return res({});
  };
  window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
  const cache = new Map();
  await importFresh(J('../js/ui/toast.js'), env.context, cache);
  const S = await importFresh(J('../js/core/settings.js'), env.context, cache);
  const P = await importFresh(J('../js/panels/settings.js'), env.context, cache);
  const document = window.document;
  P.showSettings();
  Array.from(document.querySelectorAll('.vt-set-navitem')).find((b) => b.textContent === '음성 및 알림').click();
  await flush();
  Array.from(document.querySelectorAll('.vt-voice-settings-link')).find((b) => b.textContent === '알림').click();
  const group = Array.from(document.querySelectorAll('.vt-set-group'))
    .find((g) => g.querySelector('.vt-set-group-title')?.textContent.startsWith('푸시 알림 규칙'));
  return { document, S, puts, group };
}

const rowOf = (group, label) => Array.from(group.querySelectorAll('.vt-set-row'))
  .find((r) => r.querySelector('.vt-set-label')?.firstChild?.textContent === label);

const KINDS = [
  ['waiting', '승인 대기', 'watching'], ['done', '작업 완료', 'watching'], ['access', '접근 요청', 'watching'],
  ['delegate', '위임 알림', 'never'], ['queue', '큐 막힘', 'never'], ['external', 'ntfy · Telegram 완료', 'never'],
];

test('스키마 기본값이 서버 notify_rules.DEFAULTS와 같다', async () => {
  const env = createDomEnv(INDEX_HTML);
  _doms.push(env.dom);
  const S = await importFresh(J('../js/core/settings.js'), env.context, new Map());
  const py = fs.readFileSync(path.join(__dirname, '../../server/notify_rules.py'), 'utf8');
  const block = py.match(/DEFAULTS = \{([\s\S]*?)\}/)[1];
  const server = Object.fromEntries(Array.from(block.matchAll(/"(\w+)": "(\w+)"/g), (m) => [m[1], m[2]]));
  assert.deepEqual(Object.keys(server).sort(), KINDS.map(([k]) => k).sort());
  for (const [kind, , def] of KINDS) {
    assert.equal(server[kind], def, `서버 기본 ${kind}`);
    assert.deepEqual(S.SCHEMA[`notify.${kind}Push`], { type: 'bool', def: true });
    assert.equal(S.SCHEMA[`notify.${kind}Skip`].type, 'enum');
    assert.equal(S.SCHEMA[`notify.${kind}Skip`].def, def, `프런트 기본 ${kind}`);
    assert.deepEqual(Array.from(S.SCHEMA[`notify.${kind}Skip`].values), ['watching', 'never', 'connected']);
  }
  assert.equal(Object.keys(S.SCHEMA).filter((k) => k.startsWith('notify.')).length, 12);
});

test('여섯 종류마다 켜기 스위치와 생략 조건 선택이 있고 기본은 켜짐 · 종류별 생략 조건', async () => {
  const { group } = await build();
  assert.ok(group, '푸시 알림 규칙 구역이 알림 페이지에 있어야 한다');
  assert.ok(!group.closest('section[hidden]'), '알림 페이지를 열면 보여야 한다');
  for (const [, label, def] of KINDS) {
    const sw = rowOf(group, label)?.querySelector('[role="switch"]');
    assert.ok(sw, `${label} 스위치`);
    assert.equal(sw.getAttribute('aria-checked'), 'true');
    const skip = rowOf(group, `${label} 생략 조건`);
    assert.ok(skip, `${label} 생략 조건 행`);
    assert.equal(skip.querySelector('.vt-set-scope')?.textContent, '모든 기기');
    const sel = skip.querySelector('select');
    if (sel) {
      assert.equal(sel.value, def);
      assert.deepEqual(Array.from(sel.options).map((o) => o.value), ['watching', 'never', 'connected']);
    } else {
      const on = skip.querySelector('[role="radio"][aria-checked="true"]');
      assert.ok(on && (def === 'never' ? /항상 보냄/ : /보고 있는 세션이면 생략/).test(on.textContent));
    }
  }
});

test('끄면 전역 키를 저장하고 그 종류의 생략 조건은 고를 수 없다', async () => {
  const { group, puts, S } = await build();
  rowOf(group, '작업 완료').querySelector('[role="switch"]').click();
  await flush();
  assert.equal(S.get('notify.donePush'), false);
  assert.ok(puts.some((p) => p.u.includes('/api/workspace') && p.body.settings['notify.donePush'] === false));
  const skip = rowOf(group, '작업 완료 생략 조건');
  const ctl = skip.querySelector('select') || skip.querySelector('[role="radio"]');
  assert.equal(ctl.disabled, true);
  const other = rowOf(group, '승인 대기 생략 조건');
  assert.equal((other.querySelector('select') || other.querySelector('[role="radio"]')).disabled, false);
});

test('생략 조건을 바꾸면 그 키만 저장한다', async () => {
  const { group, puts, S } = await build();
  const skip = rowOf(group, '접근 요청 생략 조건');
  const sel = skip.querySelector('select');
  if (sel) { sel.value = 'connected'; sel.dispatchEvent(new sel.ownerDocument.defaultView.Event('change')); }
  else Array.from(skip.querySelectorAll('[role="radio"]')).find((b) => /연결된 화면/.test(b.textContent)).click();
  await flush();
  assert.equal(S.get('notify.accessSkip'), 'connected');
  const put = puts.find((p) => p.body.settings && 'notify.accessSkip' in p.body.settings);
  assert.deepEqual(put.body.settings, { 'notify.accessSkip': 'connected' });
});

test('설정 검색에 「푸시 알림 규칙」이 있다', async () => {
  const env = createDomEnv(INDEX_HTML);
  _doms.push(env.dom);
  const D = await importFresh(J('../js/panels/settings/index-data.js'), env.context, new Map());
  assert.ok(D.SEARCH_ITEMS.some((i) => i.sectionId === 'voice' && i.label === '푸시 알림 규칙'));
});

test('ntfy 완료를 끄면 그 키만 저장하고 작업 완료(웹 푸시)는 그대로다', async () => {
  const { group, puts, S } = await build();
  rowOf(group, 'ntfy · Telegram 완료').querySelector('[role="switch"]').click();
  await flush();
  assert.equal(S.get('notify.externalPush'), false);
  assert.equal(S.get('notify.donePush'), true);
  const put = puts.find((p) => p.body.settings && 'notify.externalPush' in p.body.settings);
  assert.deepEqual(put.body.settings, { 'notify.externalPush': false });
});
