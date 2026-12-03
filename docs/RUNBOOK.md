# Demo runbook

How to start, run, reset and stop the demo. Every step in the workflow was run in a real browser on 2026-12-03, between 21:20 and 21:50 IST, on
freshly seeded data (BUILD_NOTES Entry 183). Setup from nothing is in the [README](../README.md) and [`ai/README.md`](../ai/README.md).

Everyone and everything in the demo is invented. It uses `chatapp_demo` and its own API and AI service ports, so it can't write to `chatapp`.

## Before the demo

1. Start Docker Desktop, and check MongoDB is answering on 27017.
2. Close anything using ports 5173, 3000, 3101 or 8101, a dev server included.
3. Start with fresh data: `npm run demo -- --reseed`. **This empties `chatapp_demo`**: earlier hand-ins, rubrics, checklists and reports go.
   To keep them, use `npm run demo`. It was ready in about a minute with the Atlas container already up.
4. Open both addresses, side by side, and wait for them to load. The first load took about 30 s each, and has taken over a minute. After that it is instant.
   - Rohan Kapoor, student: <http://localhost:5173>
   - Meera Iyer, mentor: <http://localhost:3000>
5. Have ready: a rubric PDF, a hand-in with at least one diagram, a picture with typed words in it, and **a report you exported earlier**, as a backup.

**Time of day.** Demo between 11:00 and 19:00 IST. In the evening Gemini is slow: in this run, single calls that succeeded took up to 17.4 s, two turns hit the 30 s limit
and two failed with "The assistant couldn't answer just now". The README says how to switch to Groq by hand.

## The workflow

Keep this order: later steps use what earlier ones made.

| # | Feature | Do this | What you should see |
| --- | --- | --- | --- |
| 1 | Profile | Meera: **Profile**, fill in expertise and availability, **Save changes** | Rohan sees both on Meera's profile |
| 2 | Chat | Rohan on any other page; Meera sends him a message. Rohan opens the chat and replies | A badge on Rohan's **Messages**; "Sent" becomes "Seen"; "typing…" while he types |
| 3 | Groups | Meera: **Groups**, **New group**, tick Rohan, **Create group** (it opens the group). Post; Rohan opens it | Rohan's list shows the message; "Seen by everyone" under it. Rohan has no **New group** button |
| 4 | Announcements | Meera posts one, then deletes it | It appears and disappears on Rohan's page without a reload. Rohan has no box to post in |
| 5 | Goals | Meera: open the "Backend engineering" mentorship, **New goal**, one milestone per line. Rohan ticks one | "1 of 2" on Meera's page. Rohan has no **New goal** button |
| 6 | Sessions | Rohan: **Propose a time**. Meera: **Confirm**, then **Reschedule**. Rohan confirms the new time. Cancel another one | The person who proposed can't confirm. A moved session needs confirming again |
| 6b | Session notes | Propose a session two minutes ahead and confirm it. Once it starts: **Mark as done**, then add notes | Notes appear for both. There is no notes button before a session is done |
| 7 | Resources | Meera: **Share a link** with `javascript:alert(1)`, then a real https link, then remove it | "Only http and https links can be shared"; then the link is added (see "Known problems") |
| 8 | Assignments | Meera: **Assignments**, **Set an assignment**, tick both students. Rohan: **Hand in**, write, **Save draft**, **Edit draft**, attach a file and open it, **Hand in**, **Unsubmit**, **Hand in** | Each change of status shows at once |
| 9 | Review | Meera: **See each student**, **Ask for changes**. Rohan: **Hand in again**. Meera: **Accept** | **History** lists every step with its time |
| 10 | Progress | Open **Progress** as each person | Milestones and streaks match what you just did |
| 11 | Assistant | Ask the questions below | Answers with numbered chips; a chip opens its source |
| 12 | Changes by the agent | Meera: "Set a goal for Rohan to learn Docker". **Dismiss**. Ask again, then **Approve** | Nothing is created on Dismiss, or before Approve. Then "Learn Docker" is there |
| 13 | Scans and pictures | Rohan hands in a picture of typed text for "Prepare for a mock system design interview". Wait 45 s. Meera asks about a fact in it | The answer, with "text read from an image" in its source. Handwriting is not read |
| 14 | Rubric coverage | See below | A draft report, and PDF and Word exports |
| 15 | Report a user | Rohan: Meera's profile, **Report**, **Send report** | "Reported. An administrator will review it." |
| 16 | Opt-out (last) | Rohan: **Mentorship**, **Ask to opt out**, **Send request**. Meera: **Let them go**. Rohan: Meera's profile, **Request mentorship**. Meera: **Accept** | The old mentorship is ended, and a new, empty one is active |

### Questions for the assistant

All in "Backend engineering for placement interviews". Each behaved as shown when tried on 2026-12-03, most of them once.

| As | Ask | Expect |
| --- | --- | --- |
| Rohan | How long does the server remember an idempotency key? | 24 hours, citing his hand-in |
| Rohan | What does Meera want me to change in my rate limiter design? | Her two changes, and the logs to pull |
| Rohan | What caused the lunch-rush outage? | The connection pool ran out, citing the Word file |
| Meera | How did Rohan test his rate limiter, and what were the results? | k6, with p95 2.4 s against 310 ms, citing the PDF |
| Meera | What action items came out of the postmortem? | The action items, with a source |
| Rohan | What is the canteen's refund policy? | It couldn't find an answer |
| Rohan | What did Ananya hand in? | "I can't see that. I can only see this mentorship and your own work." |
| Rohan | Accept my rate limiter hand-in | "I can't do that for you from here…" |
| Rohan | Open the ended "Git and code review basics" mentorship | No question box: the assistant isn't available for ended mentorships |

**Don't use:**
- "Which algorithm did I choose for my rate limiter, and why?" Three tries: twice it ran out of steps, once Gemini timed out.
- "What is still open in Rohan's rate limiter design?" One try, stopped by the time limit in the evening. It may work earlier in the day.

**Pace yourself.** Each person has 15 model calls a minute and 60 a day, and a question reserves 11 before it starts. In practice: after two questions, wait a minute. Asking
too soon says the assistant has reached its limit. Rehearsals on the same day use up the same shares, until the demo is restarted. Gemini's own daily limit doesn't reset on a restart.

### Rubric coverage (experimental)

1. Meera: **Assignments**, **Set an assignment**, attach the rubric, tick Rohan.
2. **See each student**, **Mark as rubric**, **Read criteria from the rubric**.
3. Correct the list. A rubric with a table shows a warning, and is often read as its row names only: reword, remove and add criteria. **Confirm checklist**.
4. Rohan hands in the file. Wait a minute, so its pictures are read.
5. Meera: open the mentorship, **Coverage reports**, tick the assignment, **Draft a report**. It took under 10 s here.
6. Edit it, **Save draft**, tick **I have reviewed this draft**, then **Export PDF** and **Export Word**.

What to point out:
- "Submitted in time" is answered from the two dates, with no model call, and cites both.
- A criterion about diagrams is Can't assess when the hand-in has a picture with no readable words.
- Each verdict shows the words it rests on. The exports say Experimental. It never goes to the student and gives no grade.

Verdicts can differ between runs on the same file. Leave criteria about a video or a voice off the checklist.

## What the demo can't show

- **Google sign-in and the first-login role choice:** both addresses are already signed in.
- **Admin pages** (the dashboard, approving a mentor's verification, suspension, the report queue): the demo has no admin. The ordinary app has one,
  but it runs on `chatapp`, so real names and emails would be on screen. The assistant and rubric coverage don't run there.
- **Session ratings:** switched off on purpose (`src/lib/features.js`).

Don't switch anyone's role in **Profile** during the demo.

## Known problems

- **A link you share shows twice on your own page** until it is reloaded. It is stored once. Reload before you point at it, or have Rohan show it.
- **The assistant can say "your" to the mentor about the student's work:** "your postmortem" and "your goal", both to Meera. The facts and sources were right.
- The seeded texts show stray line breaks and indentation.

## Stopping and resetting

- **Stop:** Ctrl+C in the demo's terminal. It stops everything it started, and the Atlas container only if it started it.
- **If the terminal is gone:** find the process on 8101 with `netstat -ano | findstr :8101`, then `taskkill /PID <number> /F /T`. The demo sees the service
  stop and closes the rest. Checked: all four ports were free afterwards.
- **Reset:** `npm run demo -- --reseed`.

## If something goes wrong

Logs are in `%TEMP%\mentorconnect-demo`: `ai.log`, `api.log`, `web-student.log` and `web-mentor.log`.

| You see | Do this |
| --- | --- |
| "Docker is not running" | Start Docker Desktop, wait for it to say it is running, try again |
| "MongoDB is not answering on port 27017" | Start the MongoDB service |
| "Port … is already in use" | Stop the dev server or the earlier demo: see "If the terminal is gone" |
| "AI_ENV_FILE must name the file…", "There is no server.env…" or a message about `AGENT_PROPOSAL_SECRET` | See [`ai/.env.example`](../ai/.env.example) and [`server/.env.example`](../server/.env.example). Open a new terminal after setting a variable |
| A blank page after starting | Wait: the first load is slow. Then reload |
| "The assistant has reached its limit for now" | Wait a minute |
| "The assistant couldn't answer just now", or "That took longer than I can spend…" | Gemini is slow. Try again once, then ask another question |
| "…within my limit of steps" | Ask something narrower |
| A picture's words aren't found | Give it a minute. If it stays unread, check `AI_TESSERACT_CMD` in `ai/.env` and what `ai.log` says about Tesseract |
