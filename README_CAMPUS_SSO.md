# Campus SSO setup and verification

David Noyes | December 1, 2026 | Windows PowerShell

The local campus provider authenticates a demonstration campus account. The shared staff
app checks its staff mapping, calls Colin's staff-login handoff, and requires Shek's MFA.
The pending MFA window is 300 seconds. The demonstrated destination is staff welcome.

## 1. Install in a fresh clone

Run in Windows PowerShell:

```powershell
git clone --branch human-only https://github.com/ckoranec/devops-TheRobotProject.git campus-demo
Set-Location campus-demo
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Stop if any command fails. Use the explicit `.venv` Python commands below.

## 2. Initialize the fresh database once

Choose two fake campus passwords at the hidden prompts. Remember them privately.
This calls Colin’s initializer and suppresses its printed demonstration credentials.

```powershell
.\.venv\Scripts\python.exe -c "import os,getpass,contextlib,io; from pathlib import Path; from backend.auth.database import DB_FILE; assert not Path(DB_FILE).exists(), 'Database already exists; do not rerun initialization'; os.environ['CAMPUS_FAKE_STAFF_PASSWORD']=getpass.getpass('Choose campus_staff password: '); os.environ['CAMPUS_FAKE_STUDENT_PASSWORD']=getpass.getpass('Choose campus_student password: '); from backend.auth.initialize_database import initialize_database; output=io.StringIO(); ctx=contextlib.redirect_stdout(output); ctx.__enter__(); initialize_database(); ctx.__exit__(None,None,None); print('Database initialized.')"
```

The initializer creates staff/campus tables, seeds demonstration accounts, and
maps `CAMPUS-1001` to `staff_test`. `CAMPUS-2001` has no staff mapping.
Do not rerun against an existing database: the current mapping insert can
raise a duplicate-key error. Do not delete an existing working MFA database.

## Launch and sign in

Run `python -m campus_sso.run_demo` in the activated virtual environment. The launcher
starts `campus_sso.campus_provider` on 5052 and `backend.auth.app` on 5051.
Wait for READY and open http://127.0.0.1:5051/campus. Use 127.0.0.1 consistently.
Direct shared-app startup enables Flask debugging and its reloader. Ctrl+C stops the demo.

Use the campus password chosen for this clone. For a new MFA enrollment use a separately
labelled authenticator entry. Staff logout ends staff access. Confirm provider logout
at http://127.0.0.1:5052/logout to require credentials again. Keeping the provider
session allows remembered sign-in and still requires fresh staff MFA.

The launcher generates missing runtime keys and shares the environment across both
processes. FLASK_SECRET_KEY signs the staff session, CAMPUS_SSO_SIGNING_KEY is shared
for token signing and verification, and CAMPUS_IDP_COOKIE_SECRET signs the provider
session. Keep account passwords and runtime key values private. If MFA fails, check the
clone's authenticator entry and cooldown. Preserve existing databases.

## Verification

Windows working copy based on 81e883d. Two focused tests passed in 1.02 seconds.
`python -m pytest -q campus_sso backend/auth` produced 137 passed and 1 skipped
in 82.80 seconds. Both live starts reached READY with Ctrl+C between them.
Staff and provider events are recorded in backend/auth/account_activity.log and
campus_sso/provider_activity.log.

Coty: “the system's own steps should take 10–12 seconds.” Later clarification:
“Anything under 10 seconds passes; I just need real readings.”

Manual stopwatch readings in seconds, from the triggering click to the visible destination.

| Transition | Run 1 | Run 2 | Run 3 |
| --- | ---: | ---: | ---: |
| Campus sign-in to credential form | .20 | .13 | .20 |
| Submit staff credentials to MFA page | .21 | .14 | .19 |
| Submit valid MFA code to staff welcome | .33 | .14 | .13 |
| Remembered campus sign-in to MFA page | .14 | .13 | .13 |
| Submit student credentials to staff refusal | .14 | .14 | .20 |

Failed or expired attempts: NONE


## Campus SSO browser timings - December 2, 2026

Measured in Microsoft Edge DevTools using the Network panel's Finish time.
Each column represents a separate browser transition. Full sign-in time,
including credential and MFA entry, was not measured in these runs.

| Run | Campus sign-in to credentials | Valid MFA code to staff page | Student credentials to refusal |
| --- | ---: | ---: | ---: |
| 1 | 9 ms | 16 ms | 12 ms |
| 2 | 54 ms | 29 ms | 22 ms |
| 3 | 5 ms | 12 ms | 10 ms |
| 4 | 13 ms | 25 ms | 17 ms |
| 5 | 13 ms | 20 ms | 19 ms |

On the fifth refusal run, the provider accepted the password for demo student
CAMPUS-2001. The staff app logged no_staff_role, returned HTTP 403, and
displayed "Staff access refused."
