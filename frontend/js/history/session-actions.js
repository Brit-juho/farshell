import { promptDialog, confirmDialog } from '../core/dialog.js';
import { t } from '../core/i18n.js';
import { historyApi, operationId } from './api.js';

const notify = () => window.dispatchEvent(new Event('vt:catalog-changed'));
// Claude CLI가 화면에 쓰는 이름. 모르는 값은 그대로 보여 준다.
const PERMISSION_MODE_LABEL = { bypassPermissions: 'bypass permissions', acceptEdits: 'accept edits', plan: 'plan', default: 'default' };

/** 이어서 시작 요청 본문. 계정(profile)과 권한 확인 건너뛰기(bypass)는 고른 때만 싣는다 — 안 고르면 예전과 같다(기록된 계정·모드 복원). */
function resumeBody({ profile, bypass } = {}) {
  const body = { operation_id: operationId() };
  if (profile && profile !== 'none') body.profile = profile;
  if (bypass === true) body.bypass = true;
  return body;
}

/** 계정 메뉴를 열어 고른 계정으로 이어서 시작한다. 「계정 없음」을 고르면 계정 지정 없이(기록된 계정 그대로) 시작한다. */
export async function pickAccount(anchor) {
  const { openAccountMenu } = await import('../term/accounts-ui.js');
  // 메뉴를 그냥 닫으면 끝내 안 풀린다 — 부른 쪽은 busy 표시를 걸기 전에 기다려야 한다.
  return new Promise((resolve) => { openAccountMenu({ mode: 'once', anchor, onPick: (id) => resolve(id) }).catch(() => resolve(null)); });
}

/** bypass로 시작하기 전 확인 — 에이전트가 묻지 않고 파일·명령을 처리한다. */
export function confirmBypass() {
  return confirmDialog(t('권한 확인을 건너뛰고(bypass) 시작합니다. 에이전트가 파일 수정·명령 실행을 묻지 않고 처리합니다. 신뢰하는 폴더에서만 쓰세요.'),
    { title: t('권한 확인 건너뛰기'), okLabel: t('bypass로 시작') });
}

export function notifyResumePolicy(result) {
  // 직전 권한 모드를 되살려 띄웠으면 말해 준다 — 확인 없이 bypass가 다시 켜지므로 눈에 띄어야 한다.
  if (result.permission_mode) {
    window.showToast?.(t('{mode} 모드로 이어서 시작했습니다', { mode: PERMISSION_MODE_LABEL[result.permission_mode] || result.permission_mode }), result.permission_mode === 'bypassPermissions' ? 'warn' : 'info');
  }
  if (result.bypass && !result.permission_mode) {
    window.showToast?.(t('권한 확인을 건너뛰는 모드로 이어서 시작했습니다'), 'warn');
  }
  if (result.execution_policy?.provider === 'codex') {
    window.showToast?.(result.execution_policy.yolo
      ? t('Codex YOLO를 켠 상태로 이어서 시작했습니다') : t('Codex YOLO를 끈 상태로 이어서 시작했습니다'),
    result.execution_policy.yolo ? 'warn' : 'info');
  }
}

/** 종료된 세션을 같은 세션 id로 이어서 시작하고, 열려 있는 터미널 화면으로 가져온다. */
export async function resumeSession(id, { signal, profile, bypass } = {}) {
  const result = await historyApi(`/api/session-catalog/sessions/${id}/resume`, { body: resumeBody({ profile, bypass }), signal });
  notify();
  notifyResumePolicy(result);
  // 터미널 전환 실패는 시작 성공을 뒤집지 않는다. 행이 곧 실행 중 행으로 바뀐다.
  try {
    await window.vtOpenSessionFromRail?.({ sessionId: null, tmuxName: result.name, catalogSessionId: result.session_id, runtimeId: result.runtime_id });
  } catch (_) { /* ignore */ }
  return result;
}

/** 끝난 대화를 이어서 연다(저장소의 「종료 N」 — 저장소 2차). 그 대화의 폴더에 새 세션이 생기고 터미널로 가져온다.
 * 대화 보관함의 「이어가기」와 같은 API다(권한 설정 복원은 알림으로 알린다 — 세션 「이어서」와 같은 방식). */
export async function resumeConversation(id, { signal, profile, bypass } = {}) {
  const result = await historyApi(`/api/session-history/conversations/${encodeURIComponent(id)}/resume`, { body: resumeBody({ profile, bypass }), signal });
  notify();
  notifyResumePolicy(result);
  try {
    await window.vtOpenSessionFromRail?.({ sessionId: null, tmuxName: result.name, catalogSessionId: result.session_id, runtimeId: result.runtime_id });
  } catch (_) { /* 시작은 됐다 — 곧 실행 중 칸으로 바뀐다 */ }
  return result;
}

/** 대화 보관·해제(보관함은 대화 단위 — 저장소 2차). */
export async function setConversationArchived(id, archived, { signal } = {}) {
  const result = await historyApi(`/api/session-history/conversations/${encodeURIComponent(id)}`, { body: { archived: !!archived }, signal });
  notify();
  return result;
}

/** 「종료 N」 정리 — 저장소(없으면 전부)의 끝난 대화를 보관함으로. olderThanDays가 있으면 그보다 오래된 것만. 옮긴 뒤
 * 「되돌리기」 알림을 띄운다(방금 옮긴 것만 되돌린다). 옮긴 개수를 돌려준다. */
/** 서버 projects_view.BULK_MAX와 같다 — 일괄 보관·되돌리기 한 번의 상한. */
const BULK_MAX = 2000;
/** @param {{ project?: string | null, olderThanDays?: number }} [opts] */
export async function archiveEnded({ project = null, olderThanDays = 0 } = {}) {
  const body = {};
  if (project) body.project = project;
  if (olderThanDays) body.older_than_days = olderThanDays;
  // 서버는 한 번에 2000개까지 옮긴다 — 다 찰 때까지 이어서 부른다(옮길 것이 남았는데 끝났다고 알리지 않게). 고리 상한 50번.
  const ids = [];
  for (let round = 0; round < 50; round++) {
    const result = await historyApi('/api/session-catalog/conversations/archive-ended', { body });
    const got = Array.isArray(result?.archived) ? result.archived : [];
    ids.push(...got);
    if (got.length < BULK_MAX) break;
  }
  notify();
  if (!ids.length) { window.showToast?.(t('보관할 종료 대화가 없습니다')); return 0; }
  window.showToast?.(t('종료 대화 {n}개를 보관함으로 옮겼습니다', { n: ids.length }), 'success', {
    duration: 10000,
    actions: [{ label: t('되돌리기'), onClick: () => {
      const chunks = [];
      for (let i = 0; i < ids.length; i += BULK_MAX) chunks.push(ids.slice(i, i + BULK_MAX));
      chunks.reduce((p, chunk) => p.then((n) => historyApi('/api/session-catalog/conversations/unarchive', { body: { ids: chunk } })
        .then((r) => n + (Number(r?.count) || 0))), Promise.resolve(0))
        .then((n) => { notify(); window.showToast?.(t('{n}개를 되돌렸습니다', { n })); })
        .catch(() => window.showToast?.(t('되돌리지 못했습니다 — 보관함에서 하나씩 꺼낼 수 있습니다'), 'error'));
    } }],
  });
  return ids.length;
}

export async function renameSession(session, { signal } = {}) {
  const title = await promptDialog(t('작업 이름'), { title: t('작업 이름 변경'), okLabel: t('저장'), defaultValue: session.title });
  if (title === null || title.trim() === session.title) return false;
  await historyApi(`/api/session-catalog/sessions/${session.id}`, { body: { title, revision: session.revision }, signal });
  notify();
  return true;
}

export async function setSessionArchived(session, archived, { signal } = {}) {
  await historyApi(`/api/session-catalog/sessions/${session.id}`, { body: { archived, revision: session.revision }, signal });
  notify();
  return true;
}

/** 보관함의 세션 기록 한 줄을 지운다. 대화 보관함의 대화와 원본 사본은 남는다. 확인창에서 취소하면 false. */
export async function deleteSession(session, { signal } = {}) {
  if (!await confirmDialog(t('「{title}」 세션 기록을 삭제합니다. 대화 보관함의 대화와 원본은 남습니다. 계속할까요?', { title: session.title }), { title: t('세션 기록 삭제'), okLabel: t('삭제') })) return false;
  await historyApi(`/api/session-catalog/sessions/${session.id}`, { method: 'DELETE', body: { revision: session.revision }, signal });
  notify();
  return true;
}

/** 확인 없이 차례로 삭제한다(호출한 쪽이 이미 한 번 확인했다). 막힌 것(위임 관계·다른 화면에서 바뀜)은 건너뛰고 센다. */

/** "3분 전", "2시간 전" 같은 상대 시각. 입력은 초 단위 epoch. */
export function agoLabel(seconds) {
  if (!seconds) return '';
  const diff = Math.max(0, Date.now() / 1000 - seconds);
  if (diff < 60) return t('방금 전');
  if (diff < 3600) return `${Math.floor(diff / 60)}${t('분 전')}`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}${t('시간 전')}`;
  if (diff < 86400 * 30) return `${Math.floor(diff / 86400)}${t('일 전')}`;
  return new Date(seconds * 1000).toLocaleDateString();
}

/**
 * 카탈로그가 기록하는 실행 상태를 사용자 문구와 다음 동작으로 바꾼다.
 * 서버가 실제로 쓰는 값: never_started(런타임 없음) · running · unknown(tmux 조회 불완전) · stopped.
 * attached=false인 running은 서버는 실행 중으로 아는데 현재 tmux 목록에 아직 안 보이는 경우다.
 */
export function executionStatus(session, attached = false) {
  if (session.archived) return { label: t('보관됨'), tone: 'idle' };
  if (session.ended != null || session.execution_state === 'stopped') return { label: t('실행 종료됨'), tone: 'idle' };
  switch (session.execution_state) {
    case 'never_started': return { label: t('아직 실행 전'), hint: t('이 세션은 아직 한 번도 실행되지 않았습니다'), tone: 'idle' };
    case 'running': return attached ? { label: t('실행 중'), tone: 'ok' }
      : { label: t('연결 확인 중'), hint: t('실행 중으로 기록돼 있지만 터미널 목록에는 아직 없습니다'), tone: 'warn', recheck: true };
    case 'starting': return { label: t('시작하는 중'), tone: 'warn' };
    case 'stopping': return { label: t('종료하는 중'), tone: 'warn' };
    case 'conflicted': return { label: t('식별자 충돌'), hint: t('같은 이름의 다른 실행과 겹칩니다. 터미널에서 직접 확인하세요'), tone: 'bad' };
    default: return { label: t('상태 확인 필요'), hint: t('터미널(tmux) 상태를 읽지 못해 종료 여부를 확정하지 못했습니다'), tone: 'warn', recheck: true };
  }
}

export async function recheckCatalog({ signal } = {}) {
  const result = await historyApi('/api/session-catalog/reconcile', { body: {}, signal });
  notify();
  return result;
}

/** 종료됐지만 연결된 대화가 없는 세션(대화 연결 기록이 생기기 전에 끝난 과거 기록). */
export function isLegacy(session) {
  return session.ended != null && !session.archived && !session.resume_conversation_id;
}

/** 순서대로 보관한다. 다른 화면에서 바뀐 세션(revision 충돌)은 건너뛰고 개수만 센다. */
