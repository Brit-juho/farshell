// 「이 화면이 지금 어느 세션을 보고 있는가」를 서버에 알린다 — 승인 대기 푸시 억제의 근거.
//
// 서버(server/waiting_push.py)는 어떤 화면이 그 세션을 **보이는 채 · 초점을 가진 채 · 최근 180초 안에 입력이 있었다**
// 고 알렸을 때만 승인 대기 푸시를 생략한다. 숨은 탭 · 초점 없는 창 · 자리를 비운 화면은 보고 있지 않은 것이다
// (예전엔 알림 소켓 하나만 붙어 있어도 모든 푸시가 막혔다). 모르면 서버는 보낸다.
//
// 실어 보내는 값: `focused`(document.hasFocus), `session`(활성 칸의 로컬 tmux 세션 이름 — 원격 칸이면 null),
// `idle_ms`(마지막 키 · 포인터 · 터치 · 휠 입력 뒤 경과 ms). `/ws-workspace`의 기존 visibility 메시지에 합쳐 보낸다
// (core/workspace-ws.js). 입력 중에는 최대 REPORT_MIN_MS에 한 번, 초점 · 활성 세션이 바뀌면 바로 보낸다.
import { setVisibilityExtra, reportPresence } from './workspace-ws.js';
import { activeSession, subscribe as storeSubscribe } from './store.js';
import { hostOfSession, LOCAL_HOST } from '../term/host-view.js';

export const REPORT_MIN_MS = 30000;

let _lastInput = Date.now();   // 페이지를 막 연 것도 사람이 있다는 신호다
let _lastReport = 0;
let _lastSession;
let _lastFocused;

export function activeTmuxSession() {
  const s = activeSession();
  if (!s || hostOfSession(s) !== LOCAL_HOST) return null;
  return typeof s.tmuxName === 'string' && s.tmuxName ? s.tmuxName : null;
}

function _focused() {
  try { return !document.hidden && document.hasFocus(); } catch (_) { return false; }
}

export function presenceSnapshot(now = Date.now()) {
  return { focused: _focused(), session: activeTmuxSession(), idle_ms: Math.max(0, now - _lastInput) };
}

function _report() {
  _lastReport = Date.now();
  _lastSession = activeTmuxSession();
  _lastFocused = _focused();
  reportPresence();
}

function _onInput() {
  const now = Date.now();
  _lastInput = now;
  if (now - _lastReport >= REPORT_MIN_MS) _report();
}

function _onChange() {
  if (activeTmuxSession() !== _lastSession || _focused() !== _lastFocused) _report();
}

let _started = false;
export function startPresence() {
  if (_started) return;
  _started = true;
  setVisibilityExtra(() => presenceSnapshot());
  const opts = { capture: true, passive: true };
  for (const ev of ['keydown', 'pointerdown', 'touchstart', 'wheel']) window.addEventListener(ev, _onInput, opts);
  // 창으로 돌아온 것도 사람이 있다는 신호다.
  window.addEventListener('focus', () => { _lastInput = Date.now(); _report(); });
  window.addEventListener('blur', _report);
  storeSubscribe(_onChange);
}

startPresence();
