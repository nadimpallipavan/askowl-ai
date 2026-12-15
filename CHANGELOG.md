# Changelog

## 0.27.0 — 2026-12-14 — Developer API
- Public API at /v1 for a business's own website, app or back office (Growth, Pro, free trial, early access):
  answers (English/Spanish, handoffs as tickets), tickets and adding the customer's contact details,
  services, free times, booking and cancelling appointments, adding and removing knowledge, and calls with
  transcripts. Same rules as the chat and phone (never double-booked, alerts, webhooks).
- API keys: created and revoked by admins in the new Developers page, shown once, stored only as a SHA-256
  hash, "last used" shown, up to 20 per business, 120 requests a minute each.
- Its own OpenAPI spec at /v1/openapi.json (only the public API; the internal API stays private).
- Developer guide at /developers/: three ways to connect, quick start in curl, JavaScript and Python, keys and
  security, errors and limits, every endpoint, webhooks with signature checking, the widget, and the spec.
- Homepage: Developers link, "Developer API" in Growth and Pro and in the feature comparison.
- API tickets accept contact details like website chats do.

## 0.26.0 — 2026-12-14 — Plans, free trial, Stripe billing and a new look
- Plans: Starter ($19), Growth ($49), Pro ($99) a month, or yearly with 2 months free ($190, $490, $990).
  Limits per plan: phone minutes (100 / 500 / 1,200), team members (3 / unlimited), website pages per import
  (25 / 50), features (Growth: Slack, Zapier and webhooks; Pro: invoice checks and research). Extra minutes
  aren't sold yet, so a plan's minutes are the cap.
- Free trial for every new business: 14 days (TRIAL_DAYS), everything in Growth, 30 phone minutes, no card.
  When it ends without a plan, chat and phone stop answering (politely) and the dashboard keeps working.
  Businesses from before this release keep "Early access": everything, no limits.
- Stripe billing (works in test mode): products and prices created automatically, Checkout (no charge until
  the trial ends), instant prorated plan changes, Stripe's portal for cards, invoices and cancelling, and a
  signed webhook that keeps plans in sync (paid, changed, payment failed with a 7-day grace, cancelled).
  With no STRIPE_SECRET_KEY, billing is off and nobody is ever locked out.
- Dashboard: Billing page (plan, status, usage meters, plan cards, monthly/yearly), a trial/paused banner,
  and a clear "Not included in your plan" panel with See plans on locked features.
- New look: homepage redesigned (evergreen and brass, Schibsted Grotesk and Figtree hosted on our server,
  a new owl logo and app icons), a hero that plays a real call, product pictures, monthly/yearly pricing,
  a full feature comparison, trial-first wording and a refreshed FAQ. Dashboard, privacy and terms match.
- Privacy and terms updated for the trial, paid plans and Stripe.
- Fix found by the end-to-end test: form data for Stripe is now sent the way the HTTP library expects.

## 0.25.0 — 2026-12-14 — Office hours
- Settings → Office hours (off until turned on): weekly hours (or "Copy booking hours"), closed days with a
  reason (holidays), your own "we're closed" message, and a number for urgent calls after hours.
- Live answer to "Are you open now?", "What time do you close?", "¿Están abiertos?" ("Yes, we're open now
  until 5:00 PM" / "We're closed right now (Christmas). We'll be back on Monday at 9:00 AM."). Only whole
  open-now questions: "Are you open on Saturdays?" is still answered from your documents.
- Calls after hours: the greeting adds that you're closed and when you're back. Questions for a person go to
  the after-hours number if set; otherwise "Our team ... will call you back tomorrow at 9:00 AM".
- Website chat after hours: a notice when the chat opens, and handoffs say when the team will reply.
- Tickets that came in while closed are tagged "After hours". Spanish wording for all of it.
- Fix: a "Saved." message timer no longer wipes an error shown just after it (Office hours form).

## 0.24.0 — 2026-12-14 — Spam call protection
- Settings → Spam calls, on for every business by default ("Check suspicious callers"):
  - Hidden numbers, caller IDs that fail the carrier's STIR/SHAKEN check (Twilio `StirVerstat`, Telnyx
    `ShakenStirValidated` / `ShakenStirAttestation` C) and numbers calling 4+ times in 10 minutes hear
    "To reach us, please press 1" (plus "Para continuar, oprima uno" when Spanish is on) before the assistant
    answers. Press 1 → normal call. Nothing, another key or hanging up → ended as spam.
  - "Check every new caller" (strict): first-time numbers press 1; numbers that got through before skip it.
  - "Off": only the block list.
- Block and allow lists: exact numbers or prefixes ending in * (like +1900*). Blocked numbers are rejected
  before answering (`<Reject>`), so they use no minutes. Allowed numbers skip every check.
- Sales pitches and robocall scripts ("your car's extended warranty", "verify your Google listing", "this is
  an automated message", ...) are ended politely; ordinary customer questions aren't matched.
- Auto-block (can be turned off): sales scripts, and numbers that fail the press-1 check twice in 30 days.
- Spam calls make no tickets, emails, push notifications or handoffs. Calls page: a "Spam blocked" tab
  with the reason for each, "Block this number" on real calls and "Not spam" (always allow) on spam ones.
- Existing phone tests now send a caller number, as real carriers do.

## 0.23.0 — 2026-12-14 — Spanish
- Settings → Languages: answer customers in Spanish too. Needs nothing from the business: its documents can
  stay in English.
- Website chat: Spanish when the visitor writes in Spanish or their browser is set to Spanish, with an
  English / Español button. Everything is in Spanish: greeting, answers, contact form and intake questions,
  booking (Spanish day names, 24-hour times), error messages and the confirmation email.
- Phone: "Para español, oprima dos" after the greeting; then a Spanish voice (VOICE_NAME_ES, default
  Polly.Lupe), Spanish speech recognition (es-US), Spanish answers, intake questions and goodbyes.
- How answers work: the Spanish question is translated to English, searched as usual, and the answer is
  translated back. A translation is only used when every number in it (prices, minutes, dates) is unchanged;
  otherwise the English text is shown with a Spanish note. Times are turned into 24-hour times before
  translating, so "5 PM" can't come out as "5 in the morning". Answers say "(Traducido automáticamente del
  inglés.)" (not read out on calls). Pages written in Spanish are answered from as they are.
- Translation runs on the server, free: Helsinki-NLP OPUS-MT English↔Spanish (Xenova's quantized ONNX
  files, pinned versions, checked by SHA-256, about 225 MB, built into the image). About 530 MB of memory
  per server process, loaded only when a business has Spanish on. With an AI key set, the AI is used
  instead when the models aren't installed. TRANSLATION=off turns it off.
- The team sees Spanish questions with an ES tag and an English translation (Tickets, Live chats, Calls),
  plus the English answer it was translated from. Insights groups Spanish questions with English ones.
- Benchmark: 49 questions written in Spanish by hand: 44 right, 0 wrong, 5 handed to the team.
  English results unchanged (48 right / 0 wrong; reworded 16 / 0).

## 0.22.3 — 2026-12-14 — Security tidy-up from the live test
- The API reference pages (/docs, /redoc, /openapi.json) are off in production, so outsiders can't list
  every endpoint. They still work on your own computer.
- New security headers: the dashboard can't be shown inside another website's frame (stops click-tricks),
  and the browser blocks camera, microphone, location and payment access the site never uses.
- Fix: importing AskOwl's own homepage (srv2272263.hstgr.cloud) failed with "Addresses on private or internal
  networks are not allowed", because the server sees its own name as an internal address. Pages on this
  server's own address (PUBLIC_BASE_URL) are now read straight from the app (INTERNAL_BASE_URL, default
  http://127.0.0.1:8000). Only public pages: the API, phone hooks, dashboard and API reference are never read
  this way, and every other private address stays blocked. Works in Research links too.
- Fix: a page that redirects only to add a slash (/pricing → /pricing/) no longer loops during an import.
- /api/info now shows the running version. Check a deploy with:
  curl -s https://srv2272263.hstgr.cloud/api/info
- Sample AskOwl FAQ updated with the current prices ($19 / $49 / $99, $0.08 a minute), Google sign-in,
  website import, live chat, the phone app and call transcripts.
- Live test on the real site: 48 of 48 feature checks and 23 of 23 screen checks pass.

## 0.22.2 — 2026-12-14 — Fix from full end-to-end testing
- Fix: when two sections of a page were about similar things, the wrong one could win. "Price of a dental
  cleaning" answered with the teeth-whitening price, because the checker scored both price sections alike.
  Among sections the checker accepts, the one that shares the question's own words now wins
  (SEMANTIC_KEYWORD_WEIGHT, default 4). Benchmark unchanged: 48 right / 0 wrong, reworded 16 right / 0 wrong.
- Full end-to-end test of every feature on a production-like copy (Postgres, 2 server processes, meaning
  search on): 92 feature checks and 44 screen checks pass (owner, agent and phone screens; customer chat,
  contact form with intake questions, booking, live chat).

## 0.22.1 — 2026-12-14
- Tickets table: the "Assigned" menu is wide enough to read, "Mark done" stays on one line, and long
  email addresses wrap instead of stretching the table.

## 0.22.0 — 2026-12-14 — Questions before a handoff
- Settings → Questions before a handoff: up to 6 questions per business (short or longer answer, phone,
  email, or pick one option), each required or not, and asked in the chat, on the phone, or both.
  Reorder, remove, and ideas for common businesses.
- Website chat: the questions appear in the contact form after a handoff, with checks (required answers,
  valid email or phone, options).
- Phone: after a handoff, AskOwl says how many questions it has, asks them one by one, repeats a required
  one once if it hears nothing, matches spoken choices to the options, then transfers the call or says
  the team will call back. Email and phone-number questions are skipped on calls.
- Answers are saved on the ticket (with the question as worded at the time), shown in the ticket, appear in
  the call transcript, and are sent to connected systems with the handoff.updated webhook.

## 0.21.0 — 2026-12-14 — Call transcripts and summaries
- New Calls page: every call from the last 30 days with an outcome (answered by AI, passed to your team,
  transferred, no question asked, not answered because of the minute limit), its length, a short summary,
  and the full transcript: greeting, what the caller said, AskOwl's answers, silences, transfers and limits.
  Each question links to its ticket; voice tickets link back to their call, and chat tickets to their chat.
- Summaries are written when the call ends, from the facts of the call. If an Anthropic or OpenAI key is
  set, the AI writes them from the transcript instead.
- New webhook event `call.ended` with the summary and transcript (e.g. to log calls in a CRM via Zapier).
- Fix: a closing like "Thanks, goodbye" or "No that's all, thank you" now ends the call politely instead of
  being treated as a question (which could transfer the call). Only exact phrases were recognised before.

## 0.20.0 — 2026-12-14 — Phone app and push notifications
- The dashboard is now an installable app (no app store): app icon, full-screen standalone mode, an
  offline page, and shortcuts to Live chats and Tickets. iPhone: Share, then Add to Home Screen; Android:
  Install app. My account shows the right steps for the device.
- Push notifications (Web Push) to phones and computers, even when AskOwl is closed: a customer needs a
  person (to everyone with handoff alerts on), a new message in a live chat you joined (to you only),
  and new bookings (to everyone with notifications on). Tapping one opens the right screen.
  Per-device on/off, a list of your devices, and a test button. Logging out turns them off on that device.
- The server makes its own signing key (VAPID) once and keeps it in the database; messages are
  encrypted end to end. Only real push services are accepted as addresses; removed devices are cleaned up.
- Phone layout: top bar with the screen name and a badge, slide-out menu, larger tap targets, no zoom
  on form fields, safe areas on iPhones. New dependency: pywebpush.

## 0.19.1 — 2026-12-14
- Handoff replies no longer promise "I'm connecting you … now" when nobody may be free; they say the
  question is passed to the team ("I'll let our team know you'd like to talk to a person").

## 0.19.0 — 2026-12-14 — Live chat takeover
- New Live chats page (every role): website conversations from the last two days, people who want a
  person first, with "On the website now" when the visitor's page is open.
- Join a chat to reply yourself: AskOwl goes quiet, the visitor sees "<name> from the team is here" and
  your messages within about 3 seconds. Hand it back to the AI or end the chat at any time. Only the
  person who joined can reply; others see who is replying.
- The widget keeps one conversation per visitor while they browse the site (same tab), shows the
  history when they reopen it, marks new team replies with a red dot, and after a handoff says that
  someone from the team can join.
- Live chats badge and pop-up when a visitor wants a person; AI answers in chats are still saved as
  tickets (linked to the chat) for Insights and accuracy.
- Each chat has a private key held by the visitor's browser (only its hash is stored), sent in a header.

## 0.18.1 — 2026-12-14 — Privacy policy and terms
- New /privacy/ and /terms/ pages (needed for publishing Sign in with Google, and for any professional
  site): what we collect from businesses and their customers, how it's used, who it's shared with
  (hosting, email, phone company, Google sign-in, connections the business sets up), retention, choices,
  security. The contact address comes from CONTACT_EMAIL.
- Links in the homepage footer, and "By continuing you agree to the Terms and Privacy policy" on the login screen.

## 0.18.0 — 2026-12-14 — Sign in with Google, live dashboard
- "Continue with Google" on the login and sign-up screens, and on team invites. New people pick a
  business name in one step. Google's signed token is checked on the server against Google's public
  keys (our client ID, issuer, expiry, verified email). An existing email account is linked to the
  Google account the first time; a different Google account with the same email is refused. Google
  users can choose a password later in My account. Set GOOGLE_CLIENT_ID to show the button.
- Live dashboard: the dashboard checks a small summary (/api/pulse) every 4 seconds (30 when the tab
  is in the background). New handoffs and bookings pop up, the Tickets badge and tab title count update,
  and the screen you're on refreshes, unless you're typing, then a "New updates" button appears.
  A green "Live" dot shows it's connected.
- Optional pop-up alerts from the browser (My account), even when AskOwl is in another tab.

## 0.17.0 — 2026-12-14 — New homepage
- Redesigned homepage after studying competitors' pages (Rosie, Goodcall, Smith.ai, Dialzara, Upfirst,
  My AI Front Desk, Chatbase, Tidio): a clear promise, an animated example (answer, booking, handoff),
  real proof (our 87-question test: 64 right, 23 handed to a person, 0 wrong), the problem it solves,
  features grouped by job (answers, books, hands off, learns), how it works, industries with example
  questions, trust promises, pricing and an expanded FAQ.
- New planned prices after early access: Starter $19 (100 phone minutes), Growth $49 (500), Pro $99
  (1,200); extra minutes $0.08. A table compares them with the entry prices of popular AI receptionists
  ($25–$99) and chatbot tools ($32–$40), with the source and date of those figures.
- The example conversation plays in once (not with "reduce motion"); works on phones; skip link.

## 0.16.0 — 2026-12-14 — Import from your website
- Knowledge base → Import from your website: type the site's address and pick a page limit (10, 25 or 50).
  AskOwl reads the business's own pages in the background and adds each as a document marked "Website",
  with progress on screen and a list of every page (added, updated, unchanged, or why it was skipped).
- Reads only the same site (www. and the bare domain count as one), follows the sitemap and links,
  respects robots.txt (including Crawl-delay) and "noindex" pages, includes linked PDFs, and skips
  images, downloads, addresses with ?query parts and pages that need JavaScript.
- Clean text: menus, headers, footers, hidden parts, scripts and styles are left out; the page's
  <main>/<article> is used when it has one; headings become sections; repeated pages are skipped.
- Running it again updates pages already imported (matched by address) instead of adding copies;
  unchanged pages are left alone.
- Safe: public internet addresses only (every redirect re-checked), 2 MB per page (10 MB per PDF),
  a pause between requests, a 5-minute limit, one import at a time and 6 per hour per business.

## 0.15.0 — 2026-12-14 — Connections (webhooks)
- New Connections page (admins): add an address and AskOwl sends events to it the moment they happen:
  new handoff, handoff changed (contact details left, assigned, closed, reopened), appointment booked,
  appointment cancelled. Works with Zapier, Make, Slack, Discord or the business's own system.
- Slack and Discord addresses are recognised and get a short readable message; everything else gets
  JSON with a one-line `summary` plus the full details.
- Each request is signed (`X-AskOwl-Signature`, HMAC-SHA256 with the connection's secret); secrets can
  be renewed. Send test button, last-send status and the last 50 sends with results.
- Safe sending: https only, public internet addresses only (checked when saved and before each send),
  redirects not followed, 10-second timeout. Failed sends are retried after 5 and 30 seconds; a
  connection is paused after 15 failures in a row and can be turned back on. Up to 5 per business.
- Sending happens in the background, so customers and the team never wait for it.

## 0.14.0 — 2026-12-14 — Answers reworded questions (meaning-based search)
- Questions are now matched by meaning as well as by keywords, on the server itself: no API key and
  no cost per question. "Do you do hygiene visits?" finds the section about cleanings.
- A second small model checks whether the best section really answers the question before AskOwl
  replies; if it isn't sure, the keyword rule can still answer, otherwise the question goes to the
  team as before.
- Measured on 87 test questions from three sample businesses (scripts/benchmark_answers.py):
  original questions 48 right / 0 wrong (was 47 / 0); reworded questions 16 right / 0 wrong
  (was 9 right / 1 wrong). The rest are handed to a person, never guessed.
- Long sections: the reply keeps the sentences closest in meaning to the question.
- Each section's meaning is calculated once (at upload, or on first use for existing documents) and
  saved. Models are built into the server image (about 150 MB); nothing is downloaded while running.
- Settings shows the search in use. SEMANTIC_SEARCH=off turns it off; if the models can't load, keyword
  search is used automatically. Uses about 430 MB more memory per server process; WEB_WORKERS sets
  the number of processes (default 2). New dependency: fastembed (ONNX Runtime).

## 0.13.0 — 2026-12-14 — Online booking and calendar sync
- Businesses list services (name, length, price) and weekly opening hours in Settings, with a time
  zone, minimum notice and how far ahead customers can book.
- Website chat: "Book a time" button, and booking requests ("Can I book an appointment?") open a
  booking flow: service, day, free time, name and email or phone. Changing or cancelling still goes
  to the team.
- Free times are worked out in the business's time zone; a time is offered only inside opening hours,
  after the minimum notice, and when it doesn't overlap another booking. Booking re-checks under a
  database lock, so two people can't take the same time. Past times are refused.
- Appointments page for the whole team: upcoming, past and cancelled; cancel; book for a caller or
  walk-in (optionally outside opening hours, never on top of another booking).
- Emails: confirmation to the customer (if they gave an email) and an alert to the team.
- Calendar sync: a private link (.ics) that Google Calendar, Apple Calendar and Outlook subscribe to;
  "make a new link" turns the old one off.
- Homepage and sample FAQ mention booking. New dependency: tzdata (time zones on slim images).

## 0.12.0 — 2026-12-13 — Homepage
- New homepage at `/` that explains AskOwl to a business owner: what it does, how to set it up in
  three steps, how it avoids made-up answers, early-access pricing, and common questions.
  "Start free" opens the sign-up form; works on phones.
- The dashboard moved to `/app/`. Old links (invite and reset emails, `/#tickets` and so on) are
  forwarded automatically. Emails now link to `/app/`.
- Optional live chat on the homepage: set DEMO_BUSINESS to a business slug (for example your own,
  with docs/samples/AskOwl FAQ uploaded) and visitors can try it. CONTACT_EMAIL adds a Contact link.
- Fonts are hosted on the server (SIL Open Font License), so visitors' browsers don't contact a
  font service.

## 0.11.1 — 2026-12-13
- The web app and the chat widget are served with `Cache-Control: no-cache`, so after an update
  every browser (including visitors on customers' websites) gets the new version at once. Unchanged
  files are answered with "304 Not Modified", so it stays fast.

## 0.11.0 — 2026-12-13 — Handoffs your team can act on
- Website chat: when a question goes to the team, the visitor can leave their name and email or
  phone. A per-ticket secret code (HMAC of the ticket id) stops anyone writing on other tickets.
- Email alert to the team for every new handoff from the website or phone (not from Try it), sent
  in the background so nobody waits. Each person can turn alerts off in My account. At most
  HANDOFF_ALERTS_PER_HOUR (10) alert emails per business per hour.
- Tickets: assign to a team member (any role), internal notes, and a history of who did what
  (`ticket_events`): contact left, assigned, note, done, reopened. "Assigned to: me / nobody" filter.
  Ticket detail panel with clickable email/phone. `GET /api/members` lists the team for any role.
- Closing from Insights ("Answer this", "Close tickets") is recorded in the history too.
- My account: change your name (shown on tickets) and the alert setting (`PATCH /api/auth/me`).
- Database upgrade: tickets.assigned_to_id/contact_name/contact and users.notify_handoffs added at
  start-up; new `ticket_events` table. Removing a member unassigns their tickets but keeps history.

## 0.10.0 — 2026-12-13 — Forgot password and login protection
- "Forgot password?" on the login screen emails a reset link (works once, expires after
  RESET_MINUTES = 60; only its SHA-256 is stored). The reply is the same whether or not the email
  has an account, so nobody can use it to find out who has one.
- Any password change (reset or My account) logs out every other device: logins carry a version
  that must match `users.token_version`. My account keeps you logged in on the current device.
- Login protection: 10 wrong passwords for an email in 15 minutes pauses that email; 30 from one
  visitor address pauses that visitor. Reset requests: 3 emails per address and 10 requests per
  visitor per hour. A successful reset clears the pause.
- One shared rate limiter (`app/core/ratelimit.py`) for logins, resets and the chat widget; old
  entries are cleaned up so memory doesn't grow.
- Invite and reset emails share one escaped HTML layout.
- Fixes: after being logged out, the login box now opens on "Log in" (it could stay on "Create
  account"); a late "logged out" reply from an old login can no longer end a newer login.
- Database upgrade: `users.token_version` added at start-up; new `password_resets` table.

## 0.9.1 — 2026-12-13 — Invite emails
- Team invites can be emailed automatically over SMTP (Gmail app password, Brevo, or any SMTP
  service; settings SMTP_HOST/PORT/SECURITY/USER/PASSWORD/FROM/FROM_NAME). No new packages.
- Branded invite email (plain text + HTML, every name escaped). The link is still shown on the
  Team page as a backup; if sending fails, the reason is shown and the link can be copied.
- "Email the link to them" option per invite; "Send me a test email" button (`POST /api/team/test-email`).
- `/api/info` reports whether email is on. Email is off when SMTP_HOST is empty.

## 0.9.0 — 2026-12-13 — Team members and roles
- A business can have several logins. Roles: **owner**, **admin**, **agent**.
  Agents handle tickets and use Overview, Insights, Try it, and view the knowledge base and test
  results; admins and owners can change documents, settings, tests, phone, invoices and research.
- Rules are checked on the server (403 for agents), not only hidden in the screens.
- Team screen: invite by private link (send it yourself), change roles, remove members, cancel invites.
  Links work once, expire after INVITE_DAYS (7), and only their SHA-256 is stored. A new invite to
  the same email replaces the old link.
- Owners are protected: only owners add, change or remove owners; nobody changes their own role or
  removes themselves; a business always keeps one owner. Removing someone ends their login at once.
- My account screen: change your password (`POST /api/auth/password`).
- Database upgrade: existing logins become owners (new `users.role` column, added at start-up).

## 0.8.1 — 2026-12-13
- Browsers load the new screens right after an update (version tag on scripts and styles;
  bump `?v=` in frontend/index.html with each release).

## 0.8.0 — 2026-12-13 — Lower-cost phone line, call limits and minutes counter
- Phone lines can run on **Telnyx** as well as Twilio (chosen per business under Website & phone).
  Telnyx's TeXML uses the same XML, so one call flow serves both; Telnyx calls use the speech
  engine in TELNYX_SPEECH_ENGINE (default Deepgram).
- Minutes counter: every call is stored; the carrier's "call ended" webhook
  (`/voice/<slug>/status`) records its length. Each call rounds up to the minute, like carriers bill.
- Phone usage on Website & phone: minutes and calls this month, estimated cost
  (TWILIO_COST_PER_MINUTE / TELNYX_COST_PER_MINUTE), minutes per day and the latest 20 calls.
- Limits per business: minutes per month (then calls go to the staff number, or callers are asked
  to call back) and longest call (the call is wrapped up after it). 0 means no limit.
- Webhooks accept form or JSON posts. Gather's action URL is now absolute (from PUBLIC_BASE_URL).
- Database upgrade: new columns are added to existing databases at start-up, keeping all data.

## 0.7.0 — 2026-12-13 — Research assistant
- New Research screen: ask a question, add up to 5 links; AskOwl reads them and returns the sentences
  that answer it (offline) or a written report (with an AI key), each fact linked to its source.
- With an Anthropic key and no links, Claude searches the web itself (web search tool
  `web_search_20250305`, capped by RESEARCH_MAX_SEARCHES, ~$0.01 per search).
- "Save to knowledge base" turns a report into a document the assistant answers from.
- Safe link fetching: only public http(s) addresses (blocks localhost, private networks, cloud
  metadata), re-checks every redirect, size and time limits.
- Fixes: times from SQLite are marked UTC (dates now match everywhere); HTML pages no longer
  include their <title> text; report titles are stripped of markup.

## 0.6.0 — 2026-12-13 — Invoice auditing per business
- Each business saves its own vendor contracts (agreed unit prices, optional measured usage).
- Upload invoices as PDF (tables are read) or text (pipe or space-separated columns); the right
  contract is picked from the vendor name, or chosen by hand.
- Item names are matched flexibly ("Origin Shield" = "Origin Shield (monthly)", typos tolerated).
- Flags: price above contract, more than you used, charged twice, maths error, not in contract,
  total doesn't add up. History with status (needs review / disputed / resolved / approved),
  total overcharges found and money recovered.
- Sample invoice PDF with 4 planted problems: docs/samples/Sample vendor invoice - EdgeFast.pdf.

## 0.5.1 — 2026-12-13
- Insights re-checks open knowledge gaps against the current documents. Gaps the documents now
  cover show "Your documents now answer this" with a one-click "Close tickets" button, and no
  longer count as questions to answer. API: `POST /api/tickets/close-question`.

## 0.5.0 — 2026-12-13 — Insights
- New Insights screen: conversations per day (AI vs team), channels, estimated cost saved.
- Knowledge gaps: unanswered questions grouped and ranked; "Answer this" saves the answer to the
  knowledge base, closes the matching open tickets, and the AI uses it immediately.
- Most-used answers: which document sections answer the most questions.
- API: `GET /api/analytics`, `POST /api/documents/quick-answer`.

## 0.4.1 — 2026-12-13 — Better answers from real documents
- PDFs: section titles are detected from font size/bold, so each section is searched separately
  (a 2-page FAQ went from 4 mixed blocks to 15 clean sections).
- Offline answers pick the most relevant sentences of long sections.
- Smarter word matching (approval/approved, wedding/weddings) and filler question words ignored.
- Sample business PDF + 15 test questions in docs/samples (14/15 offline; the miss safely hands off).

## 0.4.0 — 2026-12-13 — Production on a VPS
- `docker-compose.prod.yml`: AskOwl + PostgreSQL + Caddy (automatic HTTPS), auto-restart.
- `scripts/server-setup.sh`: one-command VPS setup (Docker, firewall, random secrets, DNS + port checks, daily backups).
- `scripts/update.sh` (deploy latest code) and `scripts/backup.sh` (14-day Postgres backups).
- Fix: several server processes starting on an empty Postgres could crash creating tables (advisory lock).
- Test suite can run against Postgres (`TEST_DATABASE_URL`); verified 14/14 on PostgreSQL 16.
- Guide: docs/DEPLOY_HOSTINGER_VPS.md.

## 0.3.0 — 2026-12-13 — Real multi-business platform
- Business accounts: sign up, log in (hashed passwords, JWT sessions).
- Database (SQLAlchemy): SQLite locally, Postgres in production. New file `backend/data/askowl.sqlite3`.
- Upload your own documents: PDF, Word, Markdown, text, HTML, CSV.
- Per-business AI search and answers; optional semantic search (OpenAI embeddings).
- Embeddable website chat widget (`frontend/widget/widget.js`) with test page.
- Per-business phone line: `/voice/<slug>/incoming`.
- Tickets staff can close/reopen with notes; open-handoff badge.
- Per-business accuracy tests (add/remove questions, run, history).
- Settings: business name, greeting, transfer number, widget color.
- `render.yaml` one-click deploy; docker-compose with Postgres; deployment guide.
- 13 end-to-end tests, including data isolation between businesses.

## 0.2.0 — 2026-12-13
- Restructured into `backend/` and `frontend/`; Makefile, Docker, CI, docs.

## 0.1.0 — 2026-12-13
- First demo: RAG assistant, Twilio voice, tickets, evals, invoice auditor, dashboard.
