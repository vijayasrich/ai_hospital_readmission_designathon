# Brag plan: AI Hospital Readmission Risk & Care Coordination Assistant

## Rubric

1. **What is it?** A single-hospital assistant that scores 30-day readmission risk before discharge, explains the drivers, and turns an approved plan into follow-up work.
2. **Who is it for?** Clinicians, care coordinators, care team specialists, and a hospital administrator at City General Hospital.
3. **What must a judge understand?** The score is decision support. High and Medium plans wait for a clinician. The worklist, tracker, discharge summary, and intake are one shared plan.
4. **Strongest claim that the project actually makes?** High tier (top 20% of held-out scores) is readmitted at 16.5%, about 1.8× the 9% average, and holds 37% of all 30-day readmissions. Test AUC 0.644 versus a logistic baseline of 0.638.
5. **Tagline already in the project?** Score the risk. Explain why. Coordinate the care.
6. **UI that must appear?** The five dashboard cards, needs-attention labels, a patient profile’s four sections, and the sign-in path.
7. **Tone?** Polished. This is a designathon submission for judges, not a joke.
8. **Duration?** 317 seconds. The user asked for about 5 minutes or more so every main function can be read.
9. **Audio?** Bundled brag track looped under the film. No voiceover. The user asked for an explanation, and the on-screen copy is that explanation.

## Angle

A ward briefing. Each scene is one function a judge would click, in the order a clinician actually uses the app. Numbers stay the held-out results. Live patient counts are not invented.

## Hook

The tagline, full screen, before the product name.

## Outro

Decision support only. A clinician approves the plan. Then the start command and the repository.

## Storyboard

| Start | Duration | Scene | What is on screen |
|---|---|---|---|
| 0.00 | 17.02 | Hook | Tagline. Beat-locked handoff at 17.02s. |
| 17.02 | 18 | Title | Token Titans and the application name. |
| 35.02 | 20 | The job | Score, explain, recommend, then a clinician approves. |
| 55.02 | 22 | The proof | AUC, lift, and the 37% capture, labelled as the held-out test. |
| 77.02 | 24 | Four roles | What each role can and cannot do. |
| 101.02 | 24 | Dashboard | The five clickable cards, including that a tier opens only that tier. |
| 125.02 | 24 | Attention | Needs attention, busiest departments, follow-up by category. |
| 149.02 | 22 | Profile | All patients / Edit / Delete, and the four sections. |
| 171.02 | 20 | Worklist | 75% risk + 25% discharge urgency. |
| 191.02 | 22 | Review | Approve plan, override, mandatory note, Low reminders. |
| 213.02 | 22 | Tracker | Task board, three missed contacts, 30-day monitoring. |
| 235.02 | 22 | Discharge | English plus Hindi, Tamil, Telugu. Queued, not sent. |
| 257.02 | 20 | Intake | Blank form, exact age, exclusive diagnoses, friendly CSV. |
| 277.02 | 20 | Security | Hash, lockout, idle timeout, audit, separate user database. |
| 297.02 | 20 | Close | Start command, localhost, GitHub, demo accounts, the approval line. |

Total: 317.02 seconds.

## Music cue guidance

Track: Happy Beats / Business Moves Vol. 1 by Sascha Ende (ende.app, CC BY 4.0), looped to 317s because the source is 2:44.

One beat lock: the title scene starts at the strong cue **17.02s**. Later scenes hold long enough to read, so they are not snapped to the 120 BPM grid. A new line every half-second would outrun the copy.

## Audio-reactive

Not used. A five-minute reading film should not pulse. Extraction is skipped on purpose, not because the helper failed.
