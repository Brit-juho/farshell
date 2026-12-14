// core/presence.js — 승인 대기 푸시 억제의 근거를 /ws-workspace visibility 메시지에 싣는다.
// 지키는 것: 열릴 때 focused·session·idle_ms가 함께 간다, 활성 세션이 바뀌면 바로 다시 알린다,
// 원격 칸은 세션을 null로, 입력 중 보고는 30초에 한 번만, 초점을 잃으면 바로 알린다.
const { test, after } = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const { createDomEnv } = require('./helpers/dom-env');
const { importFresh } = require('./helpers/vm-esm');

const JS = path.join(__dirname, '../js');
const _doms = [];
after(() => { for (const d of _doms) { try { d.window.close(); } catch (_) {} } });

async function setup() {
  const env = createDomEnv('<!doctype html><html><body></body></html>');
  _doms.push(env.dom);
  let focused = true;
  env.document.hasFocus = () => focused;
  env.setFocused = (f) => { focused = f; };
  const made = [];
  class FakeWebSocket {
    constructor(url) { this.url = url; this.sent = []; this.readyState = 0; made.push(this); }
    send(t) { this.sent.push(JSON.parse(t)); }
    close() {}
  }
  env.window.WebSocket = FakeWebSocket;
  env.window.API_BASE = ''; env.window.WS_BASE = 'ws://x';
  const cache = new Map();
  const P = await importFresh(path.join(JS, 'core/presence.js'), env.context, cache);
  const W = await importFresh(path.join(JS, 'core/workspace-ws.js'), env.context, cache);
  const S = await importFresh(path.join(JS, 'core/store.js'), env.context, cache);
  W.start();
  const ws = made[0];
  ws.readyState = 1;
  ws.onopen();
  const vis = () => ws.sent.filter((m) => m.type === 'visibility');
  return { env, P, S, ws, vis };
}

test('presence — 열릴 때 focused·session·idle_ms를 visibility에 싣는다', async () => {
  const { vis } = await setup();
  const m = vis().at(-1);
  assert.strictEqual(m.hidden, false);
  assert.strictEqual(m.focused, true);
  assert.strictEqual(m.session, null);
  assert.ok(Number.isFinite(m.idle_ms) && m.idle_ms >= 0);
});

test('presence — 활성 세션이 바뀌면 그 tmux 이름으로 바로 다시 알린다, 원격 칸은 null', async () => {
  const { S, vis } = await setup();
  const before = vis().length;
  S.registerSession('a', { tmuxName: 'dev' });
  S.setActive('a');
  assert.ok(vis().length > before);
  assert.strictEqual(vis().at(-1).session, 'dev');
  S.registerSession('r', { tmuxName: 'x', remote: { host: 'm5', tmux: 'x' } });
  S.setActive('r');
  assert.strictEqual(vis().at(-1).session, null);
});

test('presence — 입력 중 보고는 30초에 한 번, 초점을 잃으면 바로', async () => {
  const { env, vis } = await setup();
  env.window.dispatchEvent(new env.window.Event('focus'));   // 보고 시각을 지금으로
  const n = vis().length;
  env.window.dispatchEvent(new env.window.KeyboardEvent('keydown', { key: 'a' }));
  env.window.dispatchEvent(new env.window.Event('pointerdown'));
  assert.strictEqual(vis().length, n, '30초 안 입력은 다시 보내지 않는다');
  env.setFocused(false);
  env.window.dispatchEvent(new env.window.Event('blur'));
  assert.strictEqual(vis().length, n + 1);
  assert.strictEqual(vis().at(-1).focused, false);
});

test('presence — 숨은 탭은 focused=false', async () => {
  const { env, P } = await setup();
  Object.defineProperty(env.document, 'hidden', { get: () => true, configurable: true });
  assert.strictEqual(P.presenceSnapshot().focused, false);
});
