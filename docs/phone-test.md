# Testing the citizen app on a real phone (Expo Go, local backend)

Goal: prove on a real device what the web build and the unit tests cannot: camera, GPS permission, secure token storage, and sending after being offline.

You need the computer that runs the backend and the phone on **the same Wi-Fi**. A phone cannot reach `localhost` on your computer, so every URL below uses your computer's LAN address.

## 0. Before you start

1. Install **Expo Go** on the phone. This project is Expo SDK 57; the Expo Go version in the store must support SDK 57. If it says the project is incompatible, you need a development build instead (`npx expo run:android`), which is not covered here.
2. Find the computer's LAN address (Windows: `ipconfig`, the IPv4 address of the Wi-Fi adapter; call it `LAN_IP`, for example `192.168.1.50`).
3. Allow inbound connections on ports **8000** (API), **8081** (Expo) and **9000** (photo storage) in the Windows firewall for the private network. Check from the phone's browser: `http://LAN_IP:8000/health` must answer once the API is running.

## 1. Backend

From the repository root (Git Bash), with the virtual environment active.

```bash
docker compose up -d db minio
# The compose file keeps Redis inside its own network; the API on your computer needs it on localhost.
docker run -d --name civix-phone-redis -p 127.0.0.1:6379:6379 redis:7-alpine
```

Create `.env` in the repository root (it is git-ignored) with at least:

```
DATABASE_URL=postgresql+asyncpg://civix:replace-this-local-password@localhost:5432/civix
POSTGRES_PASSWORD=replace-this-local-password
REDIS_URL=redis://localhost:6379/0
S3_ENDPOINT_URL=http://LAN_IP:9000
S3_ACCESS_KEY=civix
S3_SECRET_KEY=replace-this-minio-password
MINIO_ROOT_PASSWORD=replace-this-minio-password
REPORT_HASH_SECRET=any-long-random-string-for-local-use
```

`S3_ENDPOINT_URL` must be the LAN address, not `localhost`: the API hands the phone a signed upload link for the photo, and that link points at this host.

Create the two buckets once (MinIO console at `http://localhost:9001`, user `civix`, the password above): `civix-private` and `civix-public`.

```bash
python -m alembic upgrade head
CIVIX_ENV=development python -m app.dev_seed        # makes the municipality with code "dev"
python -m uvicorn app.api.main:app --host 0.0.0.0 --port 8000
```

In a second terminal, start the worker so reports become incidents and move through the lifecycle:

```bash
python -m celery -A app.celery_entry.celery_app worker --loglevel=INFO --pool=solo   # --pool=solo is for Windows
```

In a third, the scheduler, which runs the alert job every 30 seconds:

```bash
python -m celery -A app.celery_entry.celery_app beat --loglevel=INFO
```

Road status and alerts need a road map. Import one for the streets you will stand on (`scripts/build_kathmandu_routing_data.py --osm-file <file>`, see `docs/routing-architecture.md`). Without it, reports still send, but no road status appears and "Follow roads within 1 km of me" says it cannot.

### Accounts

* **Citizen:** make it in the app (Profile, "Create a new account"). Username 3 or more characters, password 10 or more, municipality code `dev`. Make two citizens (for example `tester-one` and `tester-two`) to check that reports from different people are counted separately.
* **Official** (to move a report along): an administrator command, never an app screen.
  ```bash
  python -m app.security.admin --username dev-supervisor --role MUNICIPAL_SUPERVISOR --municipality-code dev
  ```
  It asks for the password in the terminal. Keep it out of notes and chat.

## 2. The app

```bash
cd citizen-mobile
cp .env.example .env        # then edit: put LAN_IP into EXPO_PUBLIC_CIVIX_API_URL
npm ci
npx expo start              # LAN mode (the default)
```

Scan the QR code with Expo Go (Android) or the Camera app (iOS). After changing `.env`, restart with `npx expo start --clear`.

`EXPO_PUBLIC_CIVIX_DATA_MODE=live` is required. In `demo` the app shows sample reports and sends nothing; the screen says so.

## 3. Checklist

Tick each line on the phone. Write down what you saw if it fails.

### Camera and photo
- [ ] Report > **Take photo** asks for camera permission; allowing it opens the camera.
- [ ] After taking a photo it appears in the box with "Hidden location data removed from the photo".
- [ ] Denying the camera permission shows no crash and you can still use **Choose a photo**.
- [ ] Choosing a HEIC/HEIF photo (iPhone library) shows "This kind of photo is not supported" instead of uploading.
- [ ] **Location data really gone:** send a photo taken with location tagging on, open the uploaded object in the MinIO console, download it and run `exiftool file.jpg`. There must be **no GPS** and no camera/serial fields. (Only an Orientation tag may remain.)

### GPS
- [ ] Opening Report asks for location permission; allowing it shows "Position found (±N m)" with a believable N outdoors.
- [ ] Denying it shows the permission message and **Send report stays off**. There is no made-up position.
- [ ] Switching the phone's location off shows "Location is switched off", and **Try GPS again** works after switching it on.
- [ ] Indoors, a rough fix (over 100 m) shows the accuracy warning.
- [ ] The coordinates stored for the report match where you stood (check with the SQL query below).

### Sign-in
- [ ] While signed out, Report and My reports show "Sign in so your report counts toward road status."
- [ ] Wrong password shows "Wrong username or password."; a taken username shows "That username is taken."; a 9-character password is refused.
- [ ] Creating an account signs you in and the banner disappears.
- [ ] **Persistence:** fully close Expo Go (swipe it away), reopen the app: you are still signed in (Profile shows your name) without typing the password.
- [ ] Sign out, then reopen: you are signed out and the token is gone.

### Offline, then online
- [ ] Switch on airplane mode. Make a report with a photo and press **Send report**. It says **"Saved on your phone — not sent yet"**, never "Report received".
- [ ] My reports lists it under "Saved on your phone · not sent yet", with **Send now** and **Delete**.
- [ ] Close and reopen the app while still offline: the report is still there.
- [ ] Switch airplane mode off. Within about 20 seconds (or press **Send now**) the report disappears from the waiting list and appears as "Received".
- [ ] The report exists once on the server (SQL below). Pressing **Send now** twice does not make two.
- [ ] While **signed out**, a report waits with "Sign-in needed to send"; after signing in it is sent without making it again.

### Alerts
- [ ] Alerts tab, signed in: **Follow roads within 1 km of me** adds an area (with a road map imported).
- [ ] As an official, close a road inside that area in the web admin (road updates). Within about a minute the alert appears **without pulling to refresh**, with a dot on the Alerts tab.
- [ ] Tapping the alert clears "New". The Nepali toggle shows the Nepali title and text.
- [ ] Put the app in the background and return: the list is up to date and live alerts still arrive.
- [ ] **Stop following** removes the area.
- [ ] Sign out and sign in as another tester: the first tester's alerts are not shown.

### Sign-in limit
- [ ] After many wrong passwords in a row (20 by default) the app says how many minutes to wait.

### Status
- [ ] Move the report along as an official (below) and pull down to refresh My reports after each step: Under review, Verified, Assigned, Work started, Marked fixed.
- [ ] When marked fixed, the card asks "The municipality says this is fixed. Is it?" and shows the municipality's note and after-photo. **Yes, it is fixed** changes it to "Fix confirmed by you"; on another report **No, still there** changes it to "Reopened".
- [ ] The Nepali toggle (Profile > Language) changes every screen above, including the account form and Profile.

## 4. Looking at what happened

```bash
docker compose exec db psql -U civix -d civix -c \
  "select source_provider_id, submitter_category, st_y(location::geometry) lat, st_x(location::geometry) lon, observed_at, incident_id is not null as linked from observations order by created_at desc limit 5;"
```

Moving a report along as the supervisor (the token stays in a shell variable and is never printed):

```bash
API=http://localhost:8000/api/v1
read -s -p "supervisor password: " PW; echo
TOKEN=$(curl -s $API/auth/login -H 'Content-Type: application/json' \
  -d "{\"username\":\"dev-supervisor\",\"password\":\"$PW\"}" | python -c "import sys,json;print(json.load(sys.stdin)['token'])")
INC=<incident id from the web admin or the observations query>
curl -s -X POST $API/incidents/$INC/review     -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"decision":"CONFIRMED"}'
curl -s -X POST $API/incidents/$INC/assignment -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"team":"Ward crew","due_at":"2030-01-01T00:00:00Z","notes":"phone test"}'
curl -s -X POST $API/incidents/$INC/start-work -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{}'
```

Do the last step, **resolve**, in the web admin because it needs an after-photo: `cd frontend`, set `NEXT_PUBLIC_CIVIX_API_URL=http://localhost:8000/api/v1` and `NEXT_PUBLIC_CIVIX_DATA_MODE=live`, `npm run dev`, sign in at `http://localhost:3000/official`, open the incident, **Mark resolved**, choose a photo, and resolve.

## Known limits of this test

* Expo Go cannot test background behaviour: the retry timer only runs while the app is open.
* The road status line on My reports appears only for a report within 40 m of a mapped road.
* The after-photo link works for 5 minutes. If the picture does not load, pull down to refresh.
* There is no phone push: alerts arrive only while the app is open.
* The app follows areas, not planned trips.
