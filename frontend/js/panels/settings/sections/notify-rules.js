// 「푸시 알림 규칙」 — 설정 › 음성 및 알림 › 알림. 종류(승인 대기 · 작업 완료 · 접근 요청)마다 켜기/끄기와 생략 조건.
// 값은 전역 스키마 키(core/settings.js `notify.*`)이고 서버 notify_rules.py가 같은 키를 읽는다. 푸시는 서버가 모든 구독
// 기기로 보내므로 「모든 기기」 설정이다. 꺼진 종류의 생략 조건은 고를 수 없게 흐리게 둔다.
import { get as setting, subscribe, scopeOf } from '../../../core/settings.js';
import { row, group, boolControl, selectControl } from '../controls.js';
import { t } from '../../../core/i18n.js';

function kinds() {
  return [
    ['waiting', t('승인 대기'), t('에이전트가 권한 · 질문 답을 기다릴 때 보냅니다.')],
    ['done', t('작업 완료'), t('터미널 출력이 멈춰 작업이 끝난 것으로 보일 때 보냅니다.')],
    ['access', t('접근 요청'), t('에이전트가 다른 세션 사용 · 메시지 · 권한 승인을 요청할 때 보냅니다.')],
  ];
}

function skipLabels() {
  return {
    watching: t('보고 있는 세션이면 생략'),
    never: t('항상 보냄'),
    connected: t('연결된 화면이 있으면 생략'),
  };
}

export function renderNotifyRules() {
  const body = document.createDocumentFragment();
  const desc = document.createElement('p');
  desc.className = 'vt-set-desc';
  desc.textContent = t('구독한 모든 기기에 같이 적용됩니다. 「보고 있는 세션이면 생략」은 그 세션을 화면에 띄우고 최근 3분 안에 입력한 기기가 있을 때만 보내지 않습니다. 세션과 묶이지 않은 접근 요청은 그렇게 보고 있는 화면이 하나라도 있으면 생략합니다.');
  body.appendChild(desc);
  const syncs = [];
  for (const [kind, label, help] of kinds()) {
    const onKey = `notify.${kind}Push`;
    const skipKey = `notify.${kind}Skip`;
    const sw = boolControl(onKey);
    const sel = selectControl(skipKey, skipLabels());
    body.append(
      row(label, sw, help, { scope: scopeOf(onKey), key: onKey }),
      row(t('{kind} 생략 조건', { kind: label }), sel, undefined, { scope: scopeOf(skipKey), key: skipKey }),
    );
    const sync = () => {
      const on = !!setting(onKey);
      sw.vtSetValue?.(on);
      sel.vtSetValue?.(setting(skipKey));
      sel.vtSetDisabled?.(!on);
    };
    sync();
    syncs.push([onKey, skipKey, sync]);
  }
  // 「기본값으로」 · 다른 기기에서 바꾼 값 · 스위치 클릭 모두 스토어 변경으로 들어온다.
  const off = subscribe((changed) => {
    const keys = changed && typeof changed === 'object' ? Object.keys(changed) : null;
    for (const [onKey, skipKey, sync] of syncs) {
      if (!keys || keys.includes(onKey) || keys.includes(skipKey)) sync();
    }
  });
  return { element: group(t('푸시 알림 규칙'), body), cleanup: off };
}
