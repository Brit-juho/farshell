// 세션의 「메시지 받기」 문구(authz/inbound.js)와 메시지 결정 알림(authz/data.js msgDecisionToast).
'use strict';
const { test, after } = require('node:test');
const assert = require('node:assert');
const { loadShare, waitFor } = require('./helpers/share-env');

const _wins = [];
after(() => { for (const w of _wins) { try { w.close(); } catch (_) {} } });

async function setup(routes = {}) {
  const t = await loadShare(routes, { files: ['authz/inbound.js', 'authz/data.js'] });
  _wins.push(t.window);
  const [inbound, data] = t.mods;
  return { ...t, inbound, data };
}

test('정책 문구: 꺼짐·받기·확인 후·거부·자동(모름/건너뜀/확인)', async () => {
  const { inbound } = await setup();
  const s = inbound.inboundSentence;
  assert.match(s({ enforced: false, policy: 'hold' }), /검사가 꺼져 있어/);
  assert.match(s({ enforced: true, policy: 'accept' }), /바로 받습니다/);
  assert.match(s({ enforced: true, policy: 'hold' }), /맡아 두고/);
  assert.match(s({ enforced: true, policy: 'refuse' }), /받지 않습니다/);
  assert.match(s({ enforced: true, policy: 'auto', why: 'receiver_unknown' }), /아직 몰라/);
  assert.match(s({ enforced: true, policy: 'auto', why: 'receiver_bypass' }), /건너뛰는 모드/);
  assert.match(s({ enforced: true, policy: 'auto', why: 'receiver_prompts' }), /권한 확인을 하는 모드/);
  assert.deepStrictEqual([...inbound.INBOUND_POLICIES.map(inbound.policyLabel)], ['자동 판단', '바로 받기', '확인 후 받기', '받지 않기']);
});

test('결정 알림: 전달·연결·버림', async () => {
  const { data } = await setup();
  const req = { kind: 'msg', subject: { kind: 'agent', name: 'a' }, resource: { id: 'msg:local/$2:2', label: 'b' } };
  assert.match(data.msgDecisionToast(req, 'once', { released: 3 }), /3건을 전달/);
  assert.match(data.msgDecisionToast(req, 'session', { released: 1 }), /연결됨: a → b/);
  assert.match(data.msgDecisionToast(req, 'deny', { dropped: 2 }), /2건을 버렸습니다/);
});

test('고르기: 불러온 정책을 보이고, 바꾸면 PUT 하며, 실패하면 이전 값으로 되돌린다', async () => {
  const puts = [];
  let fail = false;
  const t = await setup({
    'GET /api/authz/inbound': () => ({ json: { session: 'w', enforced: true, policy: 'auto', why: 'receiver_unknown' } }),
    'PUT /api/authz/inbound': (b) => {
      puts.push(b);
      return fail ? { status: 403, json: { error: 'human_session_required', reason: '사람만' } }
        : { json: { ok: true, session: 'w', enforced: true, policy: b.policy, why: 'policy' } };
    },
  });
  const host = t.document.createElement('div');
  t.document.body.appendChild(host);
  t.inbound.mountInbound(host, { session: 'w' });
  const sel = host.querySelector('select');
  await waitFor(() => !sel.disabled);
  assert.strictEqual(sel.value, 'auto');
  assert.match(host.textContent, /아직 몰라/);
  sel.value = 'refuse';
  sel.dispatchEvent(new t.window.Event('change'));
  await waitFor(() => puts.length === 1 && !sel.disabled);
  assert.deepStrictEqual(puts[0], { session: 'w', policy: 'refuse' });
  assert.match(host.textContent, /받지 않습니다/);
  fail = true;
  sel.value = 'accept';
  sel.dispatchEvent(new t.window.Event('change'));
  await waitFor(() => puts.length === 2 && !sel.disabled);
  assert.strictEqual(sel.value, 'refuse');
  assert.ok(host.querySelector('.vt-inbound-msg').classList.contains('error'));
});
