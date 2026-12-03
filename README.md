# Chat App — Mentor/Student Mini Project

[![CI](https://github.com/Ad1roxx/ChatApp_WPMini/actions/workflows/ci.yml/badge.svg)](https://github.com/Ad1roxx/ChatApp_WPMini/actions/workflows/ci.yml)

A real-time chat application with 1-to-1 messaging, group chats, mentor
announcements, and student/mentor roles.

**Firebase Authentication** answers *"who are you?"* (Google Sign-In only).
A custom **Express + Socket.IO + MongoDB** server answers *"what is your
data?"* — users, messages, groups, announcements and presence.

That split is the thing to internalise before reading the code. Firebase runs
the Google login popup and hands back a stable `uid`. The moment it does, the
frontend calls `POST /api/auth/login`, which creates or updates a matching user
document in MongoDB and returns its `_id`. **That Mongo `_id` — not the
Firebase `uid` — is the identity every other feature keys off.**

---

## Features

| Feature | Notes |
| --- | --- |
| Google Sign-In | Firebase Auth; no password handling of our own |
| 1-to-1 chat | Live over Socket.IO, with typing indicators and read receipts |
| Group chat | Create, join, and chat with typing indicators |
| Announcements | Mentors broadcast, everyone reads |
| Student / mentor roles | Chosen at first login, changeable from your profile |
| Admin dashboard | Live platform stats, role management, verification and moderation |
| Mentor verification | Mentors submit credentials; an admin approves before the badge appears |
| Suspension | Admins can suspend an account; it is locked out of REST and sockets |
| Reports | Anyone can report a user or content; admins resolve or dismiss |
| Mentorships | Mentors add students outright; students ask and can request to opt out |
| Goals & milestones | Mentors set goals; either party ticks milestones; progress is derived |
| Assignments | One brief to several students; each drafts, attaches files (previewable in place), hands in and unsubmits on their own; the mentor reviews each, with a full history |
| Assignment streaks | Hand-ins on time in a row, and weeks running — derived on read, never stored |
| Sessions | Either party proposes a time, the other confirms; reschedule, cancel, notes |
| Progress | What the mentorships add up to, sorted so the quiet one is at the top |
| Unread messages | Per-person and per-group counts, previews, and sidebar totals |
| Group read receipts | "Seen by" under your last message, from per-member read marks |
| ~~Feedback ratings~~ | Built and tested, switched **off** in `src/lib/features.js` — see below |
| Resources | Links pinned to a mentorship, so they do not scroll away in the chat |
| Profiles | Bio for everyone; expertise and availability for mentors |
| Presence | Live online/offline status across the app |

**What roles actually gate:**

- **Students** join groups, chat in them, and read announcements.
- **Mentors** additionally create groups and post announcements.
- **Admins** can do everything a mentor can, plus see the dashboard and change
  other people's roles.

Every rule is enforced on the server by reading the caller's stored role from
MongoDB — never from the request body. **Admin is not selectable:** it is
granted only by the `ADMIN_EMAILS` allowlist in the server's environment, so it
cannot be self-assigned by editing a request.

---

## See it running

One command, on invented people and invented work:

```bash
npm run demo
```

It needs Docker Desktop running, MongoDB on 27017, [Tesseract](#tesseract-for-scans-and-screenshots) for scans and screenshots, and the Python environment from [`ai/README.md`](ai/README.md), with
the `AI_ENV_FILE` environment variable naming a file outside the repository that holds `GEMINI_API_KEY`, `GROQ_API_KEY` and
`AI_SERVICE_SECRET` (see [`ai/.env.example`](ai/.env.example)). It starts the Atlas container, the AI service, Express and two front ends on databases
of their own, seeds the demo data, and prints two addresses, already signed in: a student on
<http://localhost:5173> and their mentor on <http://localhost:3000>. Ctrl+C stops what it started.

For a demo of every feature in order, with questions that work, resetting and troubleshooting, see the [runbook](docs/RUNBOOK.md).

**When to demo.** Between 11:00 and 19:00 IST, demo on Gemini, the default. Over three days of probing, Gemini's hourly medians
in that window were 1.1–2.3 s, and its slowest call took 3.4 s. From 19:00 it slowed: hourly medians of 10–11 s, with calls of up
to 21.6 s (`ai/eval/gemini-latency.txt`). In the evening you can switch to Groq by hand: set `AI_LLM_PROVIDER=groq` in `ai/.env` (with
`GROQ_API_KEY` in the `AI_ENV_FILE` file), then restart `npm run demo`. Switch back to `gemini` the same way. Nothing switches automatically: a
Gemini failure is shown as a failure, never retried on Groq.

Groq is quicker but less proven with the agent, which was evaluated on Gemini only. In one check through the panel at about 20:00 IST, one question each
as the student and the mentor, Groq took 2.9 and 3.4 s and Gemini 10.7 and 7.1 s, but Groq abstained on the mentor's question, which Gemini answered
(`ai/eval/s4-demo-check.txt`). Two questions prove little, so try what you plan to show first. A multi-step turn on an evening Gemini can reach the 30 s limit and stop with a message.

**The agent.** The panel uses the agent by default. It can look up the mentorship's goals, work, sessions and files, and cites them as chips
that lead to their rows. `npm run demo -- --s2` gives the earlier assistant instead, which answers from search alone; outside the demo, that's
`COPILOT_AGENT=off`. It runs only on the demo's invented data: on any other database, the development one included, it answers "not configured", and so
does the ordinary assistant. Each person has a share of 60 model calls a day. Measured on Gemini in two runs of 54 labelled questions, it picked the right tools
for 34/34 and 33/34, gave out nothing out of scope (10/10 refusals, 6/6 planted-instruction probes, in both runs), and addressed the person asking
correctly throughout: `ai/eval/s4-agent-v3-decision.txt`. Whether its answers are correct is not measured yet.

The demo needs `AGENT_PROPOSAL_SECRET` in `server.env`, the file beside your `AI_ENV_FILE` file, and refuses to start with a plain message without it. It can also propose a change when you ask for one: set work, move a deadline, set a goal, tick a milestone, propose or confirm a session, or pin a link. It shows you exactly
what it will do, and nothing happens unless you press Approve; your own browser then makes the change, with your own sign-in. It won't hand in or review work, delete
anything, or do anything your role can't. In two measured runs it got 14/14 and 13/14 of these requests right, and all 17 requests it should refuse were refused, in both runs: `ai/eval/s5-write-results.txt`.

Open a mentorship and ask the assistant something. It answers from that mentorship's material only, and every number is a chip you
can click through to the source:

![An answer with its citation open](docs/images/copilot-answer.png)

When it can't find an answer, it says so:

![An abstention](docs/images/copilot-abstention.png)

An ended mentorship refuses, before anything is searched:

![The ended-mentorship state](docs/images/copilot-ended.png)

**Rubric coverage (experimental).** The demo turns this on; everywhere else it is off unless the server sets
`RUBRIC_COVERAGE_ENABLED=1` (see [`server/.env.example`](server/.env.example)). As the mentor, set work with your rubric attached, choose
**Mark as rubric**, then **Read criteria from the rubric**. Nothing is checked until you confirm the checklist, and a rubric
with a table needs the most care, because tables are often read as their row headings:

![The criteria as read from a table rubric, with the warning above them](docs/images/rubric-confirm.png)

Once the student has handed in, open the mentorship and choose **Draft a report**. Each criterion gets a suggested verdict with the words it
rests on and where they are, those in a screenshot included. You edit it, tick that you have reviewed it, and export it as PDF or Word. It is never sent to the student and
gives no grade:

![A criterion met by code that is only in a screenshot](docs/images/rubric-report.png)

It carries an "Experimental" label for a reason: it did not meet its own accuracy bar, and it can say "Not found in submission" of work that is there.
Check every result. Give scans and screenshots a minute to be read before you draft. Like the assistant, it runs only on the synthetic databases listed in code.

The earlier assistant often abstains on questions it could answer: see BUILD_NOTES Entry 80 for what it found and why. The tests:

```bash
npm run test:frontend     # the panel in a real browser, with servers stubbed
npm run check:keys        # no provider key in anything git would keep
```

## Running it

You need **Node.js** and a **MongoDB** instance (local or Atlas). That runs the app itself. The assistant, search over files and rubric coverage
also need the service in [`ai/README.md`](ai/README.md), and reading scans needs Tesseract.

### Tesseract, for scans and screenshots

Scanned pages, photos and screenshots in hand-ins are read by Tesseract, which is a program and not a Python package:

- **Windows:** install the [UB Mannheim build](https://github.com/UB-Mannheim/tesseract/wiki) (5.5.3 is what was measured), then set
  `AI_TESSERACT_CMD` in `ai/.env` to the full path of `tesseract.exe`. The installer does not put it on PATH.
- **Ubuntu or Debian:** `sudo apt-get install tesseract-ocr tesseract-ocr-eng`. Leave `AI_TESSERACT_CMD` empty.

Without it everything else works, and scans stay unread and are listed as such. The service says so in its log when it starts. Handwriting is not read.

### Starting it

**1. Backend**

```bash
cd server
npm install
cp .env.example .env      # set MONGODB_URI and FIREBASE_PROJECT_ID. ADMIN_EMAILS goes in
                          # server.env beside the AI_ENV_FILE file: see .env.example
node index.js             # http://localhost:3001
```

**2. Frontend** (from the project root, in a second terminal)

```bash
npm install
npm run dev               # http://localhost:5173
```

The frontend talks to `http://localhost:3001` unless `VITE_SERVER_URL` says
otherwise, so nothing needs configuring to run it the usual way. Set that
variable to point a build at a deployed backend, or to run a second copy of
the app against a throwaway database without disturbing the one already on
3001.

Sign in with Google. On your first login you'll be asked to pick a role.

> To see the mentor-only features you need a mentor account. Pick Mentor at
> first login, or switch later from **Profile → Role**.

### Scripts

| Command | What it does |
| --- | --- |
| `npm run dev` | Vite dev server |
| `npm run build` | Production build into `dist/` |
| `npm run preview` | Serve the production build |
| `npm run lint` | ESLint across `src/` and `server/` |
| `npm run screenshot` | Playwright screenshots of every route (app must be running) |
| `npm run test:frontend` | The panel in a real browser, with servers stubbed |
| `npm run check:keys` | No provider key in anything git would keep |
| `npm run hooks:install` | Turn on the pre-push check, once per clone |

From `server/`:

| Command | What it does |
| --- | --- |
| `npm start` | Run the API and Socket.IO server |
| `npm test` | The integration tests, against a throwaway database |

### The pre-push check

Run `npm run hooks:install` once after cloning. From then on, `git push` runs the Python, Node and frontend suites and the
key scan, and refuses the push if any of them fails. It reports every failure, not only the first.

- **It needs** MongoDB on 27017, the Atlas container on 27018 and the Python environment from [`ai/README.md`](ai/README.md). If Atlas is down, the
  tests that need it fail rather than skip.
- **It refuses a dirty tree, or a push of anything but HEAD,** because the suites test the working tree, and a pass would say
  nothing about a commit that differs from it.
- **It makes no provider calls:** the opt-in flag for live tests is removed before the suites run.
- **It does not lint or build.** CI does both, and CI remains the final check.

---

## Project layout

```
src/
  App.jsx                    routes + the first-login role gate
  firebase.js                Firebase Auth setup (auth only — no Firestore)
  context/
    AuthContext.jsx          auth state, the socket, dbUser, authFetch
    ConversationsContext.jsx previews and unread counts, shared by list and sidebar
    WorkContext.jsx          assignment counts, for the sidebar badge
  styles/
    tokens.css               design tokens — every colour, space, type size
    base.css                 reset + element defaults
  components/
    AppShell.jsx             role-aware sidebar frame + responsive drawer
    Button/Card/Avatar/…     shared UI primitives (CSS Modules)
    Toast.jsx                replaces alert()
    ConfirmDialog.jsx        replaces window.confirm()
    Progress.jsx             a done/total meter, not a percentage
    Stat.jsx                 a number worth reading on its own
    UnreadBadge.jsx          the count pill, capped at 99+
    Stars.jsx                a five-point rating (dormant — see features.js)
    Resources.jsx            the shared-links section of a mentorship
    Assignments.jsx          one student's slice, on the mentorship page
    SubmissionRow.jsx        one hand-in: draft, files, hand in, unsubmit, review, history
    FilePreview.jsx          images, text and PDFs, from the copy already fetched
    Sessions.jsx             the scheduling section of a mentorship
  pages/
    LoginPage.jsx            Google sign-in
    RoleSelectPage.jsx       one-time first-login role picker
    UsersPage.jsx            who you can chat with, with presence
    ChatPage.jsx             1-to-1 chat
    GroupsPage.jsx           browse/join groups; create (mentors only)
    GroupChatPage.jsx        group chat
    AnnouncementsPage.jsx    the feed; compose box for mentors
    ProfilePage.jsx          your own profile + role switcher
    UserProfilePage.jsx      someone else's profile (read-only)
    AdminPage.jsx            stats, verification queue, reports, users
    MentorshipsPage.jsx      requests, your mentors, your students, past
    MentorshipDetailPage.jsx one relationship: its goals and its sessions
    ProgressPage.jsx         goals and sessions read back as progress
    AssignmentsPage.jsx      the whole class: set for several, review each
    SuspendedPage.jsx        shown instead of the app to a suspended account
  lib/
    attachments.js           what can be attached, mirrored for the file picker
    features.js              switches for built-but-not-shipped features
    roles.js                 canMentor / isAdmin / isVerified — rendering only
    useNow.js                the clock as state, plus relative time formatting

server/
  index.js                   Start-up: environment, database, then the files below
  app.js                     The Express app, Socket.IO server, middleware, shared state
  routes/                    The REST routes, one file per area
  realtime.js                All Socket.IO handlers
  middleware/
    auth.js                  Firebase ID token verification + role gates
  lib/
    fileStore.js             uploaded files, kept in MongoDB (GridFS)
  test/
    helpers/harness.js       spawns the server against a throwaway database
    auth.test.js             identity, ownership, role gates
    admin.test.js            admin role and dashboard endpoints
    realtime.test.js         socket identity, membership, presence
    moderation.test.js       verification, suspension, reports
    mentorship.test.js       both directions, and opt-outs
    goals.test.js            permissions, and the derived status
    sessions.test.js         the propose/confirm handshake, transitions
    analytics.test.js        the figures, and what they exclude
    conversations.test.js    previews, unread counts, read events
    groupreads.test.js       group previews, counts, receipts
    feedback.test.js         who may rate, the scale, and the average
    resources.test.js        the URL allow-list, and who may remove
    assignments.test.js      recipients, privacy, drafts, unsubmit, the history
    attachments.test.js      who uploads and downloads, limits, clean-up
    copilot.test.js          who may ask about a mentorship, and who is refused
    startup.test.js          stale-presence reset on boot
  models/
    User.js                  identity, presence, role, profile fields
    Message.js               1-to-1 messages
    Group.js                 group + members
    GroupMessage.js          group messages
    Announcement.js          mentor broadcasts
    Report.js                moderation reports
    Mentorship.js            the student–mentor relationship
    Goal.js                  goals with embedded milestones
    Session.js               scheduled meetings, proposed and confirmed
    GroupRead.js             per-member read marks, for group unread and receipts
    Feedback.js              a student's rating of one completed session
    Resource.js              a shared link, http(s) only
    Assignment.js            one brief and a deadline, sent to several students
    Submission.js            one student's hand-in, its files, status and history

ai/                          the retrieval service (Python) — see ai/README.md
  config.py                  settings, all overridable by environment
  sources.py                 application data → documents worth indexing
  chunking.py                two strategies, so the evaluation can compare them
  store.py                   embeddings, the vector index, the filtered search
  ingest.py                  CLI: build or rebuild the index
  check_retrieval.py         end-to-end checks, including cross-mentorship isolation
  app.py                     FastAPI: /search, behind a shared secret

scripts/
  screenshot.mjs             Playwright shots of every route
  seed-rag-corpus.cjs         a corpus to retrieve from and evaluate against

.github/workflows/
  ci.yml                     lint, build and the test suite on every push

docs/
  BUILD_NOTES.md             running log: what was built and why
```

---

## REST API

| Method | Path | Notes |
| --- | --- | --- |
| POST | `/api/auth/login` | Upsert the Mongo user after Firebase sign-in |
| GET | `/api/users` | All users (`?exclude=<firebaseUid>`) |
| GET | `/api/user/:id` | One user, including profile fields |
| POST | `/api/users/:id/role` | Set or change role |
| PUT | `/api/users/:id/profile` | Bio; expertise/availability for mentors only |
| GET | `/api/messages/:visitorId/:peerId` | 1-to-1 history |
| GET | `/api/groups` | All groups (`?userId=` to filter) |
| POST | `/api/groups` | **Mentors only** |
| POST | `/api/groups/:groupId/join` | Join a group |
| GET | `/api/groups/:groupId/messages` | Group history |
| GET | `/api/announcements` | Public feed, newest first |
| POST | `/api/announcements` | **Mentors only** |
| DELETE | `/api/announcements/:id` | **Author only** |
| GET | `/api/admin/stats` | **Admins only** — live platform counts |
| GET | `/api/admin/users` | **Admins only** |
| PATCH | `/api/admin/users/:id/role` | **Admins only** — cannot grant admin |
| POST | `/api/verification` | **Mentors only** — submit credentials for review |
| GET | `/api/admin/verifications` | **Admins only** — the review queue |
| PATCH | `/api/admin/verifications/:userId` | **Admins only** — approve or reject |
| PATCH | `/api/admin/users/:id/suspend` | **Admins only** — suspend or restore |
| POST | `/api/reports` | Report a user or a message |
| GET | `/api/admin/reports` | **Admins only** — the moderation queue |
| PATCH | `/api/admin/reports/:id` | **Admins only** — resolve or dismiss |
| POST | `/api/mentorships` | `mentorId` to ask a mentor · `studentId` to take a student on |
| GET | `/api/mentorships` | Yours, on either side (`?status=` to filter) |
| PATCH | `/api/mentorships/:id` | accept · decline · end · request/cancel/approve/decline-optout |
| GET | `/api/mentorships/:id/goals` | Goals of one mentorship (either party) |
| POST | `/api/mentorships/:id/goals` | **Mentor only** — set a goal |
| PATCH | `/api/goals/:goalId` | **Mentor only** — edit or archive |
| PATCH | `/api/goals/:goalId/milestones/:milestoneId` | Tick a milestone (either party) |
| GET | `/api/sessions/upcoming` | Your next sessions across every mentorship |
| GET | `/api/mentorships/:id/sessions` | Sessions of one mentorship (either party) |
| POST | `/api/mentorships/:id/sessions` | Propose a time (either party) |
| PATCH | `/api/sessions/:sessionId` | confirm · reschedule · cancel · complete · notes |
| GET | `/api/analytics/me` | Your totals, and one row per active mentorship |
| GET | `/api/conversations` | Last message and unread count, per person |
| GET | `/api/groups/conversations` | The same, per group |
| GET | `/api/groups/:groupId/reads` | Every member's read mark, for receipts |
| PUT | `/api/sessions/:sessionId/feedback` | **Student only** — rate a completed session |
| GET | `/api/mentorships/:id/feedback` | Every rating in one mentorship |
| GET | `/api/users/:id/feedback` | A mentor's count, average and recent comments |
| GET | `/api/mentorships/:id/resources` | Links shared in one mentorship |
| POST | `/api/mentorships/:id/resources` | Share a link (either party, http/https only) |
| DELETE | `/api/resources/:resourceId` | Whoever shared it, or the mentor |
| POST | `/api/assignments` | **Mentor only** — set work for one or several of your students |
| GET | `/api/assignments` | Work you set (with "4 of 6" summaries) and work set for you |
| GET | `/api/assignments/counts` | The two numbers behind the sidebar badge: owed, and waiting on you |
| GET | `/api/assignments/:id` | **The mentor who set it** — every hand-in and its history |
| PATCH | `/api/assignments/:id` | **Mentor only** — edit the brief, move the deadline, add students |
| DELETE | `/api/assignments/:id` | **Mentor only** — withdraw, unless any work is accepted |
| GET | `/api/mentorships/:id/assignments` | One student's hand-ins, in one mentorship |
| POST | `/api/mentorships/:id/copilot/search` | Both parties — ask about this mentorship's own material; 503 when the retrieval service is not configured |
| PUT | `/api/submissions/:id` | **Student only** — save a draft, or hand it in |
| POST | `/api/submissions/:id/unsubmit` | **Student only** — take a hand-in back to edit it |
| PATCH | `/api/submissions/:id` | **The mentor who set it** — accept, or ask for changes |
| POST | `/api/submissions/:id/files` | **Student only** — attach a file (10 MB, 5 per hand-in); saves a draft |
| GET | `/api/submissions/:id/files/:fileId` | The student, or the mentor who set it — download, always as an attachment |
| DELETE | `/api/submissions/:id/files/:fileId` | **Student only** — remove a file, unless the work is handed in |

## Socket.IO events

**Client → server:** `user-online`, `send-message`, `typing`, `stop-typing`,
`mark-read`, `mark-group-read`, `join-group`, `leave-group`,
`send-group-message`, `group-typing`, `group-stop-typing`

**Server → client:** `online-users`, `user-status-change`, `user-added`,
`user-updated`, `new-message`, `message-sent`, `user-typing`,
`user-stop-typing`, `messages-read`, `new-group-message`, `group-user-typing`,
`group-user-stop-typing`, `new-announcement`, `announcement-deleted`,
`mentorship-updated`, `goal-updated`, `session-updated`, `conversation-read`,
`group-activity`, `group-read`, `group-receipt`, `resource-added`,
`resource-removed`, `feedback-updated`, `assignment-changed`, `work-notice`,
`error`

---

## Security

What is actually enforced, since a chat app with roles invites the question:

- **Identity.** Every REST request carries the caller's Firebase ID token;
  every socket carries it in the handshake. The server verifies the signature
  against Google's public certificates and checks the audience and issuer
  match this Firebase project. Handlers then read the caller from the verified
  token — **never** from an id in the request body.
- **Ownership.** You can only edit your own profile, change your own role,
  read conversations you are part of, delete announcements you wrote, and add
  yourself to a group.
- **Roles.** Mentor-only actions re-read the role from MongoDB rather than
  trusting anything the client sent, so a client cannot promote itself.
- **Admin.** Granted solely by the `ADMIN_EMAILS` allowlist at sign-in. The
  role picker, the profile switcher and the self-service role endpoint all
  refuse it, and the admin endpoint cannot grant it either — otherwise one
  compromised admin account would be enough to mint more.
- **Group membership.** Both `join-group` and `send-group-message` check
  membership, as does the REST history endpoint. Joining a room you don't
  belong to is refused.
- **Suspension.** Checked once in `requireAuth` and the socket handshake, not
  per route, so there is no endpoint left open by omission. Suspending also
  disconnects any live socket immediately. Sign-in still succeeds, so the
  person can be shown why rather than failing blankly.
- **Verification.** The ✓ badge means an administrator reviewed the submitted
  evidence — nothing more, and it cannot be self-assigned. Only a *pending*
  request can be decided, so one admin cannot silently overturn another.

No service-account key is needed: verifying an ID token only requires Google's
public certificates. Set `FIREBASE_PROJECT_ID` and the server runs.

## A feature that is built but switched off

**Session ratings** — a `Feedback` model, three endpoints, a `Stars`
component and 27 tests — are complete and passing, but hidden. A five-star
score sits oddly in a two-person mentorship: the number adds little the
session notes do not already say, and rating the person helping you nudges
the relationship towards a marketplace.

The **server half is deliberately left switched on**. The endpoints stay
mounted and their tests keep running, because dead code that nothing
exercises rots — if the routes were commented out and the tests skipped,
turning this back on later would mean debugging three endpoints that had
drifted out of step with the models around them. Kept live and tested,
flipping `FEATURES.sessionRatings` in `src/lib/features.js` is the whole job.

---

## Known limitations

Worth stating plainly rather than discovering later:

- **Presence is connection-based.** "Online" means "has a live socket", so a
  half-closed connection can leave a stale green dot until the socket times
  out.
- **Only conversations page back.** One-to-one and group chats load earlier
  messages on request. The announcement feed shows the latest 50 and the other
  lists load whole.
- **Rate limits cover some actions only,** and in this process's memory.
  Messages, reports, uploads and sign-ins are limited per account, and the
  assistant has its own limits; posting announcements is not limited.
- **Rubric coverage is experimental and off by default.** It did not meet its
  accuracy bar: see [PROJECT_BRIEF](docs/PROJECT_BRIEF.md).
- **The assistant and rubric coverage run on synthetic databases only,** by a
  list in code. The free model tiers may use what they are sent.
- **Sessions do not leave the app.** There is no calendar export and no
  reminder before one starts — you find out a session is coming by opening
  Mentorship. Times are stored as UTC and rendered in each viewer's own
  timezone, so two people in different places see the same moment correctly,
  but neither gets told about it.

`docs/BUILD_NOTES.md` keeps a running log of every meaningful change — what was
built, which files moved, the design decisions and their tradeoffs.
