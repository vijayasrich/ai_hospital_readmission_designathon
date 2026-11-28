# Hyperframes Composition Brief: Readmission assistant

## Objective

A polished, landscape judge briefing for the AI Hospital Readmission Risk & Care Coordination Assistant. Built with the /brag workflow from https://github.com/latent-spaces/brag. Duration is explicit: 317 seconds, because the team asked for about 5 minutes covering every main function.

## Output

- Composition directory: `brag-output/composition/`
- Rendered video: `brag-output/brag.mp4`
- Format: landscape 1920×1080
- Duration: 317.02 seconds

## Source Material

- Project root: the designathon folder
- Primary files: `README.md`, `app/views/dashboard.py`, `app/views/patient.py`, `app/streamlit_app.py`, `readmit/auth.py`, `readmit/pipeline.py`, `artifacts/metrics.json`
- Product name: AI Hospital Readmission Risk & Care Coordination Assistant
- Tagline: Score the risk. Explain why. Coordinate the care.
- UI to recreate: the five dashboard cards and the needs-attention labels, in the app’s green and white
- Copy that must appear verbatim:
  - Decision support only. A clinician approves the plan.
  - Patients · view profiles
  - High-risk patients · by department
  - Priority is 75% relative risk and 25% discharge urgency

## Creative Direction

- Tone preset: polished
- Direction: a calm ward briefing a judge can follow without the app open
- Hook: the tagline, alone
- Outro: the approval line, the start command, the repository
- Avoid generic SaaS language and invented patient counts

## Visual Identity

- Background dark: #0F3D36
- Background light: #F4FBF8
- Ink: #101828
- Accent: #1F9A72
- Display and body: Segoe UI, Calibri, sans-serif
- Card top borders match the app: green, red, orange, green, teal

## Storyboard

Use `brag-output/brag-plan.md`.

## Audio

- Role: warm bed under a long read
- Music: `assets/music/bed.mp3`, looped from the bundled Vol. 1 track, fade in 1.2s, fade out over the last 6s
- Volume about 0.28 so it never fights the type
- One beat lock at 17.02s for the title
- No voiceover
- No audio-reactive motion: the film is held copy, and pulsing would hurt reading
- SFX omitted for the same reason. A click every scene for five minutes would be noise.
- Credit in share copy: Music: Sascha Ende, ende.app (CC BY 4.0)

## Hyperframes Instructions

Single composition in `index.html`. Class `clip` on every visual scene. Register `window.__timelines["main"]` as one paused GSAP timeline. Seek-safe opacity fades only. Run `npm run check` before render.
