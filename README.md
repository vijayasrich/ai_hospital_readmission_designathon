# AI Hospital Readmission Risk & Care Coordination Assistant

A single-hospital app that scores each patient’s chance of coming back within 30 days, explains why, and helps the care team act before discharge.

It is a decision-support demo for City General Hospital. A clinician still approves every high-risk and medium-risk plan. Nothing is sent to a real phone, and the score is not a diagnosis.

## Start the app

You need Python 3.11 or newer, and PowerShell. From this folder:

```powershell
.\run_demo.ps1
```

The first start trains the model and loads the demo patients. That takes about a minute. Later starts are quick. Open [http://localhost:8501](http://localhost:8501).

Other commands:

```powershell
.\run_demo.ps1 -Test      # run the automated tests
.\run_demo.ps1 -Reseed    # rebuild the demo patients around today’s date (accounts are kept)
```

The source files `diabetic_data.csv` and `IDS_mapping.csv` must stay in this folder. The app creates `artifacts/` (the model and the two databases) on first run.

## Sign in

The sign-in page is the only page you see until you log in. Demo accounts are also listed on that page under **Demo accounts**.

| Role | Username | Password |
|---|---|---|
| Clinician | `dr.nair` | `Clinician@123` |
| Care Coordinator | `coord.ravi` | `Coord@1234` |
| Care Team Specialist (pharmacist) | `pharm.imran` | `Pharm@1234` |
| Hospital Administrator | `admin` | `Admin@1234` |

After you sign in, your initial sits in a green circle at the top right. Sign out is the button beside it. The session ends after 30 minutes of inactivity.

**New user?** is on the left of the login button. A new account stays pending until the administrator approves it in **User Management**. Registration asks for the staff access code `CGH-STAFF-2026`. Specialty and mobile number start empty. Hospital administrators cannot self-register.

**Forgot password?** is on the right of the login button. Enter the username, staff ID, and the email used at registration, then choose a new password (at least 8 characters, with a letter and a digit).

To hide the demo passwords on the sign-in page, set `SHOW_DEMO_CREDENTIALS = False` in `readmit/config.py`. To change the access code, set the environment variable `READMIT_ACCESS_CODE`.

## What you can do

The left menu changes with your role. Patient Profile, the risk-cohort list, and Add Patient Data open from the screens below. They are not separate menu items.

### Dashboard

Three tabs: **Overview**, **Readmission trends by department**, and **Bed-capacity impact**.

On Overview, the five large cards are clickable (except for the administrator, who sees totals only):

- **Patients** opens the patient list.
- **High**, **Medium**, and **Low** each open that tier only, grouped by department. There is no switch to the other tiers on that page.
- **Follow-up completion rate** opens the tracker.

Under those cards:

- **Needs attention today** shows who is waiting for discharge, who still needs a clinician, overdue tasks, and escalations. The numbers are black on matching green cards.
- **Busiest departments** shows the eight busiest departments, the patient count, and the average risk. The department name is bold.
- **Follow-up tasks by category** shows each task type, how many tasks, and how many are completed, open, or overdue. The category name is bold.

### Patient list and profile

From the patient list you can add, edit, or delete a patient (clinician and care coordinator). Open one patient and the buttons are **All patients**, **Edit**, and **Delete**.

The profile shows the patient’s exact age, department, and attending doctor. Sections:

- **Risk details** — score, tier, and the main reasons.
- **Clinical summary** — the clinical facts used for the score.
- **Follow-up tasks** — the plan for this patient. A row in the tracker opens this section.
- **Communication** — discharge wording and reminders for this patient.

There is no separate care-plan history page.

### Prioritized Worklist

Patients are ordered so the people who need attention first are at the top. Priority is 75% risk and 25% how soon they leave. Click a row to open that patient’s profile. The risk column shows a percentage.

### Clinician Review

Only the clinician sees this page. High-risk and medium-risk plans wait here. Pick a patient from the table to open the profile with **Approve plan** and **Override risk flag**. A note is required when the plan or the tier changes. Low-risk reminders do not wait for this step. Approved items become follow-up tasks.

### Follow-up Tracker

**Task board** lists each task with who owns it, the due date, status, and contact attempts. Three failed contacts mark the task for escalation. Click a row to open that patient’s follow-up tasks.

**30-day patient monitoring** tracks the month after discharge and records the outcome.

### Patient Discharge Summary

English discharge instructions, with Hindi, Tamil, or Telugu beside them when the patient’s language is set. A clinician approves the text before it is treated as ready. Reminders (day-1 medication, day-3 check-in, appointment) can be queued. Queuing only writes a log. No SMS or WhatsApp message is sent.

### Add Patient Data

Open this from **Add patient** on the patient list (clinician or care coordinator).

- Nothing is pre-selected.
- Name is required. Age is the exact age.
- Diagnosis choices are one-at-a-time. Medication change is Yes or No.
- The doctor list follows the department you pick.
- After a successful save, the form clears.
- **Upload CSV** accepts the friendly sample file (download it on that page). Rows are checked before anyone is scored.

### User Management

The administrator approves or rejects new staff, enables or disables accounts, and can issue a temporary password. The **Audit trail** tab records sign-in, sign-out, approvals, and patient changes. The administrator does not open individual patient records.

## Who sees what

| Role | What they do | Menu |
|---|---|---|
| Clinician | Approves plans and discharge text, edits patients, updates tasks | Dashboard, Worklist, Clinician Review, Follow-up Tracker, Patient Discharge Summary |
| Care Coordinator | Works the list, tracks follow-ups, adds patients. Cannot approve a plan | Dashboard, Worklist, Follow-up Tracker, Patient Discharge Summary |
| Care Team Specialist | Completes tasks for their specialty (pharmacist, educator, social worker, case manager, transitional-care nurse) | Dashboard, Worklist, Follow-up Tracker |
| Hospital Administrator | Sees hospital totals, manages users, reads the audit trail | Dashboard, User Management |

Five wrong passwords lock an account for 5 minutes. Passwords are stored as salted hashes in `artifacts/users.db`, separate from the patient database, so resetting demo patients does not delete accounts.

## A short walkthrough

1. Sign in as `dr.nair`. On the dashboard, read **Needs attention today**, then open **High-risk patients**.
2. Open **Prioritized Worklist** and click the first patient. Read the drivers and the suggested tasks.
3. Open **Clinician Review**, select that patient, adjust the plan if you want, add a note, and approve it.
4. Open **Follow-up Tracker**. The approved items are now tasks. Open one to update it.
5. Open **Patient Discharge Summary**, review the instructions, and approve them.
6. Sign out. Sign in as `coord.ravi` and confirm Clinician Review is gone. Add a patient from the patient list.
7. Sign in as `admin`. Approve a test registration if you created one, and open the audit trail. Use **Demo tools** in the sidebar if you want a fresh cohort. That takes about 30 seconds and keeps user accounts.

## How the score is produced

The model is LightGBM, trained on the public UCI Diabetes 130-US Hospitals dataset. Each patient is used once (their first stay). People discharged to hospice, or who died in hospital, are left out. The question the model answers is: was this patient readmitted in under 30 days?

On the held-out test set (10,499 patients, no shared patients with training):

| | |
|---|---|
| LightGBM AUC / PR-AUC | 0.644 / 0.166 (about 9% of patients were readmitted) |
| Logistic regression, for comparison | AUC 0.638 |
| High tier (top 20% of scores) | 16.5% readmitted, and this group contains 37% of all readmissions |
| Medium tier (next 30%) | 9.3% readmitted |
| Low tier (the rest) | 5.8% readmitted |

An AUC near 0.65 is typical for this public dataset. Use the score to decide who to call first, not to decide treatment.

Tiers are cut on the validation scores: High is the top 20%, Medium the next 30%, Low the rest. Each patient’s reasons come from TreeSHAP. The demo cohort shows exact ages under 75. The model itself still uses the original 10-year age band.

## What is real and what is filled in for the demo

- **Real (public, de-identified):** diagnoses, length of stay, prior visits, medications, and whether the patient was readmitted within 30 days.
- **Filled in so the demo can run:** names, phone numbers, language, attending doctor, and calendar discharge dates. The source file has no dates, so trends use simulated dates. The intervention list in `data/intervention_catalog.csv` and the bed-day and cost figures are illustrative.
- **Missing clinical fields** are filled with rules learned on the training split only (`readmit/impute.py`). Department and payer are the fields most often missing. Race is never guessed. A filled value is marked on the patient profile.
- **Gender and race** can be shown. They are not used to pick interventions.
- **Languages** are built from fixed phrases, not free text, so every sentence can be checked. Hindi, Tamil, and Telugu should be reviewed by a medical translator before any real use.
- **Not for clinical use** until a hospital validates and recalibrates the model on its own data.

## Folder guide

```
diabetic_data.csv, IDS_mapping.csv   source data
data/intervention_catalog.csv        suggested actions and illustrative effect sizes
readmit/                             model, scoring, explanations, database, login
app/streamlit_app.py                 starts the app and builds the menu
app/views/                           one file per screen
artifacts/                           trained model, patient database, user database
tests/                               automated checks
run_demo.ps1                         start, test, or reseed
```

The administrator can also rebuild the demo patients from **Demo tools** in the sidebar.
