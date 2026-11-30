# Paradeis

A quiet pomodoro workspace for seeing **time, tasks, and effort** together.

Paradeis pairs a compact timer and task queue with a day timeline. The logo, view switches, and workspace controls form a 44px vertical toolbar without a dividing line, with labels on hover or keyboard focus. The horizontal calendar keeps daily notes below each timeline, Monday-based weekly notes across seven days, and monthly notes across the entire month. Wide summary editors stay within the viewport until the next period takes their place.

## What it does

- **Day boundary:** Settings → Day resets at controls when the current day advances (midnight by default). Set 04:00 to keep late-night task completions and new sessions on the previous day. Workday hours stay separate. The dashboard follows the reset automatically when viewing today; deliberately selected historical days stay selected. Stored completion/session dates stay fixed when the preference changes. Meeting templates retain calendar dates and weekdays.
- **Timers:** 25/5 by default, with a long break every four completed focus or meeting sessions. Click the countdown to edit the next or remaining duration. `+5` extends the current timer; after a natural completion it resumes the same session and counts the intervening time as work.
- **Navigation:** dashboard at /, overview at /overview, recurring schedules at /recurring, and settings at /settings. View changes and the logo use browser history without reloading, preserving unsaved notes.
- **Reservations:** meetings and breaks reserve time. Starting focus automatically leaves a short break before the next block; the small arrow starts without that buffer. Meetings are one uninterrupted tracked session, with task and effort review afterward. Click a past untracked meeting to record its scheduled duration and results explicitly. Overrun extends only that meeting occurrence and refuses to overlap another reservation.
- **Flexible Work reservations:** choose Work for a topic such as Strategy, 15:00–17:00. Available projected pomos get that topic; meetings and breaks can sit inside the window. Work reservations cannot overlap other Work reservations. Starting focus during Work uses its topic by default; the topic selector can choose a todo or Open focus, including changing a running focus session. Work sessions count and review like ordinary pomos.
- **Reservation edits during focus:** adding or moving a fixed meeting/break into the remaining timer shortens focus and leaves the normal short-break allowance where possible. Already worked time is preserved. An immediate reservation finishes focus now; backdated reservations cannot overwrite tracked work.
- **Quick auto-start:** the timer's Focus and Breaks switches are independent and saved to your account. Breaks remain automatic by default; disable Breaks to choose Start break or Skip break after finishing. Enable Focus to continue after breaks while the page is open, during workday hours or a current Work reservation. Start the first session yourself; paused timers and reserved blocks prevent automatic focus, and discarding stops the cycle. No sessions are backfilled while the page is closed, and a new day needs a fresh manual start. Meetings are always started manually.
- **Recurring blocks:** repeat daily or every 1–12 weeks on the chosen weekday. Template changes apply from tomorrow. Today's blocks and elapsed days are frozen; editing or deleting an upcoming occurrence fixes that exception, even if the template's time, weekday, or interval changes. Deleting a schedule preserves fixed occurrences. The original occurrence's Monday-based week suppresses a replacement when its weekday changes.
- **Daily schedules:** choose Every day in a new block, or add a schedule directly in Recurring blocks. Edited/deleted daily occurrences reserve only their original date, so neighbouring days keep following the template. New schedules in the recurring view start from tomorrow or their later alignment date.
- **Reviews:** clickable pending-session cards, free-form task fields, visible timeline notes, and up to five sand tokens shared across the tasks. No percentage splits or required todo selection. Existing reviewed sessions migrate their effort to task tokens without changing the total.
- **History and notes:** the calendar loads a rolling three-month window, aligned to complete Monday-based weeks, with a 112-day API limit. Seven days fit the calendar viewport and navigation moves by Monday-based weeks. Horizontal scrolling fetches adjacent windows. Daily, weekly, monthly, and quarterly notes autosave after a 700 ms pause. Status beside Notes shows saving, saved, or a prominent retryable failure; pending drafts survive in-app navigation and trigger the browser leave-page warning until acknowledged.
- **Tab title:** Settings offers Countdown or Timer completion only. The latter keeps the title stable until an enabled, permitted completion notification is due, and clears the alert when a new session starts. The preference is saved in this browser.
- **Notifications:** browser-local completion alerts remain available in Settings. Phone companion notifications are opt-in per device and deliver focus/meeting starts and finishes from any device signed into your account, including while the receiving app is closed. The server worker observes timer deadlines independently of browser polling, rechecks paused/cancelled/resized sessions, deduplicates alerts, and expires stale deliveries after 90 seconds. OS notification, Focus/Do Not Disturb, and network policies still control actual delivery. Timers and automatic focus retain their existing semantics; the worker never starts or changes a timer.
- **Private accounts:** host-created users, Django password hashing and validation, database sessions, CSRF protection, login throttling, and user-scoped queries. No analytics, external scripts, or public signup.

## Local testing with Docker

```sh
docker compose up -d --build
docker compose exec app python manage.py createuser yourname
```

Open <http://localhost:8000>. The password is requested interactively. The development Compose file binds only to `127.0.0.1`; it is deliberately not a public deployment configuration. Data lives in the `paradeis-data` Docker volume and survives container rebuilds. `docker compose down -v` removes it.

## Local development without Docker

Python 3.12 or 3.13 is supported. No JavaScript build step is needed.

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export DEBUG=1
python manage.py migrate
python manage.py createuser yourname
python manage.py runserver
```

SQLite defaults to `db.sqlite3`. Use `DATABASE_PATH` to select another file. Settings start in production mode unless `DEBUG=1` is explicitly set; `manage.py` does not load `.env` automatically.

## Goals and planning

The dashboard timeline has Compact and Full day layouts. Full day uses an hourly calendar scale over the configured workday, extending to include entries outside those hours. Sessions and blocks have proportional heights; gaps remain visible, overlapping entries share columns, and Work reservations have dashed backdrops. Start/End still edit that day's hours. The choice is remembered in this browser; refreshes preserve manual scrolling in Full day.

Weekly, monthly, and calendar-quarter goals are separate from notes. The first visit with an empty current-period goal opens planning (quarter → month → week), before the daily task chooser. Later defers the prompt for this visit; it returns on another visit until goals are saved. Daily planning shows weekly goals; weekly planning shows the monthly and quarterly goals covering that week, including both sides of a month/quarter boundary; monthly planning shows quarterly goals. Each period editor also shows its previous period's goals as read-only context.

The overview keeps the visible week's goal/notes panels outside the horizontally scrolling day grid. Weeks spanning a month or quarter boundary show both relevant periods, so a Sunday month start cannot push the prior editor off-screen. Goals stay read-only there; Edit reopens the original planning dialog. Notes remain directly editable, including new quarter notes. `*italic*`, `**bold**`, inline backticks, and heading markers get light source-preserving styling: formatting characters remain visible, and HTML is always treated as text. Ctrl/Cmd+Enter saves textarea forms.

Settings → Planning schedule configures working weekdays and optional advance triggers for each period. Weekly triggers use a weekday/time in the prior week; monthly/quarterly triggers use the prior period's last working day or a chosen day of its final month, clamped for short months. Times use the account timezone. Each rule has its own planning-pomo duration (1–180 minutes). Advance planning is off until enabled. A valid trigger reserves a fixed planning pomo; conflicting reservations or tracked work leave it unscheduled until you explicitly choose a time in the goals dialog. Conflicts never automatically move existing activity, and a removed reservation is not silently recreated. Starting the reserved planning pomo records an ordinary focus session, with the normal review and metrics; it does not start itself.

Daily recurring schedules now have weekday checkboxes, in both the block creator and recurring schedule editor. Existing daily schedules retain all seven days. Selected-weekday patterns participate in overlap validation, so disjoint weekday selections may use the same clock time.

## Phone companion notifications

1. Open your HTTPS Paradeis site on your phone and sign into the same account as your computer.
2. On iPhone/iPad (iOS/iPadOS 16.4+), use Share → Add to Home Screen, then open Paradeis from that icon. Android can use its browser or an installed Home Screen app.
3. Open Settings → Phone companion → Companion notifications and allow the notification prompt.
4. Tap Send a test notification. Enable notifications on every companion device that should receive alerts.

The setting applies to the receiving device, so your computer can keep its existing browser-local alerts. Companion devices receive live focus and meeting starts/finishes; manually recorded historical sessions do not create alerts. Enabling midway through a timer subscribes to its upcoming completion. Disconnecting or signing out on the receiving device stops future server delivery. A denied permission must be changed in the device's browser/app settings.

Docker starts the web server and notification worker together; existing image deployments need no additional service or push-provider account. Application-server signing keys are generated once and persist in the existing database, so preserve the `/data` volume across updates. Browser push services receive encrypted, signed payloads. The server needs outbound HTTPS access to the browser's push provider (Apple, Google, Mozilla, or Windows).

For development outside Docker, run `python manage.py sendpush` alongside `runserver`. `--once` performs one poll. The companion settings report when the notification service has not checked in recently. Phone push requires HTTPS; localhost browser testing can use local permission and push mocks. An actual phone subscription/permission and lock-screen delivery must be verified on the device using the test button.

## Deploy on the internet

The separate production Compose file runs a non-root Gunicorn application behind Caddy with automatic HTTPS. It does **not** expose the app port. DNS must point your chosen domain at the host, and ports 80/443 must be reachable.

1. Copy `.env.example` to `.env`. Set `DOMAIN` to a hostname only (no scheme or path).
2. Generate a unique secret with `python -c "import secrets; print(secrets.token_urlsafe(64))"` and put it in `SECRET_KEY`. Keep `.env` private; it is ignored by Git.
3. Start and create an account:

   ```sh
   docker compose -f compose.prod.yaml up -d --build
   docker compose -f compose.prod.yaml exec app python manage.py createuser yourname
   docker compose -f compose.prod.yaml exec app python manage.py check --deploy --fail-level WARNING
   ```

4. Visit `https://your-domain`. Verify login, start/finish a session, and reload to confirm persistence.

Use only the production file for this stack; do not combine it with the development Compose file. The default project volume name is shared if both stacks run from the same directory, so use a different Compose project name (`-p paradeis-prod`) if you need separate development and production data on one host. Add that flag consistently to all later commands.

Production settings require a random secret of at least 50 characters and explicit allowed hosts. HTTPS redirects, secure session/CSRF cookies, HSTS, a strict Content Security Policy, and clickjacking protection are enabled. `TRUST_PROXY=1` is intended only for an isolated backend behind a proxy that overwrites `X-Forwarded-Proto`, as the supplied Caddy configuration does. Never expose that backend directly. HSTS includes subdomains; use a dedicated hostname whose subdomains also use HTTPS.

The built-in login limit is 10 attempts per username and 30 per connecting IP in 15 minutes, stored in SQLite so it applies across workers. Behind a proxy, the IP bucket covers that proxy; the username bucket remains independent. For larger multi-user deployments, add per-client rate limiting at your trusted ingress. The supplied stack is sized for personal use or a small team, with one Gunicorn worker and four threads. Keep framework/container security updates current and review changes before rebuilding. No deployment or TLS certificate is created merely by pushing this repository.

## Published image and Watchtower

The `.github/workflows/publish-docker.yaml` workflow builds on every push to `main`, and can also be run manually from the Actions tab on `main`. It follows the publishing pattern in [Neverbolt/year](https://github.com/Neverbolt/year/blob/main/.github/workflows/publish-docker.yaml): authenticate to GHCR with the built-in `GITHUB_TOKEN`, then push a timestamp tag and `latest`. It also publishes `sha-<full commit SHA>` for identifying or rolling back a build.

The workflow runs the backend test suite and a production template/static-file smoke check inside the built image before pushing anything. Static files are collected with `DEBUG=0` so the production manifest exists; production exceptions are logged to container stderr. Concurrent publishing runs are serialized, and `latest` is pushed last. Pull requests and feature branches never update the image watched by production. The initial publish happens after this application and workflow are merged into `main`.

Your existing service can keep using:

```yaml
paradeis:
  image: ghcr.io/neverbolt/paradeis:latest
  restart: unless-stopped
  labels:
    - com.centurylinklabs.watchtower.enable=true
```

Keep your production environment variables, network/proxy settings, and persistent `/data` volume alongside that configuration. On a successful publish, your Watchtower instance checks for the new `latest` image on its configured 300-second interval. Its mounted `/config.json` must contain GHCR credentials with pull access if the package is private. No additional publishing secret is needed in Actions; the workflow grants `packages: write` to `GITHUB_TOKEN`.

The image runs migrations at startup. Preserve and back up `/data` across replacements. To roll back, select a previous timestamp or SHA tag; database schema changes may also require restoring a compatible backup.


### Account maintenance

- Users can change their password in Settings.
- Host-side recovery: `python manage.py changepassword yourname` inside the app container.
- There is no email-based recovery, public registration, or exposed admin interface.
- Periodically run `python manage.py clearsessions` inside the app container to remove expired sessions.

### Backups and restores

Use SQLite's online backup API rather than copying an actively written database. For example:

```sh
docker compose -f compose.prod.yaml exec app python -c \
  "import sqlite3; source=sqlite3.connect('/data/paradeis.sqlite3'); dest=sqlite3.connect('/data/backup.sqlite3'); source.backup(dest); dest.close(); source.close()"
docker compose -f compose.prod.yaml cp app:/data/backup.sqlite3 ./paradeis-backup.sqlite3
```

Protect the backup: it contains private notes and password hashes. Store backups off the host. To restore, stop the app, replace `/data/paradeis.sqlite3` in its volume from a known-good backup, ensure UID/GID `10001:10001` owns it, then start the app and run migrations. Practice restoration before relying on a backup strategy. Back up the Caddy data volume as well if you want to preserve its certificate state.

## Behavior worth knowing

- Server timestamps are authoritative. The browser draws a countdown from the deadline and synchronizes every 15 seconds and on return to the tab. No WebSocket, queue, or background scheduler is needed.
- If a tab sleeps or closes, its running session completes at its original deadline on the next authenticated API request. No additional focus sessions are invented. The break starts at the completion timestamp, so returning hours later doesn't start a fresh break.
- Pomos and meetings start **manually**. A reserved meeting is a plan until you start tracking it. Meetings cannot pause; finish early if you leave. Finishing a meeting preserves its original reservation until the scheduled end.
- Pauses do not accrue work time. A resumed pomo must still fit before the next reserved block. Finish early or adjust the block if it no longer fits. A session's timeline spans wall-clock start/end, while its displayed work duration excludes pauses.
- A timer can run outside the configured workday. Workday hours define the suggested schedule, not a hard restriction on working. Overnight sessions belong to their starting local day. Reserved blocks must begin and end on the same local day.
- Effort is the sum of task sand, capped at five for the entire session. Zero and unreviewed are distinct. An unreviewed session contributes time but no sand.
- The calendar uses your configured IANA timezone (initially Europe/Brussels). UTC timestamps keep timers correct across daylight saving changes. Nonexistent or ambiguous block times are rejected. Historical blocks preserve their timezone; session day grouping is fixed when started. Changing timezone requires finishing an active timer and removing upcoming reservations first.
- Week notes belong to Monday; month notes belong to the first calendar day. Recurring wall times that are nonexistent or ambiguous at a daylight-saving transition skip that occurrence; one-off invalid times are rejected.
- Tasks are a small persistent queue. Task names are always editable and save on blur or Enter. Complete, move to the top, or archive them. Completed tasks appear below the add field only on their completion day, and in that day’s calendar summary. Tasks are brought into each day explicitly through Plan today. Completion dates use the configured timezone; reopening removes the completion date. Archiving hides the task from the queue while retaining it in the calendar. Older completed tasks with no recorded date stay under Undated; the arrow attaches them to the day being viewed. The 200-task limit counts only pending tasks. Archived tasks disappear from the queue but remain in existing session allocations. There are no categories, recurring tasks, or backlog automation yet.
- The tab title shows the countdown. Completion notifications are deduplicated across tabs; finishing opens the compact review when the page is active.

## Checks

Use `python scripts/run_ui_smoke.py --scheduling` for a focused HTTP/DOM check of Work defaults, meeting-driven shortening, manual breaks, and automatic focus handoff without rendering the full calendar.

```sh
DEBUG=1 python manage.py test
DEBUG=1 python manage.py makemigrations --check --dry-run
DEBUG=0 ALLOWED_HOSTS=localhost SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(64))')" python manage.py collectstatic --noinput
node --check static/app.js
```

The backend suite covers timer recovery, pause accounting, repeat completion, long-break cadence, schedule conflicts, meetings, task snapshots and sand totals, recurrence exceptions and freezing, overrun/resize accounting, migration preservation, timezone transitions, bounded history, private notes, authentication, CSRF, rate limiting, and cross-user access. CI also checks production settings and builds the Docker image.

CI uses Chromium to check page overflow at desktop/mobile sizes, seven-day widths, current-time scrolling, and meeting result entry; screenshots are retained as workflow artifacts. Run it locally with Playwright installed using `python scripts/run_ui_smoke.py --browser`. CI also runs a DOM/HTTP smoke test with the actual application JavaScript against a disposable local server (`python scripts/run_ui_smoke.py`). It mocks browser notification delivery and checks notification requests and deduplication, rather than OS delivery or browser layout. Install `jsdom` with `npm install --no-save --package-lock=false jsdom@26`, create a fresh disposable account, then run `node scripts/ui_smoke.cjs` with `PARADEIS_TEST_USER` and `PARADEIS_TEST_PASSWORD` in the environment. `PARADEIS_TEST_URL` defaults to `http://127.0.0.1:8000`. This creates test data and checks interactions and persistence; it does not replace visual testing in a browser.

## Structure and extension points

```text
paradeis/       Django configuration and URL routing
focus/models.py Separate tasks, sessions, allocations, reservations, and notes
focus/services.py Timer accounting and gap-based planning
focus/recurrence.py Recurring templates, fixed occurrences, and deletion exceptions
focus/views.py Authenticated JSON endpoints and input validation
templates/      Login, account settings, and app shell
static/         Responsive CSS and dependency-free browser UI
```

SQLite transactions use `IMMEDIATE` mode to serialize writes; a conditional unique database constraint enforces one running/paused session per user. The session/task relationship is a separate allocation model, so future categories, projects, recurring intentions, or richer effort distributions can be added without flattening historical data. For a larger deployment, move to PostgreSQL and replace the SQLite transaction strategy with row-level locking before adding multiple workers or replicas.

## Reviews

Review edits the existing day/week/month/quarter notes. Overview keeps its inline notes and adds a Review button for the paired-panel editor. The left panel shows the day's compact timeline, a week's daily notes, a month's weekly notes (including intersecting boundary weeks), or a quarter's monthly notes. Both panels belong to one dialog; on small screens the reference panel stacks above the editor. Existing notes and unsaved local note drafts are reused. Review notes also autosave; Done/Continue flushes pending changes before advancing. Ctrl/Cmd+Enter still flushes notes immediately.

Before setting period goals, the previous period can be reviewed in the same review-and-planning cycle. Skip review defers the prompt for this visit; missing reviews return on another visit. Daily reminders consider only the most recent earlier logical day with a non-cancelled recorded pomo/meeting or nonblank daily notes. Empty days, visits, daily plans, and reservations do not count. A reviewed latest active day never exposes an older backlog. Explicit working-day and holiday calendars are unnecessary for this reminder policy.

Settings → Planning schedule enables daily review reservations (on by default, 15 minutes). The reservation ends at the configured day end, follows changed day hours while automatic and untracked, and can be moved or cancelled in the daily review popup. Manual moves stop automatic following; cancellation persists for that day; tracked pomos stay fixed. Conflicts wait for an explicit choice, and starting a review reservation opens its editor. Daily review reservations are created for the current visited day and individually viewed future days; this is not yet a working-day or holiday calendar.

### Timeline cleanup

In the dashboard Full day timeline, press C outside a text field to toggle Cleanup mode; Escape or Done exits. Drag a recorded session or reservation to move it, or drag its top/bottom handle to resize. Movement snaps to five-minute increments and nearby item boundaries. Click an item for exact date/start/end fields; click a gap to add a past pomo, meeting reservation, or break. Editing a projected break makes it a fixed reservation. Projected focus slots are hidden while cleaning up. Running sessions are protected, overlaps are rejected, and session sand, focus ratings, tasks, and reflection are retained. Corrected session duration replaces its recorded elapsed time; a linked meeting/planning reservation follows the correction without changing the recurring template.

Sessions and reservations can be deleted before, during, or after their scheduled time. Completed meetings expose Delete in their review dialog; active sessions expose Delete on the timeline, and Cleanup editors provide Delete for existing items. Deleting tracked work also removes its linked reservation, stops any active timer, and clears its pending break. Deleted recurring occurrences remain exceptions without changing their template.

The morning task picker includes an optional 200-character Goal for the day, saved with Start day/Done and editable by reopening Plan today. It appears beside Notes on the dashboard and beneath the Notes label in each Overview day column. Existing days start with no goal. Overview reuses date formatters, batches session relations and daily goals, and inserts day cards in one DOM update.

Overview → Export image creates a PNG for an inclusive range of up to 112 days. Multi-week ranges use Monday–Sunday rows, leaving unselected days blank. Single-week ranges stay compact. Optional “Hide empty days” uses the review reminder’s activity rule (a non-cancelled session or nonblank daily notes), preserves weekday slots in multi-week exports and omits entirely empty weeks. Days expand to include every recorded session/reservation, task, daily goal and note, followed by the overlapping period goals and notes. Projected focus/break slots are omitted. Notes are saved before export. Copy image uses the browser clipboard when available; Download PNG is always offered. Images target 2× resolution with a browser-safe pixel budget; exceptionally large exports ask for a shorter range rather than cropping content.

Active focus timers show task pills for the current topic and every topic that has accumulated at least 30 seconds. The current topic has a small indicator; a dashed pill has not reached the threshold yet. Removing a pill excludes that topic from this pomo only, across reloads and completion, without changing the task queue. Focus follows the top unfinished task in the day’s TODO list. Work reservations promote a matching task once when the block starts (or create a new one); a completed match is reopened. Matching ignores case and surrounding spaces. Subsequent manual reordering stays in control. Compact multi-task timeline entries show task pills with per-task sand, without repeating the combined title, while retaining the total sand; focus lenses remain per-pomo.

Plan today’s Bring forward section defaults to the last day with a non-cancelled session or nonblank daily notes, matching the review reminder. Reserved blocks alone do not count. If there is no recorded activity, it falls back to the latest day with tasks. By day arrows jump between dates with task history, and Bring over can copy any prior day’s task. All open shows unfinished, unarchived tasks across days (including undated tasks), using the latest carried copy to avoid duplicate or resurrected backlog entries. Its × archives a task directly; completed tasks remain available in By day.
