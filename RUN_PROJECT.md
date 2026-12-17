# How to Run Operational Sense 

Follow the steps in order. You need **4 terminals** open at the same time: Database, Python service, Backend, Frontend.

> Use **PowerShell** for the commands, except Step 2b which needs **Git Bash**.
> Do all file work (copying, renaming, editing `.env` files) in **VS Code** or File Explorer, not in the terminal.

**Tip for `.env` files:** in File Explorer turn on *View > Show > File name extensions*. If Windows refuses to rename a file to `.env`, type `.env.` (with a dot at the end). Windows removes the last dot. In VS Code you can rename normally (right click > Rename or press F2).

---

## 0. Install once

| Tool | Notes |
| --- | --- |
| Docker Desktop | Must be **running** (whale icon in the taskbar) |
| Git for Windows | Also installs **Git Bash** (needed in Step 2b) |
| Node.js 20 or newer | Check: `node --version` |
| Python **3.12** | From python.org, tick "Add to PATH". Do **not** use 3.13 or newer (Whisper fails to install) |
| VS Code | To edit the files |

Check Python: `py -0` should list 3.12.

---

## 1. Get the code and prepare three values

```powershell
git clone <repo-url> operational-sense
cd operational-sense
git checkout <branch-name>
```

**Uploads folder:** the repo already has an `uploads` folder (`operational-sense\uploads`). Do not create a new one. The backend and the Python service must both point to it.

To get its path: open the `uploads` folder in File Explorer, click the address bar, copy the path, and change every `\` to `/`. Example: `C:/Projects/operational-sense/uploads`. Call this **UPLOADS_PATH**.

**Two secrets:** run this command twice and keep both outputs.

```powershell
[guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
```

Call the first one **JWT_SECRET** and the second one **TOKEN**.

---

## 2. Terminal 1: Database

### 2a. Start it

1. In VS Code, right click the `database` folder > **New File** > name it `.env`.
2. Paste these 3 lines and save:

```
POSTGRES_USER=postgres
POSTGRES_PASSWORD=postgres
POSTGRES_DB=opsense
```

3. Run:

```powershell
cd database
docker compose up -d
docker ps
```

`opsense-db` should be listed as running.

### 2b. Create the tables (first time only)

Open **Git Bash** in the `database` folder (right click the folder in File Explorer > "Open Git Bash here") and run:

```bash
bash scripts/migrate.sh
```

It ends with `All migrations up to date.`. Run it again after pulling new code; it skips files already applied.

---

## 3. Terminal 2: Python transcription service

1. In VS Code, open the folder `services/ai-engine`.Open the file `.env` there (create it with right click > **New File** if it is missing).
2. Put these 2 lines in it and save (use your **UPLOADS_PATH** and **TOKEN**):

```
TRANSCRIPTION_AUDIO_ROOT=<UPLOADS_PATH>
TRANSCRIBER_INTERNAL_TOKEN=<TOKEN> (from previous output)
```

3. Run:

```powershell
cd services\ai-engine
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m app.transcription.server
```

If PowerShell blocks the activate script, run `Set-ExecutionPolicy -Scope Process Bypass` and try again.

Check it from a new terminal: `curl.exe http://127.0.0.1:8000/health` should show `{"status":"ok"}`.

The first transcription downloads the Whisper model and is slow. This is normal.

---

## 4. Terminal 3: Backend

### 4a. Create the backend `.env`

1. In VS Code, open the folder `services/backend`.
2. Right click `.env.example` > **Copy**, then right click an empty area > **Paste**.
3. Rename the copy (`.env copy.example` or similar) to exactly **`.env`**.

**Why:** the backend only reads a file named `.env`. `.env.example` is just a template, so without your own `.env` the backend has no database URL or secret and will not start. Never put real keys in `.env.example`.

### 4b. Edit the backend `.env`

Change **only** these lines and save:

```
DATABASE_URL=postgresql://opsense_app:opsense_app_dev@localhost:5432/opsense
JWT_SECRET=<JWT_SECRET>
UPLOAD_DIR=<UPLOADS_PATH>
TRANSCRIBER_INTERNAL_TOKEN=<TOKEN>
GEMINI_API_KEY=<your key from Google AI Studio> 
GEMINI_MODEL=<model name, ask the team lead> for now: gemini-3.5-flash-lite
```
website for api key generation: https://aistudio.google.com/api-keys?_gl=1*alhot6*_up*MQ..*_gs*MQ..&gclid=Cj0KCQiA_bnYBhDcARIsANd3ZIpSxNJr4v46xVmWqKfdIyGzheoSoCGE4ATlRTaFWN1yzpT0wpnbj_oaAsWREALw_wcB&gbraid=0AAAAACn9t65aTxePZnG5af7b-EEtCgz-O
Rules:

- `DATABASE_URL` must use the user **`opsense_app`**, not `postgres`.
- `UPLOAD_DIR` must be the **same folder** as `TRANSCRIPTION_AUDIO_ROOT`.
- `TRANSCRIBER_INTERNAL_TOKEN` must be the **same** value as in the Python `.env`.

### 4c. Start it

```powershell
cd services\backend
npm ci
npm run dev
```

Success looks like a log line saying the server is listening on port 3000.

---

## 5. Terminal 4: Frontend

```powershell
cd apps\web
npm ci
npm run dev
```

Open the link shown in the terminal (usually `http://localhost:5173`). The frontend needs no `.env` for local development (it already points to the backend).

---

## 6. Try it

1. Sign up, then log in (new users join `Demo Org`).
2. Open the **Technician** page and choose voice capture.
3. Allow the microphone, speak for 10 to 20 seconds, then press **Confirm and continue**.
4. Watch the 4 steps: saved on device, uploaded, transcribed, extracted.
5. See the transcript and extracted fields on screen.

Check the database (any terminal):

```powershell
docker exec -it opsense-db psql -U postgres -d opsense
```

```sql
SELECT recording_id, processing_status, failure_code FROM recording ORDER BY created_at DESC LIMIT 3;
SELECT recording_id, status, transcript FROM transcription ORDER BY created_at DESC LIMIT 3;
SELECT recording_id, status, extraction FROM extraction_draft ORDER BY created_at DESC LIMIT 3;
```

Type `\q` to leave.

---

## 7. Every day after the first setup

| Terminal | Commands |
| --- | --- |
| Database | Open Docker Desktop, then `cd database` and `docker compose up -d` |
| Python | `cd services\ai-engine`, `.\.venv\Scripts\Activate.ps1`, `python -m app.transcription.server` |
| Backend | `cd services\backend`, `npm run dev` |
| Frontend | `cd apps\web`, `npm run dev` |

After editing any `.env`, **restart** that service (`Ctrl+C`, then start again).

---

## 8. Common problems

| Problem | Fix |
| --- | --- |
| `password authentication failed for user "opsense_app"` | Check `DATABASE_URL`. If it still fails, run `docker exec -it opsense-db psql -U postgres -d opsense -c "ALTER ROLE opsense_app PASSWORD 'opsense_app_dev';"`. Also stop any Postgres you installed on Windows (it can block port 5432) |
| `pip install` fails on `onnxruntime` | Your venv is not Python 3.12. Delete the `.venv` folder and redo Step 3 |
| Transcription failed, `HTTP 401` | The token differs between the two `.env` files. Make them identical and restart **both** services |
| Transcription failed, `HTTP 403` or `503` | `UPLOAD_DIR` and `TRANSCRIPTION_AUDIO_ROOT` are different. Make them identical and restart both |
| First transcription times out | The model is still downloading. Wait, then press **Retry processing** |
| Extraction failed, `503` | Gemini is busy. Press **Retry processing** later, or change `GEMINI_MODEL` |
| Microphone does not work | Use `http://localhost`, and allow the microphone in the browser |
| Docker command fails | Start Docker Desktop and wait until it says "running" |

---

## 9. Rules

- **Never commit `.env` files or API keys** to Git.
- Do not use `postgres` as the backend database user.
- Ask in the team channel with the **exact error text** if you are stuck.

---

## 10. Sprint 2 Demo Runbook

Use this quick checklist to demonstrate the full **offline voice recording → reconnect sync → Whisper transcription → LLM structured JSON extraction** flow:

1. **Start all 4 services:**
   - **Database:** `cd database && docker compose up -d` (verify `opsense-db` is healthy on port `5432`).
   - **AI Engine (Whisper):** `cd services/ai-engine && python -m app.transcription.server` (verify `GET http://127.0.0.1:8000/health` returns `{"status":"ok"}`).
   - **Backend API:** `cd services/backend && npm run dev` (verify `GET http://localhost:3000/health/ready` returns `{"status":"ready"}`).
   - **Web App:** `cd apps/web && npm run dev` (open `http://localhost:5173`).
2. **Sign Up & Sign In:** Create or sign in as a `TECHNICIAN` on `/` (account joins `Demo Org`).
3. **Simulate Offline Capture:** Open browser DevTools → Network → set throttling to **Offline**. Record or upload a 10–20s audio note on `/technician` and click **Confirm and continue**. Verify the draft saves locally in IndexedDB with status **Pending** and header shows **Sync paused (offline)**.
4. **Reconnect & Auto-Sync:** Switch DevTools Network back to **No throttling**. Verify `syncManager` automatically uploads the audio to `POST /api/v1/recordings` and syncs the draft to `POST /api/v1/drafts`.
5. **Verify Transcription & Structured Extraction:** Watch the live pipeline progress (`RECEIVED` → `TRANSCRIBING` → `TRANSCRIBED` → `EXTRACTING` → `EXTRACTED`) and confirm the Whisper transcript and AJV-validated JSON fields (`equipment`, `symptom`, `operating_condition`, `observation`) appear on the Drafts page.
6. **Supervisor Promotion:** Sign in as `SUPERVISOR` on `/supervisor/queue`, open the synced draft, and approve it to promote a `VERIFIED` record into `operational_case`.
