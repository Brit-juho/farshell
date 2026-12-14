// 설정 「음성 및 알림」 › 「알림」 › 「푸시 알림 규칙」 — 종류 셋 × (켜기/끄기 + 생략 조건). 전역 키로 /api/workspace에 저장한다.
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

test('세 종류마다 켜기 스위치와 생략 조건 선택이 있고 기본은 켜짐 · 보고 있는 세션이면 생략', async () => {
  const { group } = await build();
  assert.ok(group, '푸시 알림 규칙 구역이 알림 페이지에 있어야 한다');
  assert.ok(!group.closest('section[hidden]'), '알림 페이지를 열면 보여야 한다');
  for (const label of ['승인 대기', '작업 완료', '접근 요청']) {
    const sw = rowOf(group, label)?.querySelector('[role="switch"]');
    assert.ok(sw, `${label} 스위치`);
    assert.equal(sw.getAttribute('aria-checked'), 'true');
    const skip = rowOf(group, `${label} 생략 조건`);
    assert.ok(skip, `${label} 생략 조건 행`);
    assert.equal(skip.querySelector('.vt-set-scope')?.textContent, '모든 기기');
    const sel = skip.querySelector('select');
    if (sel) {
      assert.equal(sel.value, 'watching');
      assert.deepEqual(Array.from(sel.options).map((o) => o.value), ['watching', 'never', 'connected']);
    } else {
      const on = skip.querySelector('[role="radio"][aria-checked="true"]');
      assert.ok(on && /보고 있는 세션이면 생략/.test(on.textContent));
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
