# Daily work (PB-1801 through PB-1804)

The board follows the active column after resizing and respects reduced motion during scrolling. Empty columns can be collapsed together. For the dashboard and task panel see [Daily work](DAILY.md) and [Task inspection](TASK_INSPECTION.md).

My work groups accessible open tasks by assignment, deadline, blocker, review status or workload. The calendar is a dated agenda with undated work last. Workload counts open tasks per person. Recent links resolve saved identifiers against the current workspace. Use the sidebar, More on phones or the command palette. Project settings return to the original project view and filters. A resizing tab strip reveals the current tab.

Run the authenticated and mobile suites including context, daily, board-responsive and task-pane. Check both bundle budgets with OIDC enabled. The production build targets ES2022 and uses Terser. The size baselines were rebaselined once in PB-1607: the startup ceiling is lower after Settings left the startup bundle and react-router uses its production build; the total ceiling absorbs the chunk overhead of that split and the features through PB-2001.

# UX design

This first part describes the design in use since 1.3 (PB-1701 to PB-1706). What follows under "Earlier phases" is kept as history: rules about behaviour there (saving, errors, member names, quick add) still hold, descriptions of pages and looks do not.

## The idea
ProjectBoard is a calm working tool: plain sheets in a dark green frame, thin lines, and colour only where it says something. Managing projects is the subject, and the board is where it happens. What works in the background (repositories, integrations, AI agents, verification) is set up per project and has no page of its own in the menu.

## Places
| Place | What it is for |
| --- | --- |
| Today `/w/:wid` | One sentence with the state of things, up to four cards per column (late, stuck, waiting for review, ready to pick up), and every project as a card. A task shows once, under its most pressing reason; the number above a column counts all of them and links to the board with that filter. |
| Board `/w/:wid/board` | All projects on one board, the most urgent card first. Filters live in the address and can be saved as a view. |
| Projects `/w/:wid/projects` | Every project as a card with its progress as one thin bar. |
| Project `/w/:wid/p/:pid` | The same tasks as a board, a timeline (`?view=plan`) or a table (`?view=table`). A task opens in a panel next to it. |
| Project settings | General, connections, verification, repeats, import and export. |
| Workspace settings | Appearance, members, templates, account. |

With more than ten projects, the menu and Today show favourites, projects with tasks and the one you were in last; Projects gives the others a small tile (`projectOrder.ts`). A workspace fed by a Git server can hold dozens of projects without a task.

Old addresses (`/focus`, `/inbox`, `/roadmap`, `/verification` and so on) redirect; see `legacyPath` in `routes.ts`.

## Board
- Drag with a mouse or pen after a few pixels, with a finger after holding the card for a moment, so swiping still scrolls. A gap shows where the card lands, the board and the column scroll along near an edge, Escape puts the card back, and a toast offers Undo.
- Keyboard: arrows walk over the cards, Alt with arrows takes the card along.
- The plus in a column opens a field in that column; Enter adds and keeps the field open. An empty project starts with that field.
- A card shows its title and only what deviates: priority when it is not normal, deadline, blocked, checklist progress, comments and the person. The menu on the card changes column, priority, person and deadline without opening it.
- In a project, cards keep the order you give them. Over several projects there is no shared order, so urgency decides. The swimlane per project is gone: each project has its own board.
- On a phone one column fills the screen, starting where the work is; swipe or tap a name to go to the next.

## Look (PB-1706)
PB-1706 replaces the louder T-card look of PB-1705, which was never released: coloured bars on every card, a coloured page head, a lot of yellow. The frame and the logo stayed.

- **Frame** (`--rail`, class `on-rail`): dark green in both themes. `on-rail` redefines the ordinary colour tokens, so every control works on the frame unchanged. The page is a sheet in that frame.
- **Colour has a job.** One brand green (`--action` for primary buttons, `--primary` for links, focus and selection), status colours always next to an icon or text, and otherwise neutral. The yellow of the logo (`--mark`) only marks something new.
- **Project colours** `.pc-0` to `.pc-7` are muted and stay small: an 8 px mark on a task card, a 22 px chip in the menu and on a project card. They are derived from the project key, so a project looks the same for everyone, and always stand next to its name or key.
- **Cards**: white (or one step lighter in the dark), a one-pixel line and hardly any shadow. A task card reads from top to bottom: project and key, title, then only what deviates.
- **Type**: Instrument Sans, self-hosted, variable. Page titles 22 px, sections 15 px, text 14 px, details 12 to 13 px. Its space is narrow, so `word-spacing` is slightly open.
- **Controls**: lists and checkboxes have our own arrow and tick (`public/chevron.svg`, `check.svg`, `minus.svg`; the CSP allows files, not inline styles), so they look the same in every browser. Forced-colours mode gets the native checkbox.
- **Logo**: a P made of an upright and a yellow card sliding into its slot. Source in `ui/Logo.tsx`; `public/icon.svg`, `icon-maskable.svg` and `apple-touch-icon.png` are the same drawing.
- **Sign-in**: a quiet form on the left and a glimpse of the board on the right, in grey lines instead of invented tasks.
- **Themes**: light and dark are both complete, "system" follows the device. `tokens.test.ts` checks contrast, also on the frame and of text on every project colour; `a11y.spec.ts` runs axe on the main screens in both themes.
- **Motion** answers an action (a card settling, a panel opening). The glimpse on the sign-in page rises once. Reduced motion is respected.

# Earlier phases

Quiet premium Linear-inspired UI. Navigation Overview, Inbox, Focus, Projects, Tasks, Roadmap, Repositories, Agents, Activity, Templates, Settings. Project detail tabs tasks/context/decisions/repos/evidence/activity. Checklist, Kanban, roadmap, dependency view, split pane. Quick add, inline edit, bulk actions, undo, Ctrl+K, saved views, keyboard accessibility, responsive PWA, dark/light and compact mode. Palette dark #11141A, surface #1C222C, primary #638CE0, success #43B59A, warning #E0AD5C, critical #DC747D. Verify contrast and non-color status cues. Include loading, empty, offline, error and conflict states. No fake live metrics.

## Implementation (PB-1003, PB-1005)
- **Tokens** live in `apps/web/src/ui/tokens.css`: dark (default), light, and "system" (follows `prefers-color-scheme`), chosen in Settings and stored per browser. `tokens.test.ts` checks WCAG AA for text, status badges on their tint and input borders in both themes; dark `critical` is `#E5838B` (spec `#DC747D` failed AA on badge tints).
- **Density**: compact applies only to fine pointers; touch devices always get 44px controls.
- **Components** (`apps/web/src/ui/index.tsx`): Button (primary, secondary, destructive, ghost), Badge, StatusBadge and PriorityBadge (colour + Lucide icon + text), labelled Input/Select/Textarea/Checkbox (hidden labels only together with a placeholder), Combobox, Dialog, Drawer, Toast (confirmations only; errors stay inline), EmptyState, Skeleton, RelativeTime (relative text, exact time on hover) and DueDate (today/overdue as text).
- **Language**: English and Dutch, switchable in the top bar, on the sign-in screen and in Settings; the default follows the browser. Dates and numbers use en-GB / nl-BE in Europe/Brussels with a 24-hour clock. Catalogs are `apps/web/src/i18n/en.ts` and `nl.ts`; `i18n.test.ts` keeps their keys in step. Content from the backend is shown as stored.

## Task drawer (PB-1102)
- Order from top to bottom: title, the red "Blocked: <reason>" banner, why the task cannot start or be completed yet (each reason opens its tab), then the tabs.
- One place for planning: assignee, deadline and milestone are in the Details tab.
- Statuses the server would refuse are still listed, marked "(not possible yet)" and disabled, so the reason is visible before anyone tries.
- Errors appear inside the drawer, next to what failed, never behind it.

## Board (PB-1103)
- Cards show only key, title, priority, assignee initials and deadline. A click opens the task drawer on the board.
- Column heads read "In progress (4)"; each project has its own lane, sorted by name.
- Dragging highlights the target column and shows a line where the card will land. A move that the server refuses snaps back with the reason.
- Each list has its own empty state ("Nothing in your focus. Nice work!").

## Overview (PB-1104)
- Six stat tiles (label with icon, large number) that each open the matching filtered list. Blocked and Overdue turn red only when they are above zero.
- Panels: My focus today, Blocked (with the reason or "Waiting for WEB-0003"), Overdue, Waiting for review, Projects (progress bar, "8/50 completed · 16%", blocked and overdue counts), Recent activity. Each panel shows up to 8 items and a "Show all N" link to the full list, and has its own empty text.
- A workspace without projects shows only "No projects yet" with a link to create one; there are no placeholder numbers.

## Verification (PB-1301)
- The verification page shows release readiness, then the project **review queue** (pending evidence, oldest first, with a link to the task), then the criteria of the chosen task.
- A criterion is a card: description, status, required or optional, its evidence with submitter, decision and a collapsed review history. Actions (add evidence, attest, revise) are buttons that open one panel at a time instead of four inline forms.
- Approve, reject and revoke open a dialog that states the consequence and requires a reason; reject and revoke use a destructive confirm button. Cancel changes nothing.
- Attestation picks a linked repository from a select and a commit SHA from the synced commits (typing a SHA still works). Without linked repositories it links to the Repositories page. No UUID is typed anywhere.
- Items the current user cannot review say why (own submission or no reviewer role) instead of showing buttons that would fail.

## Activity, agents, integrations, repositories (PB-1302)
- Activity reads as a sentence: "Bob Builder heeft de taak gewijzigd · WEB-0001 Login fix", then the changed fields ("Status: Backlog → In uitvoering") and the relative time. The task links to its page. Bookkeeping-only updates are hidden. Opaque subjects never show: unknown ids read "Een gebruiker", system work "Systeem". The task drawer's history uses the same entries.
- Agents: each registered agent shows its name (or subject), permission badge and an inline form to rename it or change its permission; registering a new agent sits in a collapsed section. The audit trail names the agent, the action and the task by key, with a link.
- Integrations: per source the readable name, enabled state, failed count, last synchronization with its result, last event and waiting count (from `integration-health`). States, kinds and the generic processing error are translated; a task created from a proposal links by key.
- Repositories: repositories linked to the project come first in their own section; the workspace list below holds the rest. Import shows which page it is on and how many repositories it processed. Repository activity shows translated kind and state, the repository name and linked tasks by key.

## Command palette (PB-1303)
- Ctrl+K (or the Zoeken button) opens the palette with the field focused. It is an ARIA combobox: ↑/↓ move the highlighted option (wrapping), Home/End jump when the field is empty, Enter runs it, Esc closes and returns focus to the opener. Hover highlights, click runs. Options are at least 44 px high.
- Empty field: Actions (New task in the current project, Go to Focus), Recent (the last six projects, tasks and pages opened from the palette, ids only in `localStorage` per workspace, cleared on sign-out) and Switch project.
- While typing: matches first, grouped as Switch project, Tasks, Evidence, Repositories and Pages, then the actions, so Enter opens the best match. "New task: “…”" opens the project's task list with quick add prefilled and focused. Each group has a heading; no raw result types are shown.
- Status line: "Typ nog één teken…" for a one-letter query, "Zoeken…" while the search runs, "Niets gevonden voor “…”" when nothing matches. The separate Close button is gone; the dialog's own close button and Esc remain.
- Dialogs focus a field marked `data-autofocus` after `showModal()` (React's `autoFocus` fails on a closed `<dialog>`).

## Feedback states (PB-1304)
- Busy: no section or page is disabled while an action runs. The pressed button shows a spinner and `aria-busy`; Integrations tracks which button is busy, so other sources stay usable. Verification, Projects and Integrations no longer wrap content in a disabled `<fieldset>`. Lists that load show skeletons in their final place (projects, integrations, sync history, events).
- Offline: a banner under the top bar (`role="status"`, warning border and icon) while `navigator.onLine` is false: what you see may be out of date and changes are not saved. It disappears by itself when the connection is back. Changes made offline fail at once with the network error (mutations use `networkMode: "always"`) instead of waiting invisibly; a board move is put back.
- Success with Undo (toast, 10 s, button 44 px): task status in the drawer, board moves between columns, bulk changes in the table (one request per group of old values; no Undo when a selected task is not on the page), checklist item removed (comes back as a new item with the same text and state), repository unlinked (linked again), project archived (previous lifecycle status restored). After Undo a short "Ongedaan gemaakt" toast.
- Confirmation (dialog that names what is removed and what follows; focus starts on Cancel, so Enter never removes anything; Escape cancels; the dialog stays open with the error if removing fails): delete saved view, delete milestone, delete template. Revoke approval kept its PB-1301 dialog.
- Toasts render inside the innermost open modal dialog or drawer when there is one. A modal makes the rest of the page inert, so Undo would otherwise be unreachable behind a drawer. On narrow screens Undo and close move below the text.

## Member names (PB-1401)
- Every place that shows a person uses the shared member list (`useMembers`/`usePeople`): task table cells and filters, bulk change, the planning tab of the drawer, board avatars (initials from the name), the members list in Settings (agents marked "agent"), evidence submitter and reviewer, the review queue.
- When no name is known the subject is shown if it is readable; an opaque subject (hash or UUID) reads "Onbekende gebruiker". The member list is refreshed as soon as the signed-in user's name has been stored, so a first visit does not show the subject.
- The agents page still shows an agent's subject next to its name, as configuration detail.

## Members (PB-1402)
- Settings → Leden: every member by name with role; owners and admins get a role select and a remove button (with confirmation) per row, except for themselves, for owners when they are an admin, and for the last owner. "Wat mag elke rol?" explains the four roles.
- "Iemand uitnodigen": role and an optional name, then "Uitnodigingslink maken" shows the link once with "Link kopiëren" and its expiry. Open invitations are listed with role and expiry (or "verlopen") and can be revoked. "Toevoegen op OIDC-subject (geavanceerd)" is for existing accounts such as an agent's service account.
- `/invite#…`: after sign-in the page says which workspace and role the link gives, with "Uitnodiging aanvaarden"; already a member, or an invalid link, is said in plain words. Accepting opens the workspace.
- Signed in without any workspace: the empty state asks for an invitation link and shows the account ID an owner can add.

## Verification controls (PB-1403)
- Approve, reject and withdraw appear only where the server accepts them. On your own pending evidence the card says "Wacht op beoordeling door {namen}"; without reviewer rights it names the reviewers, or explains that an owner or admin must be invited. Evidence, attest and revise buttons follow the same rights.
- Approving asks for an optional note; rejecting and withdrawing need a reason. The only reviewer of a workspace may confirm their own evidence: the dialog says so, asks how it was checked, and the evidence then shows "Zelf bevestigd".

## Quick add (PB-1404)
- Tokens in Dutch or English: `!kritiek/!hoog/!normaal/!laag` (also `!critical…`, `!dringend`, `!1…!4`), `@naam` (full name, first name, unique start of a name or subject; case and accents ignored), `^vandaag/^morgen/^overmorgen`, `^maandag…^zondag` (the coming one), `^20/12`, `^20/12/2027`, `^2026-12-20`, `^+3d`, `^+2w`. Dates are computed in Europe/Brussels.
- Below the field: "Wordt toegevoegd als …" with title, priority, person and deadline; or "Niet begrepen, dus nog niet toegevoegd" listing each token with what to type instead. While a token is not understood, the add button is disabled and Enter does nothing. `\` before a word keeps it literally.
- One request creates task and plan; the text is cleared only after success, so pressing Enter again after an error cannot create a duplicate.

## Find by key (PB-1406)
- The command palette sends the current project along. A typed key or, inside a project, a task number shows a first group "Ga naar taak" with that task selected, so Enter opens it; "Nieuwe taak: …" stays last.

## Activity (PB-1407)
- Rows read as sentences with a name: "Rik Reviewer heeft de taak gewijzigd · WEB-0003 Titel", with the changed fields below (Status: Backlog → In uitvoering). The overview uses the same rows, with a link to the project, instead of "Gewijzigd taak".
- Unread entries have a dot and a "Als gelezen markeren" button; your own entries have neither. The sidebar badge shows "500+" style counts when the scan limit is reached.

## Board (PB-1408)
- The board shows the project chosen in the header. Choosing another project in the board's Project field changes the header too; "Alle projecten" is an explicit choice (`?project=all`). A link with `?project=<id>` makes that the header's project. Inbox, Focus and Mijn werk stay workspace-wide.
- Inbox and Geannuleerd start folded to a 56 px strip with a vertical label and count; each column has a fold button (`aria-expanded`), remembered per device (`pref:board-collapsed`). Columns are `minmax(180px, 1fr)`, so all fit at 1440 px; there is no nested vertical scroll area, only sideways scrolling inside the board when the screen is narrower.
- Each cell shows 50 cards, then "Toon nog N". A project lane title is only shown when more than one project is on the board.

## Phones (PB-1409)
- Up to 700 px the header is one row: brand, the project selector and a search button. Workspace, the full menu, install, language and signing out are under "Meer" in a bottom bar with Overzicht, Taken, Bord, Focus and Meer (56 px targets, safe-area padding; a dot on Meer for unread activity). Language is also in Instellingen › Weergave.
- The task table becomes cards (key and status, title as a 44 px link, then priority, person and deadline); status, priority and assignee filters fold behind a "Filters (n)" button; the quick-add and project settings buttons become 44 px icon buttons. The first task sits above the fold at 375 × 812.
- Checkboxes in the table have a 44 px hit area (`.hit` label). Drawers are full width on phones (the dialog's default max-width no longer leaves a gap). Tab rows fade at the edge where tabs are hidden and keep the active tab in view.

## Navigation (PB-1410)
- The menu has Werk (Overzicht, Inbox, Focus, Mijn werk), Plannen (Projecten, Bord, Portfolio, Sjablonen), a group named after the current project (Taken, Roadmap, Verificatie, Activiteit) and Beheer (Instellingen). Without a chosen project the project group shows "Kies bovenaan een project …" and no links, so nothing leads to the project chooser detour (old deep links `/projects?for=` still work).
- Repositories, Agents and Integraties are top items once the project uses them (`/features`) or while one is open; otherwise they sit under a collapsed "Koppelingen". The palette only lists project pages when a project is chosen.
- Breadcrumbs: workspace › project › section (Roadmap, Verificatie, …) › task; the last crumb is plain text with `aria-current="page"`, never a link to itself.

## Inbox and Focus (PB-1411)
- Quick add on the project page creates the task in the Inbox (and, in a one-person workspace, for that person). The Inbox lists only untriaged tasks, each with "Naar backlog", "Klaar om te starten" and "Niet doen" (cancel); a triaged card leaves the list at once, with Undo in the toast.
- Focus shows at most 20 cards before "Toon alle N". When critical work has no owner, Focus says so with a link to the board instead of showing an empty "nothing to do".
- Overview rows that also appear in another panel say "ook in Verlopen" (etc.).

## Task drawer editing (PB-1412)
- One model for every field: it saves when it changes. Selects save on pick; title and deadline save when you leave the field or press Enter; the description opens as a text area with "Beschrijving bewerken" and saves on leaving it. Escape puts back the saved value. Every save shows a toast with "Ongedaan maken"; there are no separate Bewerken/Opslaan/Planning opslaan steps.
- "Klaar om af te ronden" is shown only for work in progress or in verification. The verification badge ("Verplichte criteria voldaan" / "Verificatie loopt nog") is shown only when the task has criteria.

## Lists and filters (PB-1413)
- The project task list shows open work; "Toon afgewerkt en geannuleerd (n)" (`?closed=1`) adds the rest. On phones the toggle sits behind Filters. When every task is closed, the empty state says so.
- From 1100px the table header sticks below the top bar (its height is tracked in `--topbar-h`). The pager has labelled Vorige/Volgende buttons and "Pagina x van y · a–b van n".
- A missing deadline shows nothing on rows and cards (`DueDate` renders "Geen deadline" only with `empty`, used for milestones).
- Board, Inbox, Focus and Mijn werk: saved views and "Weergave opslaan" live in the "Opgeslagen weergaven" menu, whose button names the active view. When a list is empty and nothing is filtered, the filter bar is hidden and only the empty state shows.

## Project creation (PB-1414)
- The key follows the name (same rule as the server, `src/projectKey.ts`) until you type your own. The hint shows the task prefix it creates ("bv. WV-0001") and that it cannot be changed later. An invalid or taken key is reported under the field and disables "Project maken". Name and key start on one line; on phones they stack.

## Comments (PB-1415)
- The task drawer has an "Opmerkingen" tab (count badge) after Details: the thread oldest first with the author's name, relative time and Markdown, then a field with "Plaatsen" (Ctrl + Enter also posts). Your own comments have a delete button with confirmation.
- Activity reads "… heeft een opmerking geplaatst" with the task link.

## Accessibility and polish (PB-1416)
- The first Tab in the app focuses "Naar de inhoud"; Enter moves focus to `main#content`, past the header and menu.
- The sign-in page has the heading "Aanmelden bij ProjectBoard" and one sentence on what ProjectBoard does (the old tagline is gone).
- "/" shows only a neutral loading state while workspaces load; the "Kies een workspace" heading appears only when there really is a choice.
- Templates: the list or empty state comes first, then "Nieuw sjabloon" with the fields stacked.
- Every board column, Backlog included, exposes its cards as a list named "Status (n)"; the "Toon nog" button sits after the list.

## Language selector and breadcrumb (PB-1417)
- Signed in, the language is chosen only under Instellingen → Weergave. The top bar no longer carries a language selector, which also saves a row on phones. The signed-out page keeps its compact selector, because Instellingen is not reachable there.
- The breadcrumb is shown only when it has more than one step. The overview has none, because a trail made of only the current page says nothing.
- Workspace pages name their section ("Workspace › Bord", "Workspace › Instellingen"). The last step is always the current page as plain text, never a link.

## Board card key (PB-1418)
- The task key on a board card always stays on one line. In a narrow column (180 px on phones) the priority badge and the drag grip wrap to a second line instead of squeezing the key letter by letter.

## Clutter review (PB-1419 to PB-1423)
Source: docs/UX_CLUTTER_REVIEW_2026-12.md.

**Overview (PB-1419)**
- The six tiles stay as the summary, smaller. On phones they form three narrow columns without icons.
- Below them, one "Vandaag · {datum}" list replaces the four panels (focus, geblokkeerd, verlopen, review).
  - Every task appears once, under its most urgent reason, in this order: te laat, geblokkeerd, wacht op review, focus.
  - A blocked task shows its reason on a second line.
  - When a panel had more tasks than were sent, "Meer:" links to the full filtered list.
- A side column holds Projecten and at most five compact activity items. The full history stays per project under Activiteit.

**Task rows (PB-1420)**
- A task line is one row: key, title, then the project (only when the workspace has more than one project) and one badge.
- A date shows as a badge only when it is late or due today; otherwise it is plain text.
- "Normaal" priority is not shown on cards, and it is plain muted text in the table. Other priorities keep their badge.
- In a workspace with one member, board and list cards show no initials, and the table has no "Toegewezen aan" column or filter.
- The Checklist column appears only when a task on the page has a checklist.
- Inbox cards show no status badge, because everything there is Inbox.

**Links (PB-1421)**
- Task titles, project names, activity links and crumbs use the text colour, bold, without an underline.
- They take the accent colour and an underline on hover and keyboard focus.

**Explanation and controls (PB-1422)**
- The quick-add syntax hint shows only while the field has focus. It remains the field's description for screen readers.
- The board's drag and keyboard explanation sits behind "Kaarten verplaatsen" in the filter row.
- Column headers show a coloured status icon, the name and the count, without a pill. The collapse buttons use fold and unfold icons with a label.
- The Inbox has no status filter. Its triage buttons are a compact row inside the card: 32 px with a mouse, 44 px on touch.
- On phones, the task table shows no sideways header row. Sorting is a "Sorteren" field among the filters, and "Alles selecteren" stays above the cards.
- Breadcrumbs centre their items, so a 44 px link lines up with the current page.

**Activity (PB-1423)**
- Creating a task is one line.
- The overview's compact entries put the changes (new values only) on the time line, so an entry takes at most two lines.
- Links inside an activity sentence stay inline. Vertical padding gives them a large enough tap area.

## Observatorium (phase 0.16, PB-1501 to PB-1506)

A calm, cinematic layer on top of the existing components. Routes, navigation and the light theme stay as they were.

**Tokens and type (PB-1501)**
- Base `#0B0F14` with surfaces one step lighter. Copper `#D9A066` is for focus, actions and the current page. Cyan `#66C6D2` is for system and live state. Red only signals: late, blocked, failed. The light theme uses darker copper and cyan for AA contrast.
- Geist Variable (self-hosted, OFL) at weights 300 to 450. Numbers use tabular figures.
- Labels are small uppercase micro-labels with wide tracking. Panel and section heads are numbered ("01 / Vandaag").
- Panels use hairline frames with a light top edge instead of shadows. Major panels have a copper corner accent.

**Shell (PB-1502)**
- A status strip sits under the top bar and shows the workspace pulse: open, te laat, wacht op review. Each number links to the filtered board.
  - It shows how fresh the data is ("Bijgewerkt 14:32") with a breathing live dot.
  - When the data is stale, the dot turns grey and the text says why.
  - It uses the dashboard query (shared cache) and refreshes every minute.
- An ambient glow follows the same state: cyan when calm, copper while reviews wait, a red trace when work is late or blocked.
- On desktop, toasts take the strip's slot at the top right instead of floating over the content.
- The rail marks the current page with a copper hairline.
- Settings › Beweging offers "Volg het systeem" (the default, follows prefers-reduced-motion), "Aan" and "Uit". "Uit" stops every animation and transition.

**Overview (PB-1503)**
- The stat tiles are replaced by a flow band: one bar with a segment per status, exactly proportional to the task counts.
  - Below the bar, every status shows its count and links to the board filtered on that status.
  - A light sweep runs along the bar when the numbers change.
- The "Vandaag" head links to the focus and blocked lists.
- Tasks waiting for review show their verification chain: criteria, then with evidence, then approved. A full step is cyan, a partial one copper.

**Inspector (PB-1504)**
- From 1280 px wide, the task drawer on the board and in project lists is a fixed column on the right. The page narrows to make room.
- The docked drawer is not modal: the page stays usable. Escape closes it, unless a dialog is open on top.
- Narrower screens keep the modal drawer.

**Board and lists (PB-1505)**
- Lanes and cards use hairline frames. A card gets a copper edge on hover.
- Table headers are translucent.
- Reasons on rows and cards (Geblokkeerd, In verificatie) are quiet labels: icon and text in the status colour, no framed pill.
- A board column head keeps one line: the status name shortens with an ellipsis (full name on hover), the count always shows.
- The flow band keeps to the two accents: in progress copper, verification copper hatched, ready a faint cyan, done cyan.
- Release readiness figures use the same hairline tiles as the overview.

**Audit (PB-1506, 2026-12-11)**
Checked at 1440×900, 1280×720 and 375×812, dark and light, with ProjectBoard's own planning (94 tasks, 134 acceptance criteria) in a local stack. Found and fixed:
- **One word, one meaning.** "Geblokkeerd" meant dependency/blocker on the overview (67) and "criteria not yet met" on Verificatie (56).
  - Verificatie now says "Houdt release tegen", with the definition on hover.
  - "Wacht op review" meant status Verificatie, while the review queue (pending evidence) was empty. The strip and the Vandaag list now say "in verificatie".
- **The strip explains the glow.** The glow turned red on blocked work, but the strip did not count it. The strip now shows open, te laat, geblokkeerd and in verificatie.
- **No page-level sideways scroll.** It happened at 375 px on every page: the strip got its own scroll and the freshness text yields to the live dot. It also happened on the board at 1280 px, where screen-reader titles escaped the board's scroll area.
- **No broken labels.** "Klaar om te starten" broke in the flow legend and the board column head. On phones the legend shows only statuses that hold tasks (the total above still counts all) as count and name on one line.
- **Quieter links.** The Vandaag head's focus and blocked links are muted micro-labels that underline on hover and focus.
- **Docked inspector at 1280 px.** The top bar wrapped to two rows. With the inspector open, the user name and the search label now give way below 1600 px. The name is in the sign-out button's tooltip.
- **Drawer reasons.** A reason that wraps keeps its bullet on the first line.
- **Error state.** The overview error now has "Opnieuw proberen". The stale strip says "laden mislukt" instead of claiming a connection problem.
- **Motion off.** "Uit" also stops the root glow transition. Checked with `document.getAnimations()`: nothing runs with motion off; with motion on: ambient drift, breathing dot and flow sweep.
- **Recent activity.** "Alle activiteit" links to the project's activity page when the workspace has one project.

Not covered by this audit: activity rows. The local stack ran on SQLite, and activity is recorded by PostgreSQL triggers. Re-check those against the Compose stack.

## Rest and reveal (2026-12-12)
At rest a screen shows only what differs per item. What is the same on every row, or only needed while acting, moves to hover, keyboard focus, a lens or the drawer. Measured on eight screens at 1440×900 with 94 tasks: permanently visible text items and controls went from 1.492 to 1.033 (−31%). Per screen: overzicht −35%, bord −39%, takenlijst −28%, focus −30%, inbox/projecten −20%, verificatie/roadmap −18%. The rule applies to devices with a mouse (`hover: hover` and `pointer: fine`); touch screens keep the keys and every control visible.
- **Top bar.**
  - The workspace and project selects carry no visible caption (they keep their accessible names).
  - "Ctrl K" appears on the search button's hover or focus.
  - Signing out is an icon; who is signed in shows in its tooltip and accessible name.
- **Status strip.**
  - At rest a breathing dot; "Bijgewerkt hh:mm" is in its tooltip. The text shows only while loading or when stale.
  - After "open", a figure is listed only when it is above zero.
- **Menu.**
  - Werk, Plannen and Beheer are headings for screen readers only; space separates the groups.
  - Without a chosen project there is no project group (the top bar picks one).
- **Overzicht.**
  - Vandaag groups rows under one head per reason ("Geblokkeerd 67"). The count is the lens to the full filtered list and replaces the separate focus/blocked links and the "Meer:" line.
  - Rows show the title and only what differs per task (deadline or verification chain). The key and "Wacht op …" are in the tooltip and read out.
  - The flow legend lists only statuses that hold tasks.
  - The project row repeats blocked/overdue only with more than one project. An empty activity panel is not shown.
- **Takenlijst.**
  - Row checkboxes appear on the row's hover or focus, and stay once a task is selected.
  - "Normaal" is an empty cell (read out). The priority column shows only when a task on the page has a different priority, or while it is sorted or filtered on. The deadline column shows only when a task has a deadline.
  - "Actief" is not labelled (only another lifecycle status). Project settings is an icon button.
- **Bord, Inbox, Focus.**
  - Cards show the title. The key is in the tooltip, the drawer and the table.
  - Blocked is a corner mark (icon, named "Geblokkeerd") with a red top hairline instead of a word on every card.
  - Fold buttons appear on the column head's hover or focus. The filter selects have no visible caption.
- **Verificatie.** No separate "Kies een taak" panel under the task select.
- **Projecten.** The key rule shows while the key field has focus; "Actief" is not labelled.

## Review: errors and empty states (2026-12-12)
A critical walk-through at 1280×720 of every screen, a workspace and project without tasks, failed loads (all requests, only the dashboard, only the table, only the board, only readiness) and offline. Fixed:
- **Errors in plain language.** A server failure (5xx) showed its internal detail (English, technical) to the user. It now always reads "De server had een probleem. Probeer het zo meteen opnieuw." (`readableError`, tested in `api/errors.test.ts`).
- **One error with a retry.** Every failed load (shell, overview, task table, board, readiness, portfolio, roadmap, templates) uses the shared `LoadError` block: what failed plus "Opnieuw proberen". When the shell's own data fails, the overview no longer repeats the same sentence. A failed write is reported separately, without a retry button that would only reload.
- **The project picker says it did not load** ("Projecten niet geladen") instead of claiming "Nog geen projecten".
- **Offline is visible in the strip.** The live dot stopped claiming freshness: the strip reads "Offline · stand van hh:mm" next to the last figures.
- **Empty is not behind.** An empty project shows "Nog geen taken" instead of "0/0 afgewerkt · 0%" with a bar. Readiness of a project without tasks says there is nothing to release, instead of "Niet klaar voor release" over three zeroes. The criteria picker and the search/filter row only appear once there are tasks.

The interface uses a light canvas, flat white work surfaces, straight edges and thin dividers. Reserve the blue accent for navigation and primary actions. Status and priority combine readable labels with square color marks. Keep task titles visually prominent and group secondary controls on the task card. Keep horizontal board scrolling inside the board region so the workspace itself can reflow on mobile. Check keyboard navigation, focus, contrast and loading, empty and error states when changing views.

The light workspace overview leads with task progress, highlights open work that needs attention, and shows project completion counts from the workspace API. Open a project from its row or resume the last project from the overview. Project creation lives on the Projects page. Planning supports a Kanban board and a list layout. Open a card by its title or use its drag handle on the board. The task actions menu holds the status selector, ordering controls and the expandable task plan for editing the assignee, deadline or milestone. Escape and clicking outside dismiss the menu.

Dragging shows a card preview and an insertion line before or after a task. A lane retains project grouping and saves the task order within each project. Drag near a board or lane edge to scroll it. Release over the indicated position to place the task, or press Escape to cancel. The task menu offers keyboard alternatives for changing status and order.
