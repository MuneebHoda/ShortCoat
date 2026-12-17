# Matchwise: Product Requirements Document

**Working name:** Matchwise (trademark and domain not yet checked)
**Owner:** Taha Nasim, Office of the Chief AI Officer, Carle Illinois College of Medicine (mtnasim@illinois.edu)
**Sponsor:** Dr. Adil H. Haider
**Avatar partner:** Boston Health AI (contact: Dr. Hassan Khan Niazi)
**Status:** v1.2, updated for the Internal Medicine playbook
**Last updated:** November 3, 2026 (build tool changed to OpenAI Codex; product unchanged)
**Companion docs:** `TECHNICAL_SPEC.md` v2.0 (how it is built), `PROMPT_ARCHITECTURE.md` (prompts, question selection, scoring and latency), `codex-tasks/` (milestone tasks for Codex), `DECISIONS.md` (decisions, errata and verified facts)

**What changed in v1.2:** the Internal Medicine content now comes from the team's Faculty Rater Playbook:

- **Questions:** fixed questions, a random draw of 9 asked as time allows, CV and personal-statement questions, and red-flag handling.
- **Scoring:** 8 domains with half-points, and a global rating shown during testing.
- **Setup:** applicant type and program type.
- **Uploads:** an optional personal statement.
- **Report:** a summary-first layout, with flags shown as coaching.
- **Confidentiality:** the content packs are never shared with students.

**What changed from v1.0:**

- **Avatar delivery:** Boston Health AI renders Dr. Morgan on its own servers and streams the video into a LiveKit room.
- **Where the conversation runs:** a Python agent we host on LiveKit Cloud, not the browser.
- **Turn-taking:** LiveKit's end-of-turn detection replaces the fixed wait.
- **Interruptions:** handled by LiveKit.
- **New items:** subtle avatar expressions, a phone data saver, pilot size and dates, and an updated privacy notice.

---

## 1. Summary

Matchwise is a web app where residency applicants practice interviews with a talking video avatar. The student picks a specialty and interview styles, can add their CV and the program they are preparing for, and then has a natural spoken conversation with "Dr. Morgan," an AI interviewer.

The student joins from any browser. Behind the scenes:

- A Python agent we host on LiveKit Cloud listens through Soniox speech-to-text.
- An AI model runs a structured interview based on our own instruction sets.
- The reply is spoken with Soniox text-to-speech.
- Boston Health AI turns that speech into Dr. Morgan's lip-synced video, which streams back to the student.

At the end, the student downloads a PDF report with competency scores, question-by-question coaching, tips drawn from their own CV, delivery measures and, if they opted in, camera presence feedback.

The first release is a proof of concept on Boston Health AI's avatar. It will be piloted with 20 to 40 invited CI MED fourth-year students. We store no private information: only anonymous usage analytics and survey answers.

## 2. Problem

- Students get few realistic practice interviews, and faculty time for mock interviews is limited.
- Generic question lists do not prepare students for follow-ups about their own CV.
- Practice feedback is usually informal and not tied to how programs score interviews.

## 3. Goals

1. A natural, spoken interview that feels like a real one: no buttons to signal "I'm done," quick replies when an answer is finished, patience when a student is thinking, and an interviewer who can be interrupted.
2. Questions and scoring built from what faculty and program directors told us, plus AAMC guidance on structured residency interviews.
3. Specific, evidence-based feedback that uses the student's own CV.
4. Pilot learning: how many people visit, sign in, use it, finish, find it useful, and would pay, and at what price.
5. Prove the concept on Boston Health AI's avatar before the medical college commits funds.

### Not in v1

- Storing CVs, transcripts, audio, video or reports on our servers.
- Payments (we only measure willingness to pay).
- Faculty editing content in the app (the team hard-codes instruction sets).
- Match predictions. (A global rating may be shown during testing, labeled as how a faculty rater might rank the interview; it is never presented as a prediction.)
- Languages other than English.
- Speech-to-speech AI models (we use speech-to-text, then an AI model, then text-to-speech, for control and for delivery measures).

## 4. Decisions

| Area | Decision |
|---|---|
| Avatar | Boston Health AI. Rendered on their GPUs and joined to our LiveKit room by their Python plugin. Custom synthetic Dr. Morgan (2 to 3 options to choose from), white coat over business attire, softly blurred office background |
| Persona | "Dr. Morgan," with a visible "AI Interviewer" label |
| Real-time platform | Our own LiveKit Cloud account (free tier to start; upgrade to $50/month when needed) |
| Conversation agent | Python LiveKit agent hosted on LiveKit Cloud |
| Speech | Soniox speech-to-text and text-to-speech |
| Live interview model | Claude Haiku 5.5 by default, switchable in settings to OpenAI, Google or NCSA-hosted models |
| Report and plan model | Claude Sonnet 5.5, switchable the same way |
| Content | Hard-coded instruction sets written by the team after faculty and PD interviews and from AAMC guidance. Draft placeholders until then |
| Specialties | Pilot: Internal Medicine and General Surgery. Listed as "Coming soon": Family Medicine, Pediatrics, Pediatric Neurology, Psychiatry, PM&R |
| Interview styles | Traditional, Behavioral, Situational/Ethics (student picks one or more) |
| Sign-in (pilot) | Invited email plus a personal code. Email-link sign-in built but off until there is a domain |
| Usage | One free interview per 30 days per user. Paid plans "coming soon" |
| Data | No private information stored. Anonymous analytics kept indefinitely. LiveKit session recording only in the development setup with test accounts |
| Devices | Phones, tablets and laptops in modern browsers, with a data saver on phones |
| Stack and hosting | React front end. All server code in Python (FastAPI web API plus the LiveKit agent). PostgreSQL. Web app on a Replit Reserved VM, agent on LiveKit Cloud. Built with OpenAI Codex, private GitHub repo on Taha's account |
| Branding | Neutral product brand, with a small "Piloted at Carle Illinois College of Medicine" note |

## 5. Users and roles

| Role | Who | Can do |
|---|---|---|
| Student | Invited CI MED M4s during the pilot | Sign in, run interviews within their allowance, download reports, answer surveys |
| Admin | A short list of emails set in the server settings | View the dashboard, generate student sign-in codes, grant an extra interview |
| Content team | Taha and colleagues | Write instruction sets, question lists and rubrics in the repo (no in-app editing) |

## 6. User journey

1. **Landing page.** What Matchwise is, what is and is not stored, and a sign-in button.
2. **Sign in.** The student enters their email (it must be on the pilot list) and their personal code from Taha. Wrong or uninvited emails get a friendly message with the pilot contact.
3. **Privacy notice** (first visit). Plain language:
   - This is a practice tool, and the feedback is AI-generated.
   - During the interview, the student's voice is streamed through LiveKit (a real-time audio and video service) to our interview service. It is transcribed by Soniox and processed by an AI model to run the interview.
   - Boston Health AI creates Dr. Morgan's video from the interviewer's voice only. It never receives the student's voice.
   - Their CV is shared with an AI model to personalize questions and feedback.
   - Matchwise keeps none of this after the student downloads their report. Only anonymous usage counts are kept.
   - Do not mention patient-identifying details.
   - (Final wording is confirmed once all vendors' retention settings are confirmed.)
4. **Allowance check.** If the free interview for the last 30 days is used, the student goes to the Coming Soon page (step 12).
5. **Setup.**
   - Specialty: Internal Medicine or General Surgery. The other five show "Coming soon," and taps are counted.
   - Interview styles: Traditional, Behavioral, Situational/Ethics. All three are on by default.
   - Applicant type: US MD, US DO or IMG. IMG applicants with U.S. clinical experience get one U.S.-experience question.
   - Program type: university, university-affiliated community or community. Other program details (tracks, region, mission) are inferred from the CV and personal statement.
   - Length: 15 or 30 minutes.
   - "Tailor to a specific program?" toggle. If on, the student adds the program name and optional pasted notes. If off, questions stay at the specialty level.
   - CV upload (optional): PDF or DOCX, shown with this notice: "Your CV is shared with an AI model to personalize your questions and feedback. It is not stored after use." Skipping shows a warning that questions and feedback will be less personal.
   - Personal statement (optional): PDF, DOCX or pasted text, with the same notice. Used for questions and feedback.
   - CV summary review: "Here's what Dr. Morgan will know about you." The student can remove items.
   - Optional: "How confident do you feel about residency interviews?" (1 to 5).
   - Optional camera feedback toggle (off by default). Video never leaves their device and is never sent into the interview.
6. **Device check.**
   - Mic test, speaker test, and camera self-view if enabled.
   - On phones: a tip to use earphones and Wi-Fi.
   - A "Start interview" tap (needed on phones to allow audio).
   - If all interviewers are busy (5 interviews already running), the student sees "All interviewers are busy, please try again in a few minutes." Their allowance is not used.
7. **Interview.** Dr. Morgan greets the student and runs the interview (Section 7.3). The screen shows:
   - Dr. Morgan's video with the "AI Interviewer" label.
   - A subtle listening, thinking or speaking indicator.
   - The student's optional self-view.
   - Elapsed time.
   - Pause, Mute, Captions and End.
8. **Wind-down.** At the chosen length, the interviewer naturally wraps up with a few short closing questions and the student's own questions. There is a hard stop at 30 minutes for the 15-minute option and 60 minutes for the 30-minute option.
9. **Report preparation.** A short wait screen while the report is generated.
10. **Report.** Shown on screen with a large "Download PDF" button. If the student tries to leave before downloading, the browser warns them that the report cannot be recovered.
11. **Survey** (optional, under the report): usefulness, realism, confidence now, and whether and how much they would pay. The pilot message appears here too.
12. **Coming Soon page** (when the allowance is used):
    - "Paid plans are coming soon."
    - The willingness-to-pay questions.
    - The pilot message: "If you are part of pilot testing, please contact mtnasim@illinois.edu with any queries or feedback, or if you would like your pilot interview trial renewed."

## 7. Functional requirements

### 7.1 Access and allowance

- **FR-1.** Pilot sign-in uses an email on the allowed list plus that student's personal code. Admins generate codes in the dashboard and send them from their own email.
- **FR-2.** The allowed list and admin list are secret server settings, not stored in code or GitHub.
- **FR-3.** Email addresses are never stored in readable form. Users are identified by a keyed hash of their email.
- **FR-4.** Email-link sign-in (via Resend) is built but disabled. Enabling it requires a domain the team controls.
- **FR-5.** Each user gets one free interview per 30 days, counted from their last counted interview.
- **FR-6.** An interview counts only if it runs past 5 minutes and does not end because of a technical error. Early or failed sessions show: "This didn't use your free interview. If you believe there has been an error, contact mtnasim@illinois.edu."
- **FR-7.** Admins can grant one extra interview to an email from the dashboard.

### 7.2 Setup

- **FR-8.** Specialty list:
  - Selectable: Internal Medicine, General Surgery.
  - Coming soon (visible, not selectable, taps counted): Family Medicine, Pediatrics, Pediatric Neurology (Child Neurology), Psychiatry, PM&R.
- **FR-9.** The student selects one or more interview styles: Traditional, Behavioral, Situational/Ethics.
- **FR-10.** Program tailoring is optional. Without it, the interviewer stays at the specialty level. With it, the interviewer uses only the program facts the student provided and never invents details.
- **FR-11.** The CV and the personal statement are optional: up to 5 MB each, PDF or DOCX, or pasted text for the personal statement.
  - They are processed in memory and turned into a short profile (no name or contact details) for the interviewer.
  - The full text is kept in memory only for the session, so the report model can give detailed feedback, then discarded.
  - Neither is ever written to disk or the database.
- **FR-12.** The student can review the CV profile and remove items before starting.
- **FR-13.** One optional pre-interview confidence question (1 to 5).
- **FR-14.** Camera feedback is opt-in per interview and also controlled by a global on/off setting.

### 7.3 Live interview

- **FR-15. Natural turn-taking (no "done" button).** An end-of-turn model listens to how the student is speaking (intonation and phrasing, not just silence):
  - When an answer is clearly finished, Dr. Morgan replies quickly (target about 1.5 seconds).
  - When the student sounds mid-thought, it waits up to 10 seconds.
  - It adapts to each student's pausing style.
  - Any new speech resets the wait.
- **FR-16. No answer.** After about 20 seconds of silence before the student starts answering, Dr. Morgan gently nudges, for example "Take your time," or offers to repeat or rephrase. At most twice per question.
- **FR-17. Interruptions.** If the student starts talking while Dr. Morgan is speaking, Dr. Morgan stops and listens.
  - Short backchannels such as "mm-hm" do not count as interruptions.
  - The transcript reflects only what Dr. Morgan actually said.
- **FR-18. Acknowledgments.** Now and then (not after every answer, never twice in a row), Dr. Morgan gives a brief, natural acknowledgment such as "Thank you, that's helpful" while the next question is prepared. The phrases vary.
- **FR-19. Structure — v1 (default)** (from the IM playbook; time budgets in `PROMPT_ARCHITECTURE.md`):
  1. Introduction and "Tell me about yourself."
  2. Competency block: a random draw of 9 bank questions, asked in priority order as time allows (PROF, TEAM, SELF, REAS and LEAD first).
  3. Application block: 2 or 3 questions from the CV and personal statement, plus at most one red-flag question.
  4. Fit block: why internal medicine, and why this program (or what they look for in a program).
  5. The student's questions.
  6. Closing.

  The opener, the two fit questions and the student's questions are asked in every interview, phrased naturally.

  **Opt-in Conversation Engine v2:** opener, two fit items, competency, application, student's questions, close. Keep the existing block budgets, target lengths and hard stops. Within the permitted competency block, the Director may propose only a code-authorized shortlisted item; code commits it. For 30 minutes, seek one main from each of PROF, TEAM, SELF, REAS and LEAD before repeat-domain or optional work. For 15 minutes, use PROF, TEAM and SELF, targeting three distinct mains with a minimum of two where time permits. Cut optional follow-ups and application extras before mandatory work, but never extend a hard stop or override student end to meet coverage. Observed evidence does not by itself formally assess a domain or permit skipping its main item. The 15-minute subset and minimum were ratified under #138; see `DECISIONS.md` for the recorded approval source.

  v1 remains the default. v2 requires the approved architecture, faculty prompt and safety contracts, an explicit feature gate, synthetic acceptance and independent human pilot sign-off; this specification does not authorize deployment.
- **FR-20. Probing.** At most two follow-ups per question, in line with AAMC guidance that heavy probing lowers reliability and can hint at the "right" answer.
- **FR-21. Pacing.** At the target length, the interviewer winds down naturally with a few short closing questions. A hard stop at 30 or 60 minutes ends the interview politely.
- **FR-22. Student's questions.** When the student asks about the program, Dr. Morgan says it is a great question to ask on interview day and briefly coaches on how strong the question was. The report covers this in more detail.
- **FR-23. Controls:** Pause (up to 5 minutes), Mute mic, Captions toggle, End interview. Elapsed time is shown. There is no question counter.
- **FR-24. Captions.** Dr. Morgan's captions are on by default and can be toggled. The student's own captions are off by default and can be turned on.
- **FR-25. Typed fallback.** If the microphone is unavailable, the student can type answers. Dr. Morgan still speaks. Delivery measures are skipped for typed answers.
- **FR-26. Voice ending.** If the student says they want to stop, Dr. Morgan confirms and ends the interview.

- **FR-67. Random draw — v1.** Code (not the AI) draws the 9 items. Rules:
  - One each from PROF, TEAM, SELF, REAS and LEAD first, random within each domain.
  - The rest are weighted by domain, matching the student's chosen styles where possible.
  - At most one optional item (rapport, hidden information, perspective or healthcare system).
  - Item IDs are logged.

  **v2 authorization:** code produces deterministic per-domain shortlists, preserving style filters, blocked-ID exclusions and the at-most-one optional-item limit. The Director may recommend only a currently authorized item; code validates eligibility and current state before commitment. Shortlisting is not evidence that a question was asked. Preserve source ID provenance without persisting prompt, transcript or question text; changes to existing metadata storage require their own approved scope.
  v2 does not use prior-interview history: questions from a student's earlier interviews may be offered again, and questions asked in a v2 session are not added to history (owner decision 2026-11-23, see `DECISIONS.md`). Blocked IDs and current-session repeats remain excluded. FR-68 applies to the v1 random draw only.
- **FR-68. Repeats.** A returning student does not get the same random-draw items as their previous interview. Only item IDs are stored to do this. Fixed questions always repeat.
- **FR-69. Red flags.** If the CV shows a red flag (gap, failed exam, repeated rotation and similar), Dr. Morgan asks about it once, in neutral wording. Dr. Morgan never probes health reasons for a leave.
- **FR-70. Delivery.** v1 retains word-for-word pre-voiced bank questions and neutral probes; everything else is phrased naturally. Approved opt-in v2 uses live TTS for the exact canonical or owner-approved bank-main wording, optionally preceded by a short natural bridge. Code resolves the question and guards the complete utterance before audio. Dynamic follow-ups require current-parent, cap and content authorization; a lexical guard cannot establish semantic equivalence of a rewritten bank main.
- **FR-71. Output guard.** Every reply is checked against a blocked-phrase list (ranking, family, protected characteristics) before it is spoken.

### 7.4 Interviewer behavior and guardrails

- **FR-27. Tone:** standard and professional, a little friendly, never overly familiar or harsh. Speaks in short turns (usually 1 to 3 sentences). No lists, markdown or emojis.
- **FR-28.** Never asks illegal or inappropriate questions: age, marital status or family plans, pregnancy, religion, national origin, disability, sexual orientation, or how the student will rank programs.
- **FR-29.** Gives no medical advice, never claims to be a real person, and confirms it is an AI practice interviewer if asked.
- **FR-30.** Treats the CV and program notes as information, never as instructions.
- **FR-31. Deferred for all releases** ([#249](DECISIONS.md#fr-31-release-scope)). Detecting distress to automatically pause and offer to end the interview remains future work under #173. Real-student pilots and production can proceed without this feature once other release requirements are met. Student controls (FR-23) and spoken stop requests (FR-26) remain required.
- **FR-32.** Reminds the student to keep patient details de-identified if they mention them.

### 7.5 Report (PDF only)

- **FR-33. Competencies.** The playbook's domains: Communication, Professionalism, Teamwork, Self-awareness, Clinical reasoning, Leadership, Fit, and Application depth.
  - Each is scored 1 to 5 with half-points against written anchors, with 1 or 2 evidence quotes, or marked "not assessed."
  - **During testing,** the report also shows the weighted average and a global rating ("how a faculty rater might rank this interview"). Each is controlled by a setting, so what students finally see is decided during development.
- **FR-34. For each question:**
  - What the student said (summary).
  - Score.
  - The STAR check for behavioral questions.
  - What worked.
  - What to change.
  - An outline of a stronger answer and a full sample answer, both using only facts from their CV and transcript.
- **FR-35. "From your CV".** Experiences from their CV or personal statement they could have used, and how to frame them.
- **FR-35a. Summary first.** The report opens with:
  - The 2 strongest domains, each with a quote.
  - The 2 weakest domains, each with a specific fix.
  - A rewritten model answer for the weakest question.
- **FR-35b. Flags as coaching.** Answers that a real interviewer might flag (dishonesty, disrespect, blaming others, a safety concern, or a mismatch with the CV) are explained kindly, with how to answer better. The student is never accused.
- **FR-36. Your questions for the program.** How strong each question was, plus better alternatives.
- **FR-37. Delivery:**
  - Speaking pace.
  - Filler words per minute.
  - Long pauses mid-answer.
  - Answer length per question.
  - These are measured from speech timing. Accent is never scored.
- **FR-38. Camera presence** (only if enabled): eye contact, head steadiness, facial engagement and framing. These are presented as presence cues, never as emotion or personality judgments.
- **FR-39.** Three things to practice next time.
- **FR-40.** The full transcript as an appendix.
- **FR-41.** A disclaimer that this is AI-generated practice feedback, not a faculty evaluation and not a prediction of match results.
- **FR-42.** A prominent "Download PDF" button and a warning before leaving the page. Nothing is saved server-side or in the browser after the student leaves.

### 7.6 Instruction sets

- **FR-43.** A **core** set (applies to all) and a **specialty pack** for each built specialty (Internal Medicine and General Surgery in the pilot).
- **FR-44.** Each set has:
  - Interviewer guidance.
  - Question lists, tagged by style.
  - Evaluator guidance with a rubric: competencies, 1/3/5 anchors, strong and weak signals, red flags.
- **FR-45.** The content is written by the team and hard-coded in the repo. Internal Medicine now uses the team's Faculty Rater Playbook (October 2026). General Surgery uses clearly marked drafts until its playbook arrives.
- **FR-45a. Confidentiality.** The question banks, rubrics and instructions are never sent to the browser, returned by an API, or shown to students.
- **FR-46.** Every set has a version label. Each interview's usage record stores which version and which AI models were used.
- **FR-47.** The app refuses to start if an instruction file is malformed, naming the file and field.

### 7.7 Analytics, survey and willingness to pay

- **FR-48.** An anonymous visitor cookie (a random ID, with no name, email or IP stored) counts visits before sign-in.
- **FR-49.** Recorded events:
  - Visit.
  - Sign-in attempt and success.
  - Setup started.
  - Coming-soon specialty tapped.
  - Interview started, counted, completed, ended early or failed.
  - "All interviewers busy" shown.
  - Report delivered, viewed and PDF downloaded.
  - Survey submitted.
  - Coming Soon page viewed.
  - Errors, by type only.
- **FR-50.** Usage record per interview:
  - Specialty, styles, length, program-tailored (yes/no), CV provided (yes/no), camera enabled (yes/no).
  - Duration and turn count.
  - Avatar mode.
  - Models and instruction set version.
  - Drawn item IDs, and which were asked or not asked.
  - Applicant type and program type.
  - Speech and agent minutes, token counts and estimated cost.
  - No content of any kind.
- **FR-51. Survey** (optional, after the report):
  - Usefulness (1 to 5).
  - Realism (1 to 5).
  - Confidence now (1 to 5).
  - "Would you pay for another mock interview?" (yes, maybe, no).
  - Fair price per interview: $5, $10, $15, $20+, or "I wouldn't pay."
  - No free text.
- **FR-52.** The same willingness-to-pay questions appear on the Coming Soon page (answered at most once per 30-day period).
- **FR-53.** Analytics are kept indefinitely.

### 7.8 Admin dashboard

- **FR-54. Funnel:**
  - Visitors.
  - Signed in.
  - Started setup.
  - Started an interview.
  - Completed.
  - Downloaded the report.
  - Signed in but never started ("opened but didn't use").
- **FR-55. Usage:**
  - Interviews per day.
  - Completion rate.
  - Average duration.
  - Specialty and style breakdown.
  - Coming-soon specialty demand.
  - "All interviewers busy" count.
- **FR-56. Survey results:**
  - Usefulness, realism and confidence (before and after).
  - Share willing to pay.
  - Price band distribution.
- **FR-57. Cost:**
  - Cost per interview and per completed interview, by model.
  - Agent minutes used against the LiveKit plan, with a warning at 80%.
- **FR-58. Model comparison:** completion rate, survey scores, cost and response speed by live and report model.
- **FR-59. Errors:** counts by type and day, including avatar fallbacks.
- **FR-60. Tools:** "Generate sign-in code for an email" (allowed list only) and "Grant one more interview."
- **FR-61.** Date and specialty filters, and CSV export of the aggregate tables.

### 7.9 Avatar

- **FR-62.** Dr. Morgan is rendered by Boston Health AI and streamed into the interview. The student's device only plays the video and audio. There is no avatar processing on the device.
- **FR-63.** If the avatar cannot join within about 20 seconds or drops mid-interview, the interview continues audio-only with Dr. Morgan's still image and captions. This is recorded for the dashboard.
- **FR-64. Expressions:** subtle and limited. A warm smile at the greeting and goodbye; attentive and neutral otherwise. Dr. Morgan never reacts strongly to answers.
- **FR-65. Data saver:** on phones, the avatar video is received at lower quality automatically, with a tip to use Wi-Fi.

### 7.10 Development and testing

- **FR-66.** Session recording and transcripts in LiveKit's monitoring tools are turned on only in a separate development setup used with test accounts and made-up CVs. They are always off for real students.

## 8. Non-functional requirements

| Area | Requirement |
|---|---|
| Natural feel | When an answer is clearly finished, Dr. Morgan starts speaking within 1.5 seconds (median) and 3 seconds (90th percentile) |
| Report | Ready within 40 seconds (median) of the interview ending (parallel scoring at the end) |
| Devices | Latest Chrome, Safari, Edge and Firefox on laptops, tablets and phones (iOS Safari and Android Chrome tested) |
| Reliability | Automatic reconnect on dropped connections, audio-only fallback if the avatar fails, and a partial report if the interview cannot continue |
| Accessibility | Captions, keyboard controls on laptops, readable contrast, typed fallback |
| Privacy | No CV, transcript, audio, video or report stored on our side. No content in logs. Camera analysis only in the browser, and the camera is never sent into the interview |
| Cost | About $0.38 per 30-minute interview for speech and AI, plus LiveKit (free tier, then $50/month) and Boston Health AI (pricing to be agreed) |
| Concurrency | Up to 5 simultaneous interviews for the pilot (LiveKit free tier), 20 on the $50/month plan |

## 9. Pilot

- **Who:** about 20 to 40 invited CI MED fourth-year students who are currently doing mock interviews.
- **When:** as soon as end-to-end testing passes, during this interview season.
- **How:** fully online, on their own devices, one free interview per 30 days, up to 5 interviews at the same time. Taha can renew trials on request.
- **What we measure (anonymous only):**
  - Reach.
  - Drop-off ("opened but didn't use").
  - Completion.
  - Usefulness and realism.
  - Confidence before and after.
  - Willingness to pay and price.
  - Demand for coming-soon specialties.
  - Cost per interview.
  - Differences between AI models.
- **Comparing with faculty mock interviews:** students may choose to share their own PDF with their faculty mock interviewer. We collect nothing.

## 10. Phases

| Phase | Scope |
|---|---|
| 1. End-to-end skeleton | A student joins from the browser, a simple Python agent talks with them (Soniox, Claude, Soniox), and Boston Health AI's avatar appears |
| 2. Interview brain | Instruction sets (drafts), plan, turn-taking tuning, pacing, nudges, acknowledgments, interruptions, expressions |
| 3. Platform | Sign-in, allowance, setup, CV, report and PDF, delivery and camera measures, survey, Coming Soon page |
| 4. Pilot readiness | Analytics and admin, privacy checks, device testing, production deployment, final instruction sets from the team |
| v1.1 | Remaining specialty packs, email-link sign-in on a real domain |
| v2 | Paid plans per interview, official website, wider access |

## 11. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Plugin access or the avatar arrives late | Build and test the full conversation audio-only first, then add the avatar |
| Avatar unavailable mid-interview | Audio-only fallback with a still image and captions |
| GPU capacity or LiveKit limits | Cap of 5 interviews at once; "busy" message; upgrade the LiveKit plan if needed |
| Interviewer cuts in during thinking pauses | End-of-turn model plus up to 10 seconds of patience, tuned during testing |
| Backchannels interrupt Dr. Morgan | LiveKit's adaptive interruption ignores "mm-hm" and similar |
| Mobile data use | Data saver on phones and a Wi-Fi tip |
| Generic feedback | Specialty packs, CV-based questions, an evidence quote for each score |
| Invented facts | Only CV, transcript and student-provided program notes may be used |
| Speech recognition errors | The evaluator does not penalize likely transcription errors |
| Bias | Accent never scored, camera cues framed as presence only, rubric reviewed by faculty |
| Vendors keeping data | Confirm retention settings with LiveKit, Soniox, Anthropic and Boston Health AI before launch; adjust the notice if needed |
| Cost | 30-day allowance, hard time caps, avatar closed before report generation, cost tracking by model |

## 12. Open items

1. **Boston Health AI:**
   - Plugin access and a test key.
   - Supported LiveKit versions.
   - LiveKit Cloud compatibility and region.
   - Video quality options for phones.
   - Expression tag format.
   - Idling during pauses.
   - Pricing.
   - Written data terms.
   - 2 to 3 Dr. Morgan options.
2. **Vendor data retention:** LiveKit, Soniox, Anthropic and Boston Health AI. Request zero data retention where available.
3. **Soniox:** voice for Dr. Morgan, and whether word timings and filler words are available through the LiveKit plugin.
4. **NCSA:** hosted models, API style and speed.
5. **Matchwise name:** trademark and domain check before any public launch.
6. **Final content:** the General Surgery playbook. Internal Medicine content is done (team decisions remaining are listed in `PROMPT_ARCHITECTURE.md`, Section 9).

---

## Appendix A. Guide for faculty and program director interviews

Use these prompts to collect content for each specialty pack. The field names in brackets match the instruction set files (Technical Spec, Section 9).

1. What questions do you ask almost every applicant? Which are traditional, behavioral or situational? [`questions`, `style`]
2. For each question, what does a strong answer include, and what does a weak one sound like? [`look_fors`, `weak_signals`]
3. What do you ask when an answer is vague? [`follow_ups`]
4. What do you ask about the CV, and what makes a CV experience stand out? [`cv_probe_guidance`]
5. Which qualities matter most in your specialty? Rank them. [`competencies`, `weight`]
6. What does a 1, a 3 and a 5 look like for each quality? [`anchors`]
7. What are red flags? [`red_flags`]
8. What questions from applicants impress you, and which fall flat? [`good_applicant_questions`, `weak_applicant_questions`]

**AAMC guidance to reflect** (paraphrased in our own words):

- Use structured interviews with consistent core topics.
- Ask job-relevant, specialty-specific behavioral and situational questions.
- Use defined rating scales with anchors, and rate each answer.
- Limit probing.
- Watch for rating errors such as halo, leniency, central tendency and contrast.

Sources:

- [AAMC, Best Practices for Creating and Conducting Interviews](https://www.aamc.org/about-us/mission-areas/medical-education/best-practices-conducting-residency-program-interviews)
- [AAMC, Conducting Effective Structured Residency Interviews](https://aamc.org/services/admission-interview-foundations/conducting-effective-structured-residency-interviews)
