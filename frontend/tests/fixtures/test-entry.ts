// N18 — 테스트가 `vite build --mode test`로 한 번에 뽑아 쓰는 배럴.
// tests/helpers/vm-esm.js는 .ts/.tsx를 직접 못 읽으므로(TS/JSX 변환 필요),
// 검사 대상 TS 모듈을 여기 모아 실제로 컴파일한 뒤 그 산출물을 jsdom에
// 로드한다. 새 .ts/.tsx를 테스트하려면 여기에 re-export만 추가하면 된다.
export { mountSmoke } from './smoke.js';
export { SCHEMA as SETTINGS_SCHEMA } from '../../js/core/settings.js';
export {
  buildHudChips, formatResetsIn, formatRate, formatClock, HUD_KINDS, PINNED_HUD_KINDS, ALERT_HUD_KINDS, DEFAULT_HUD_LAYOUT, parseHudLayout, serializeHudLayout,
  sameHudLayout, hudZoneOf, moveHudKind, stepHudKind,
} from '../../js/shell/hud-data.js';
export {
  formatRelativeTime, formatDuration, rowTimeText, turnDurationSec, statusSentence, stateKeyword, defaultRailCollapsed,
  buildRailLists, readRailPrefs, RAIL_PREF_DEFAULTS, ATTENTION_SHOW_KEY, ATTENTION_COLLAPSED_KEY, originShowKey,
  HIDEABLE_ORIGINS, normalizeOrigin, originLabel, normalizeKind, normalizeBadge, rowMenuItems, rowSummary, renameViewGroup, runRowMenu,
  worktreeIconName, diffLabel, KIND_LABEL, BADGE_LABEL, normalizeShare, shareSentence, normalizeProfile, profileLabel,
  normalizeLineage, lineageLabel, kidsProgress, parseNameList,
  LINEAGE_KEY, encodeLineagePrefs,
  parseRailView, encodeRailView, toggleGroupCollapsed, parseRailSort, encodeRailSort, parseRailOrder, encodeRailOrder,
} from '../../js/shell/rail-data.js';
export { ringSvg, subBadge } from '../../js/shell/compact-mark.js';
export { logout, clearAppCache, pageAssetUrls } from '../../js/shell/app-session.js';
export { collectSessionRows } from '../../js/shell/rail-fetch.js';
export { mountRow, mountMenu, mountNativeChildren, mountHoverCard, mountSessionNode, mountRepoBranch } from './row-mount.js';
export { tilesOf, mountFleetTile, mountConversationItem, mountProjectEnded } from './row-mount.js';
export { normalizeShells, shellLabel, shellCounts } from '../../js/shell/bg-shells.js';
export {
  buildHoverCard, shortenPath, tildePath, NATIVE_MAX, KIDS_MAX, BODY_MAX_LINES,
} from '../../js/shell/rail-hover-card.js';
export { OPEN_DELAY as HC_OPEN_DELAY, CLOSE_GRACE as HC_CLOSE_GRACE, CARD_ID as HC_CARD_ID, cardText } from '../../js/shell/RailHoverCard.js';
export { canShareName } from '../../js/shell/rail-data.js';
export {
  parseQuery, fuzzyMatch, PLACEHOLDER, PREFIX_MODE, MODE_PREFIX, MODE_HINT,
  DEFAULT_COMMANDS, SETTINGS_COMMANDS, panelCommands,
} from '../../js/shell/palette-data.js';
export {
  splitGlobs, globParam, grepUrl, groupByFile, segments, hitColumn, summary, skippedLine, DEFAULT_OPTIONS as GREP_DEFAULTS,
} from '../../js/shell/grep-data.js';
export { changeTouches } from '../../js/shell/GrepView.tsx';
export {
  buildSettingEntries, matchSettingEntry, stepSettingValue, formatSettingValue, SECTION_META, RAIL_TOGGLES, FOCUS_ITEMS,
} from '../../js/panels/settings/index-data.js';
export { estimateCols, cursorClass, SAMPLE_LINES, resolveSkin, MONO_ADVANCE } from '../../js/panels/settings/preview-data.js';
export { mountPalette } from '../../js/shell/Palette.tsx';
export {
  buildHostMenu, resolveActiveHost, hostDetail, reasonLabel, LOCAL_HOST,
} from '../../js/shell/host-data.js';
export {
  deleteWorktreeRow, fetchDiffCount, diffCountStale, cachedDiffCount, createDiffWatcher, msUntilDiffRefresh,
} from '../../js/shell/rail-fetch.js';
export {
  ACTIVITIES, TOOL_ACTIVITIES, availableActivities, activityById, activityByPanelId, badgeTip, stepActivityIndex,
} from '../../js/shell/activity-data.js';
export { mountActivityBar } from './activity-bar-mount.js';
export {
  ACTIVITY_IDS, BOTTOM_IDS, FIXED_ACTIVITY, parseActivityLayout, serializeActivityLayout, moveActivity, stepActivity,
  setActivityHidden, orderedActivities, bottomOrderOf, isDefaultActivityLayout,
} from '../../js/shell/activity-layout.js';
export { mountWorkbench } from '../../js/shell/Workbench.tsx';
export { mountTitleBar, accessUrl } from '../../js/shell/TitleBar.tsx';
export { mountHud } from '../../js/shell/Hud.tsx';
export {
  keyOf, joinPath, parentOf, isUnder, relToAbs, toEntries, dirFromListing, appendPage, flattenPrefetch, changedNames,
  removedDirs, compileFilter, flatten, FlattenCache, reuseRows, windowRange, scrollToReveal, rowHeight, treeKey,
  typeahead, focusable, fmtSize, emptyDir, OVERSCAN,
} from '../../js/files/tree-model.js';
export { TreeStore } from '../../js/files/tree-store.js';
export { mountFileTree } from '../../js/files/mount.tsx';
export { mountFocus, edgeDelayMs, shouldShowHint, insideReveal, EDGE_CHROME } from '../../js/shell/Focus.tsx';
export { buildRepoTree, flattenRows, moveInOrder, orderKey, OUTSIDE_KEY } from '../../js/shell/repo-tree.js';
export { MARKS_KEY, MARKS_MAX, MARK_ICONS, MARK_COLOR_NAMES, MARK_COLORS, markIconLabel, markColorLabel, parseRepoMarks, encodeRepoMarks, withMark, markOf, markIconHtml, markStyle } from '../../js/shell/repo-marks.js';
export { nodeLine, kidLabel } from '../../js/shell/rail-data.js';
export { normalizeHome } from '../../js/shell/rail-fetch.js';
export { sessionLines, kidLines, worktreeLines, afterLines } from '../../js/shell/RepoBranch.js';
export { groupConversations } from '../../js/shell/ArchiveView.js';
export { onSheetKeyDown } from '../../js/shell/sheet-keys.js';
export { repoChoices, filterChoices, projectChoices, openNewSessionMenu } from '../../js/shell/NewSessionMenu.js';
