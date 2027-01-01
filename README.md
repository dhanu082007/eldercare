# ElderCare – Smart Elderly Assistance System

A Flask + SQLite web application starter with family and patient views, medicine/meal schedules, one-tap confirmations, weekly adherence API, disease-based general food education, doctor/caretaker contacts and appointments.

## Requirements
- Python 3.10+
- VS Code (recommended)

## Run on Windows PowerShell
```powershell
cd path\to\eldercare_smart_system
py -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```
If PowerShell blocks activation, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in that terminal, then activate again.

Open http://127.0.0.1:5000

## First use
1. Create a family account.
2. Add a patient profile and select health conditions.
3. Add medicines with the prescribed dose, time and food relation.
4. Adjust meal times and add doctor appointments.
5. Open the patient view using **Open patient view**. Use the one-tap buttons to confirm meals and medicines.
6. The patient view checks meal and medicine schedules every 15 seconds. At the scheduled time it displays a reminder and sounds a repeating alarm (the patient page must remain open and the browser may require one tap/click to enable sound). The alarm stops after the patient confirms the task.
7. If a meal or medicine is still unconfirmed 30 minutes after its scheduled time, the server attempts an automated voice call and SMS to the saved family contact (caretaker number is used if no family number is saved).

## REST API
All patient-specific endpoints require a signed-in family account session.
- `GET /health` – service health check
- `GET /api/patient/<id>/status` – today's medicine and meal status
- `GET /api/patient/<id>/weekly` – last-seven-day confirmation percentage
- `GET /api/alerts/<id>` – items more than 30 minutes past schedule without confirmation
- `POST /confirm` JSON: `{"patient_id":1,"item_type":"medicine","item_id":1}` or item_type `meal`
- `POST /api/emergency/<id>` – returns the saved contact numbers for explicit call links

## Important implementation limits
- Patient-side sound alarms and browser notifications require the patient view to remain open. Browser notification permission is optional; sound may require one initial tap/click because of browser autoplay restrictions. For reminders while the page is closed, deploy a push-notification service or native mobile app.
- Automated caregiver voice calls and SMS use Twilio only when `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, and `TWILIO_FROM_NUMBER` are configured on the server. Set these environment variables and use a Twilio-enabled, verified destination number. Without credentials, the app continues to show missed-task status but cannot place the call. Test consent, number formatting, delivery, retries and escalation before real-world use.
- This is not a medical device. Food information is general education, not a prescription. The treating clinician's instructions must take priority. Medicine dose and timing must be entered exactly as prescribed and confirmed with the clinician/pharmacist.
- The current demo uses a family login and a patient-friendly view accessible from that account. A production release should add separate patient credentials, password reset, audit logs, encrypted backups, role-based access, consent, HTTPS, data retention controls and security testing.
- Weekly percentage currently counts confirmations against the current active schedule multiplied by seven; for precise historical adherence, keep dated schedule versions and generate each day's expected-dose records.

## Update note for users of the previous ZIP
The patient-save bug is fixed by flushing the patient row before inserting its default meal rows. The dashboard now displays the signed-in account name and email, and patient/family phone numbers have separate fields. An additive startup migration adds `family_phone` to an existing database without deleting its records.

If you are replacing an older extracted project, keep a backup of its `instance/eldercare.db`. To retain existing accounts and patient records, copy that database into the new project's `instance` folder (create the folder if it does not exist). Do not delete the database. If you start with a fresh folder and no database copy, create a new account and patient profile.
