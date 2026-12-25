# PB-1801 · Board interaction checks

The board opens on the first populated column in work order, starting with
in-progress tasks. On an empty project it shows Backlog and the first task
field. Enter keeps that field available and Escape closes it. Returning from a
desktop layout or changing filters recalculates the mobile position. Manual
swipes and card moves within the same view retain the user's position.

On desktop, **Collapse empty columns** is stored on the device. Manual column
choices take precedence and an open composer stays visible. Compact display
reduces card padding and column widths for a fine pointer. Touch targets stay
large. A search with no results provides a single clear-filters action.

The board and tab strip honor the motion setting and system preference.
Escape, loss of window focus or unmounting cancels a pending drop during its
landing animation.

## Verification

From `apps/web`, run `node node_modules/vitest/vitest.mjs run src/pages/boardModel.test.ts src/pages/boardFlow.test.ts`
for ordering and filtering. The focused run passed 11 tests. With the E2E stack
from [TESTING.md](TESTING.md), run `npm run test:e2e -- board-responsive.spec.ts board.spec.ts mobile.spec.ts`
for the browser regressions.

Local Chromium checks used a Vite development server and synthetic project
data. At 1280 px the filters and help occupied one row. Repeated switches to
375 and 390 px aligned the visible column and current tab on an empty project,
a populated project and a combined board. With reduced motion all observed
board and tab scroll calls were instant. With motion enabled a cancelled landing
made zero writes and a completed drop made one write to the stub client.

## PB-1901 · Mobile board and planning

The board reserves both fixed mobile bars and safe areas. Short landscape
screens keep document scrolling and sufficient space below the last task.
Filter feedback, count updates and the first four cards in each column use
short transitions subject to the existing motion preference.

The planning view centres the current day when opened or resized. The
**Today** button returns to it after horizontal scrolling. An empty timeline
keeps its explanation in view. Long undated task titles wrap on a phone.

In Chromium at 375 × 812 with synthetic fixtures, a wheel scroll and tap on
**Toon nog** revealed the final card. Its lower edge was at 726 px, above
navigation at 752 px, and the task link opened. The empty message remained
between x = 26 and x = 349 during horizontal scrolling. **Vandaag** returned
the marker to x = 187. The board and timeline model tests passed (17 tests).
Run `npm run test:e2e -- board-responsive.spec.ts` with the authenticated
stack to repeat these checks using persisted projects.
