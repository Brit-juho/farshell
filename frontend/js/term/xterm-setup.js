// xterm 인스턴스 생성 + 애드온(fit/search/unicode11/webgl|canvas) + a11y 배선.
// F4에서 addSession(구 terminal.js :646-861 부근)에서 분리. term.open() 이후에만
// 가능한 배선(GPU 렌더러·복사/링크/터치)까지 여기서 끝내고 {term, fitAddon,
// searchAddon, wrapper}를 반환한다 — 나머지(WS 연결·탭 DOM)는 session.js가 조립.
import { get as setting, has as hasSetting } from '../core/settings.js';
import { isMobile, _isCoarsePointer, TERM_LONGPRESS_MOVE_PX } from '../core/env.js';
import { wireClipboard } from './selection.js';
import { wireLinks } from './links.js';
import { getVtXtermFont, getVtXtermTheme } from '../theme.js';
import { adoptWrapper } from '../layout/surface.js';
import { t } from '../core/i18n.js';

// M6: 핀치로 조절한 폰트 크기가 있으면 그걸 기본값으로 — 없으면 기존 규칙.
// touch.js의 _setGlobalFontSize도 같은 상한/하한을 쓰므로 여기서 export해 공유한다
// (터치와 xterm-setup 양쪽에서 각자 선언하면 값이 어긋날 위험이 생긴다).
export const FONT_MIN = 8, FONT_MAX = 28;
// S2: 설정 스토어 경유(스토어가 부팅 시 옛 `vt_font_size` 키에서 1회 이관한다).
// **세션을 만들 때마다 평가한다** — 모듈 평가 시점의 상수로 두면, 캐시가 없는
// 기기에서 서버 설정이 도착하기 전에 이 파일이 로드되면서 값이 기본값으로
// 굳어버린다(실브라우저 검증에서 실제로 재현: 서버엔 22가 저장돼 있는데 그
// 기기에서만 14로 떴다).
// 사용자가 한 번도 바꾼 적이 없으면 기기별 기본(모바일 12 / 데스크톱 14)을
// 쓴다 — 이 "명시 값이 없을 때만 기기별 기본"은 스키마의 단일 기본값으로는
// 표현할 수 없어서 hasSetting()으로 구분한다.
function currentFontSize() {
  if (hasSetting('terminal.fontSize')) {
    const v = setting('terminal.fontSize');
    if (v >= FONT_MIN && v <= FONT_MAX) return v;
  }
  return isMobile ? 12 : 14;
}

// P1: addon-canvas.min.js를 WebGL이 없거나 실패했을 때만 동적으로 불러와
// term에 붙인다. 여러 세션이 동시에 이 경로를 타도 스크립트는 한 번만 로드.
let _canvasAddonLoading = null;
function _ensureCanvasAddon(term) {
  if (window.CanvasAddon) {
    try { term.loadAddon(new CanvasAddon.CanvasAddon()); } catch (_) {}
    return;
  }
  if (!_canvasAddonLoading) {
    _canvasAddonLoading = new Promise((resolve) => {
      const s = document.createElement('script');
      s.src = '/static/vendor/addon-canvas.min.js';
      s.onload = resolve;
      s.onerror = resolve; // 실패해도 DOM 렌더러로 계속 동작(기능 저하만)
      document.head.appendChild(s);
    });
  }
  _canvasAddonLoading.then(() => {
    if (window.CanvasAddon) {
      try { term.loadAddon(new CanvasAddon.CanvasAddon()); } catch (_) {}
    }
  });
}

export function createXtermInstance(id) {
  const term = new Terminal({
    cursorBlink: true,
    macOptionIsMeta: setting('terminal.optionMode') === 'meta',
    // xterm 기본값(1000)은 서버 재접속 복원 예산(최대 256KB, server/pty_manager.py
    // SCROLLBACK_MAX_BYTES)에 비해 작아, 일반 텍스트 위주 세션에서는 서버가 보낸
    // scrollback 상당수가 도착 즉시 버려진다. 그래서 2000으로 올렸다.
    scrollback: 2000,
    // [P8] 스크롤 애니메이션을 끈다(0 = 즉시). 터미널에서 스크롤은 "읽던 자리를
    // 찾는" 조작이라, 부드럽게 미끄러지는 동안 글자가 흐르면 오히려 눈이 따라가지
    // 못한다. 원격(터널 너머)에서는 그 애니메이션이 입력 반응까지 늦어 보이게
    // 만든다. 기본값은 0이지만 **명시한다** — xterm 기본값이 바뀌어도 이 판단이
    // 유지되게(scrollback: 2000을 명시한 것과 같은 이유).
    smoothScrollDuration: 0,
    fontSize: currentFontSize(),
    fontFamily: getVtXtermFont(),
    theme: getVtXtermTheme(),
    allowProposedApi: true,
    // ⚠ screenReaderMode는 매 write마다 접근성 hidden DOM/live-region을 유지한다.
    // 2026-07-09 CDP 실측 당시엔 동일 출력에 힙 증가가 ~8배(+1.6MB→+13.6MB)로
    // 기록돼 기본 off로 뒀었는데, M3 작업 중(2026-09-02) 같은 방식으로 재실측하니
    // 재현되지 않았다(접근성 DOM 노드 수가 출력량과 무관하게 고정폭 유지, GC 후
    // 힙도 on/off 비슷한 수준으로 수렴 — xterm.js 벤더 버전이 그 사이 바뀐 것으로
    // 추정, 다만 스트리밍 순간의 힙 스파이크는 on 쪽이 더 컸다). 이걸 감안해
    // 터치 기기(롱프레스 텍스트 선택이 필요한 쪽)는 기본 on, 데스크톱(마우스
    // 드래그 선택이 이미 되는 쪽)은 기본 off로 절충 — 순간 스파이크 리스크를
    // 필요한 쪽에만 감수시킨다. S2: 설정 `a11y.screenReader`로 양쪽 다 강제
    // override 가능(auto=위 기본 규칙, on/off=강제). 옛 `vt-a11y` 키는 스토어가
    // 이관한다 — 이 설정은 S4에서 **처음으로 UI에 노출**된다(그전엔 값을 바꿀
    // 방법이 콘솔뿐이었다).
    screenReaderMode: (() => {
      const v = setting('a11y.screenReader');
      if (v === 'on') return true;
      if (v === 'off') return false;
      return _isCoarsePointer();
    })(),
  });
  const fitAddon = new FitAddon.FitAddon();
  term.loadAddon(fitAddon);
  const searchAddon = new SearchAddon.SearchAddon();
  term.loadAddon(searchAddon);
  // 이모지 등 wide 문자 폭 계산을 최신 유니코드로 전환 — 없으면 xterm.js 기본값(V6
  // 테이블)이 최근 이모지를 좁은 문자(1칸)로 오판해, 폰트가 실제로는 2칸 너비로
  // 그리면서 다음 글자와 겹쳐 보인다(원격 웹 터미널에서만 발생, 로컬 Terminal.app/
  // iTerm2는 자체 폰트 렌더러라 폭 판정과 렌더링이 항상 일치해 영향 없음).
  if (window.Unicode11Addon) {
    term.loadAddon(new Unicode11Addon.Unicode11Addon());
    term.unicode.activeVersion = '11';
  }

  // 각 세션에 고유 wrapper div 생성. 2026-09-18부터 이 wrapper는 자기가 보이는
  // **pane 안에 실제로 들어간다**(.vt-pane-body의 자식) — 그전까지는 #vt-surface
  // 라는 별도 절대좌표 레이어에 영구히 붙어 있고 transform으로만 자리를
  // 흉내냈다. 왜 바꿨는지는 layout/surface.js 상단 주석에 실측과 함께 있다.
  // 배치되기 전에는 대기실(#vt-term-stage)에 머문다 — term.open()이 셀 크기를
  // 재려면 DOM에 붙어 있어야 해서, 어디에도 배정되지 않은 순간에도 부모가
  // 필요하다. 크기는 CSS가 맡는다(부모를 100% 채운다).
  const wrapper = document.createElement('div');
  wrapper.id = `term-${id}`;
  wrapper.setAttribute('role', 'tabpanel');
  wrapper.setAttribute('aria-labelledby', `tab-${id}`);
  adoptWrapper(id, wrapper);

  term.open(wrapper);

  // ── 유령 스크롤바 15px 회수 ────────────────────────────────────────────
  // FitAddon은 칸 수를 이렇게 센다(vendor/addon-fit.min.js):
  //     availableWidth = 부모폭 - padding - viewport.scrollBarWidth
  // 그리고 xterm의 Viewport 생성자는 그 값을 이렇게 잡는다:
  //     scrollBarWidth = viewportEl.offsetWidth - scrollAreaEl.offsetWidth || 15
  //
  // 우리는 스크롤바를 CSS로 숨긴다(10-shell.css의 `.xterm-viewport`에
  // `scrollbar-width:none` + `::-webkit-scrollbar{display:none}`). 그러면 저 뺄셈이
  // **정확히 0**이 되는데, 자바스크립트의 `0 || 15`는 15다 — 숨겼기 **때문에**
  // 15px짜리 유령 스크롤바가 생기는 셈이다. 그 15px은 아무것도 안 그려지면서
  // 마지막 글자와 분할선 사이의 빈 띠로 남는다.
  //
  // 실측(1440×900, 2분할): wrapper 576px · 셀 8px · 스크롤바 실제 0px인데
  // scrollBarWidth는 15 → available 561 → cols 70(560px). 눈에 보이는 잔여 16px
  // 중 **15px이 이것**이고 진짜 셀 양자화는 1px뿐이었다. 0으로 되돌리면
  // 576/8 = 72칸이 그대로 들어가 잔여가 0이 된다.
  //
  // 생성자에서 한 번만 계산되는 값이라(위 vendor 코드가 콤마 초기화 목록 안에
  // 있다) 여기서 한 번 덮어쓰면 유지된다. 내부 API라 낙관하지 않고 감싼다 —
  // 실패해도 예전 동작(15px 손해)으로 돌아갈 뿐이다.
  try {
    const vp = term._core && term._core.viewport;
    if (vp && vp.scrollBarWidth) vp.scrollBarWidth = 0;
  } catch (_) { /* 내부 구조가 바뀌면 조용히 포기한다 */ }

  // 모바일 소프트 키보드의 자동수정/자동대문자/맞춤법을 끈다. xterm은 입력을
  // 숨은 textarea(.xterm-helper-textarea)로 받는데, iOS/Android IME는 여기에도
  // 평문 규칙을 그대로 적용한다 — `git`을 `Git`으로, `--force`를 `—force`(em
  // dash)로, 경로를 단어로 고쳐버린다. 셸 입력에서는 전부 오작동이므로 끈다.
  // xterm이 만든 요소라 옵션으로 못 주고, open() 이후에 직접 붙여야 한다.
  const helper = wrapper.querySelector('.xterm-helper-textarea');
  if (helper) {
    helper.setAttribute('autocorrect', 'off');
    helper.setAttribute('autocapitalize', 'off');
    helper.setAttribute('autocomplete', 'off');
    helper.setAttribute('spellcheck', 'false');
  }

  // 선택 모드에서 접근성 텍스트를 길게 누르면 xterm이 숨은 textarea를 다시
  // focus할 수 있다(Android Chrome 실기기에서 재현). 이벤트 전파를 막으면
  // 브라우저의 선택 핸들까지 사라지므로, focus가 돌아온 경우에만 즉시 해제한다.
  wrapper.addEventListener('focusin', (e) => {
    if (!wrapper.classList.contains('vt-term-select-mode') || e.target !== helper) return;
    helper.blur();
    try { navigator.virtualKeyboard?.hide?.(); } catch (_) {}
  });

  // M5: xterm은 접근성 텍스트 레이어(.xterm-accessibility)에 기본
  // pointer-events:none을 건다 — 스크린리더가 "읽기만" 하도록 캔버스 위에 투명
  // 오버레이로만 존재하고, 실제 마우스/터치는 그 밑 캔버스로 그대로 통과시키기
  // 위해서다. 문제는 브라우저가 롱프레스 같은 네이티브 제스처의 히트타깃을
  // touchstart 시점에 한 번 확정한다는 것 — 롱프레스가 감지된 "다음에" JS로
  // pointer-events를 켜면 이미 늦어 텍스트 레이어가 대상이 될 수 없다. 그래서
  // 터치 기기(screenReaderMode가 켜진 쪽과 동일 조건)에서는 애초에 상시 켜둔다.
  // 대신 평소 짧은 탭(포커스/tmux 마우스 트래킹 클릭)까지 이 레이어가 가로채지
  // 않도록, 탭 하나는 밑 캔버스로 합성 이벤트를 만들어 그대로 전달한다.
  if (term.options.screenReaderMode && _isCoarsePointer()) {
    const a11yLayer = wrapper.querySelector('.xterm-accessibility');
    if (a11yLayer) {
      a11yLayer.style.pointerEvents = 'auto';
      let _tapStart = null; // {x,y} — 꾹 눌러 선택·드래그로 번진 탭은 전달하지 않는다
      // 탭 하나는 아래 합성 클릭으로 이미 전달한다. 그런데 브라우저도 손가락을 뗀 뒤 같은 자리에 진짜
      // mousedown/mouseup/click을 한 번 더 보내(여기 레이어가 대상) xterm에는 클릭이 연달아 두 번 들어간다.
      // tmux(mouse on)는 이를 더블클릭으로 읽어 단어를 선택하고 OSC52로 복사한다 — 짧은 탭만 해도 복사되던
      // 원인(2026-12-22 실측: 탭 1번에 합성 3개 + 진짜 3개). 합성을 보낸 직후의 진짜 마우스 이벤트만 버린다.
      let _swallowUntil = 0;
      for (const type of ['mousedown', 'mouseup', 'click']) {
        a11yLayer.addEventListener(type, (e) => {
          if (!e.isTrusted || performance.now() > _swallowUntil) return;
          e.stopImmediatePropagation();
          e.preventDefault();
        }, true);
      }
      a11yLayer.addEventListener('pointerdown', (e) => {
        if (wrapper.classList.contains('vt-term-select-mode')) return;
        _tapStart = { x: e.clientX, y: e.clientY };
      });
      a11yLayer.addEventListener('pointerup', (e) => {
        if (wrapper.classList.contains('vt-term-select-mode')) { _tapStart = null; return; }
        const s = _tapStart; _tapStart = null;
        if (!s) return;
        const moved = Math.hypot(e.clientX - s.x, e.clientY - s.y);
        // 꾹 눌러 선택(term/touch-select.js, TERM_LONGPRESS_MS)이 켜지기 전에
        // 8px 안쪽에서 뗐으면 누른 시간과 상관없이 "탭"으로 보고 캔버스로 합성
        // 클릭을 전달한다. 선택이 켜졌으면 위의 vt-term-select-mode 검사에서
        // 이미 걸러진다. 시간으로 따로 자르지 않는 이유: 메인 스레드가 바빠
        // 선택 타이머가 늦게 돌면 "1초는 지났는데 선택은 아직" 순간이 생기고,
        // 그때 떼면 탭도 선택도 안 되는 빈 구간이 된다(2026-11-28 실측).
        if (moved > TERM_LONGPRESS_MOVE_PX) return;
        // S4: 이 동작은 지금까지 **끌 방법이 없었다**(계획서 §3 「마우스 · 선택」).
        // 설정에서 끄면 탭이 앱으로 전달되지 않고 브라우저 기본 동작만 남는다.
        // 매 탭마다 읽는 이유: 설정이 바뀌면 다음 탭부터 바로 적용돼야 하고,
        // 이 리스너는 세션 수명 내내 살아 있기 때문이다.
        if (!setting('mouse.touchTapToApp')) return;
        a11yLayer.style.pointerEvents = 'none';
        const target = document.elementFromPoint(e.clientX, e.clientY);
        a11yLayer.style.pointerEvents = 'auto';
        if (!target) return;
        _swallowUntil = performance.now() + 700;
        // mousemove가 먼저다 — xterm은 링크(term/links.js의 파일 경로·URL)를
        // "마우스를 올렸을 때" 찾아 두고 mouseup에서 실행한다. 이걸 빼면 탭으로는
        // 링크가 절대 잡히지 않는다(2026-09-29, 폰에서 경로를 눌러도 안 열리던 원인).
        for (const type of ['mousemove', 'mousedown', 'mouseup', 'click']) {
          target.dispatchEvent(new MouseEvent(type, {
            bubbles: true, cancelable: true, view: window,
            clientX: e.clientX, clientY: e.clientY, button: 0,
          }));
        }
      });
    }
  }

  // GPU 렌더러 — 기본 DOM 렌더러는 활발한 스트리밍(TUI 등)에서 매 write마다 DOM
  // 노드를 갱신해 CPU/메모리 비용이 크다. WebGL 우선, 실패(GPU/드라이버 미지원 또는
  // context-lost) 시 Canvas로, 그마저 실패하면 DOM 그대로 유지한다(기능 저하 없음,
  // 성능만 낮음). WebGL/Canvas addon은 term.open() '이후'(DOM 부착 후)에만 로드 가능.
  // P1: addon-canvas.min.js(95KB)는 static <script>로 미리 안 실어둔다 — WebGL은
  // 대부분의 환경에서 성공해 실제로는 거의 안 쓰이므로, WebGL이 없거나 실패했을
  // 때만 동적으로 불러온다(_ensureCanvasAddon). DOM 렌더러로 잠깐 시작했다가
  // 로드 완료 시 Canvas로 업그레이드되는 것뿐이라 기능 저하는 없다.
  // 대기실에 있는(안 보이는) 세션은 WebGL을 반납한다 — 브라우저의 WebGL 컨텍스트 한도
  // (16개 안팎)와 공유 글자 캐시 부담을 "전체 세션 수"가 아니라 "보이는 칸 수"로 줄인다.
  // surface.js가 대기실로 보낼 때 detach, pane에 올릴 때 attach를 부른다.
  // 터미널 인스턴스와 스크롤백은 그대로 둔다(애드온만 뗀다).
  let webgl = null;
  let lost = false; // context loss로 Canvas로 내려간 상태 — 보이는 동안엔 WebGL을 다시 시도하지 않는다
  term.vtGpu = {
    attach() {
      if (webgl || lost) return;
      try {
        // P2: dispose만 하면 DOM 렌더러로 추락한다 — 한 단계 아래인 Canvas로 내려간다.
        const w = webgl = new WebglAddon.WebglAddon();
        w.onContextLoss(() => { lost = true; webgl = null; try { w.dispose(); } catch (_) {} _ensureCanvasAddon(term); });
        term.loadAddon(w);
      } catch (_) { _ensureCanvasAddon(term); }
    },
    detach() { // 다시 보일 때 새 컨텍스트로 처음부터 시도한다
      lost = false;
      try { webgl.dispose(); } catch (_) {}
      webgl = null;
    },
  };
  // 처음엔 대기실에 있으므로 붙이지 않는다 — 첫 배치(setPlacement→_mount)가 붙인다.
  // 배치 경로를 안 타는 환경에서도 렌더러가 비지 않도록 부모가 pane이면 바로 붙인다.
  if (wrapper.closest('.vt-pane-body')) term.vtGpu.attach();

  // 복사(자동복사/우클릭/단축키) · 붙여넣기 · 이미지 붙여넣기 배선
  wireClipboard(id, term, wrapper);

  // T4: 출력 속 URL·파일 경로 자동 링크화 — URL은 새 탭, 경로는 코드 뷰어로.
  wireLinks(id, term);

  // 모바일 터치 스크롤 (tmux mouse on 이면 xterm이 터치를 앱으로 넘겨 스크롤이 죽는다)
  if (_isCoarsePointer() || navigator.maxTouchPoints > 0) {
    Promise.all([import('./touch.js'), import('./touch-select.js')]).then(([scroll, select]) => {
      if (!wrapper.isConnected) return;
      scroll.wireTouchScroll(id, term, wrapper);
      select.wireTouchSelect(id, term, wrapper);
    }).catch(() => window.showToast?.(t('터치 입력을 불러오지 못했습니다. 화면을 새로고침하세요.'), 'warn'));
  }

  // 모바일 텍스트 선택 — 꾹 눌러 단어를 고르고 핸들로 넓힌다(term/touch-select.js
  // 머리말 — xterm 자신의 선택 모델만 쓰는 이유). wireTouchScroll처럼 터치가
  // 없는 기기에서는 pointerType 검사로 조용히 아무 일도 안 한다.

  return { term, fitAddon, searchAddon, wrapper };
}
