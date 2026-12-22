// 세션의 「메시지 받기」 — 관계도 승인도 없는 세션이 보낸 에이전트 메시지를 이 세션이 어떻게 받을지(server/authz/inbound.py).
// 「공유 및 권한」 창 안에 붙는다. 바꾸는 것은 사람만(서버가 쿠키 세션만 받는다) — 실패하면 이전 값으로 되돌리고 이유를 보인다.
import { vtEsc } from '../core/api.js';
import { t } from '../core/i18n.js';
import { shareFetch } from '../share/share-api.js';
import { errorText } from './data.js';

export const INBOUND_POLICIES = ['auto', 'accept', 'hold', 'refuse'];

export function policyLabel(p) {
  return {
    auto: t('자동 판단'), accept: t('바로 받기'), hold: t('확인 후 받기'), refuse: t('받지 않기'),
  }[p] || p;
}

/** 지금 이 세션이 어떻게 받는지 한 줄. `info` 는 GET /api/authz/inbound 응답. */
export function inboundSentence(info) {
  if (!info) return '';
  if (info.enforced === false) return t('메시지 권한 검사가 꺼져 있어 모든 메시지를 바로 받습니다(이 설정은 쓰이지 않습니다).');
  if (info.policy === 'accept') return t('다른 세션이 보낸 메시지를 바로 받습니다.');
  if (info.policy === 'hold') return t('다른 세션이 보낸 메시지를 맡아 두고, 승인 창에서 전달할지 묻습니다.');
  if (info.policy === 'refuse') return t('다른 세션이 보낸 메시지를 받지 않습니다. 위임 부모·자식이 보낸 것은 받습니다.');
  if (info.why === 'receiver_unknown') return t('자동: 이 세션의 권한 확인 방식을 아직 몰라 확인 후 받습니다(에이전트가 한 번 움직이면 다시 판단합니다).');
  if (info.why === 'receiver_bypass') return t('자동: 이 세션은 권한 확인을 건너뛰는 모드라 확인 후 받습니다.');
  return t('자동: 이 세션은 권한 확인을 하는 모드라 바로 받습니다. 권한 확인을 건너뛰는 세션이 보낸 것은 확인 후 받습니다.');
}

const get = (session) => shareFetch(`/api/authz/inbound?session=${encodeURIComponent(session)}`);
const put = (session, policy) => shareFetch('/api/authz/inbound', {
  method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session, policy }),
});

/** `host` 안에 정책 고르기를 그린다. 돌려주는 객체의 dispose 로 정리한다. */
export function mountInbound(host, { session }) {
  const id = `vt-inbound-${Math.random().toString(36).slice(2, 8)}`;
  host.innerHTML = `
    <div class="vt-share-field">
      <label class="vt-share-label" for="${id}">${t('다른 세션이 보낸 메시지')}</label>
      <select id="${id}" class="vt-authz-in vt-inbound-select" disabled>
        ${INBOUND_POLICIES.map((p) => `<option value="${p}">${vtEsc(policyLabel(p))}</option>`).join('')}
      </select>
      <div class="vt-share-msg vt-inbound-msg" aria-live="polite">${t('불러오는 중…')}</div>
    </div>`;
  const sel = host.querySelector('select');
  const msg = host.querySelector('.vt-inbound-msg');
  let current = 'auto';
  let disposed = false;
  const show = (info) => {
    current = info.policy || 'auto';
    sel.value = current;
    msg.textContent = inboundSentence(info);
    msg.classList.remove('error');
    sel.disabled = false;
  };
  get(session).then((info) => { if (!disposed) show(info); }).catch((e) => {
    if (disposed) return;
    msg.textContent = errorText(e);
    msg.classList.add('error');
  });
  sel.addEventListener('change', async () => {
    const want = sel.value;
    sel.disabled = true;
    try {
      const info = await put(session, want);
      if (disposed) return;
      show(info);
      if (typeof window.showToast === 'function') window.showToast(t('메시지 받기: {p}', { p: policyLabel(info.policy) }), 'success');
    } catch (e) {
      if (disposed) return;
      sel.value = current;
      sel.disabled = false;
      msg.textContent = errorText(e);
      msg.classList.add('error');
    }
  });
  return { dispose() { disposed = true; } };
}
