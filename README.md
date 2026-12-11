# Abanezer Altamo Gospel Music Store

Bilingual English/Amharic Telegram store built with Python, `python-telegram-bot` 22.8 and SQLite. Gospel music is referred to as **መዝሙር** in Amharic.

## What is implemented

- Persistent customer and admin reply keyboards, shown only to the configured admin for admin controls.
- Published album catalog, album detail, artist, descriptions, cover image and price.
- Per-album ownership. Only an approved payment unlocks that album.
- Volumes and track playback through Telegram `file_id`; no audio download to the host.
- `protect_content=True` for audio delivery. This discourages forwarding/saving but cannot prevent screen/audio recording.
- Manual payment methods with separate English and Amharic instructions.
- Screenshot `file_id` storage; screenshots do not unlock content. Admin must independently verify receipt.
- Atomic/idempotent payment review; only approved orders count as revenue.
- Customer order history, reports, basic customer list and editable help/admin contact settings.
- SQLite foreign keys, WAL, busy timeout, indexes, serialized writes, bounded update concurrency, two audio sends at a time, and bounded per-user cooldown memory.
- Safe album archive (history retained), hide/publish control, and database path configurable via environment.

## Important scope notes

This codebase is a production-oriented small-store baseline, not a guarantee of availability or capacity. The 256 MB / 0.25 vCPU free host is not suitable for promising 500 simultaneous active users. It is one polling process, with up to 3 concurrent update handlers and 2 audio sends. Keep the deployment to one instance.

The current admin UI provides album creation, publishing/hiding/archiving, covers, volume creation, audio upload, payment method creation/activation, payment review, reports, customer listing and help/contact settings. Advanced editing/reordering/deleting individual volumes/tracks, detailed customer profile drill-down, report exports and a full multi-page admin editor are not implemented in this delivery and should not be treated as available menu actions.

## Windows setup (PowerShell)

1. Extract the project into `C:\Projects\music-store-bot`. Do not copy the included development database or `.venv` from an old ZIP. The release ZIP should contain source only.
2. Create a virtual environment:

```powershell
cd C:\Projects\music-store-bot
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

3. Create `.env` from the template and edit it locally:

```powershell
Copy-Item .env.example .env
notepad .env
```

Set `BOT_TOKEN` and numeric `ADMIN_ID`. Never send your token to anyone or commit `.env`.
4. Run automated tests and compile check:

```powershell
python -m unittest discover -s tests -v
python -m compileall -q .
```

5. Start:

```powershell
python main.py
```

In Telegram, send `/start` as a customer and `/admin` as the configured administrator. The bot token must not be used by another polling instance at the same time.

## Admin usage

- `/admin` opens the administrator dashboard and persistent admin keyboard.
- Add album: Manage Albums → Add album; complete title, artist, price and descriptions.
- Open album → set cover, add volume, publish when ready.
- Manage Tracks → album → volume; send audio with a caption for the track title. Telegram `file_id` is stored.
- Payment Methods → add; format:
  `Telebirr | Account Holder | Account Number | English instructions | Amharic instructions`
- Pending Payments → inspect screenshot and independently check the money arrived before approving/rejecting.
- Store Settings → set administrator contact and help text.
- `/cancel` clears an active admin text workflow.

## Database and backups

Default local DB: `music_store.db` in the project root. Set `DATABASE_PATH` to a provider-confirmed persistent, writable path to override it. SQLite WAL may create `-wal` and `-shm` sidecar files while running; stop the bot before making a simple file copy. For a live backup, use SQLite's online backup API or a scheduled provider snapshot. Keep encrypted/off-host backups and test restoring them.

## FadeHost deployment (verified against current FadeHost documentation)

FadeHost currently documents a free bot plan with 256 MB RAM, 0.25 vCPU, 3 GB persistent disk under `/data`, 1 GB/day combined traffic, and one bot/app per verified account. A bot using long polling without a web address stays running; the idle-sleep behavior applies to apps with a web address. The free-plan firewall allows outbound HTTPS on TCP 443, which is what Telegram Bot API polling uses. This is a modest host: do not expect 500 simultaneous active users. Keep the app to one polling process and monitor memory, CPU and traffic. [FadeHost free plan](https://www.fadehost.com/docs/app-free-plan/) · [Python Telegram hosting](https://www.fadehost.com/telegram-bot-hosting/python-telegram-bot/) · [Firewall](https://www.fadehost.com/docs/app-firewall/)

### Deploy from GitHub

1. Push this repository to GitHub (commands below).
2. Sign in at [FadeHost](https://laplace.fadehost.com/) and verify your email.
3. Create a **Telegram bot** from the repository. FadeHost's documented GitHub deployment flow detects Python from `requirements.txt`, installs it, and starts `python main.py` when `main.py` is at the repository root. You can explicitly set Start command to `python main.py`; no build command is needed.
4. In the create dialog, set environment variables:
   - `BOT_TOKEN` = your real BotFather token (enter only in FadeHost, never in chat or GitHub)
   - `ADMIN_ID` = your numeric Telegram user ID
   - `DATABASE_PATH` = `/data/music_store.db`
   - `MAX_CONCURRENT_UPDATES` = `2`
   - `LOG_LEVEL` = `INFO`
5. Deploy. Open the app's **Overview / live console** and confirm the log says SQLite initialized and the bot is polling. Test `/start` and `/admin` in Telegram.
6. Do not enable a web address for this polling bot; it does not need an inbound port. The bot can run without a web address and avoid the web-app idle-sleep behavior.

FadeHost documents `/data` as retained across deploys, and its Files tab can inspect files under `/data`. The app settings also include the repository, branch, start command and environment variables. Updating environment variables saves and restarts the app. [App hosting and settings](https://www.fadehost.com/docs/app-hosting/)

### Update after a GitHub push

With GitHub auto-deploy enabled, pushing to the configured branch triggers a redeploy. Check the Deploys tab and live console. A manual deploy is also available from the app page. **Deploy** pulls and builds the latest commit; **Restart** only relaunches the already deployed version. Back up the database before schema changes. [FadeHost CLI and deploy commands](https://fadehost.com/docs/cli/)

### Database backups and recovery

The `/data/music_store.db` file persists across deploys, but do not assume this means it is backed up. Copy it from the FadeHost Files tab or use a provider-supported backup option, and keep an off-host copy. Stop the bot before a simple raw file copy so SQLite WAL writes are checkpointed; otherwise use SQLite's online backup API. Test restoring a copy locally before relying on it. If a deployment fails, use Deploys rollback or the live console, fix the environment/dependency issue, then redeploy. Do not delete or recreate the app just to update code.

FadeHost documents daily traffic limits on the free tier; media should remain stored by Telegram `file_id` as this project does. Check Plan and usage if traffic or resource usage approaches the limit. [Free plan and traffic limits](https://www.fadehost.com/docs/app-free-plan/)

## GitHub commands (run only after reviewing `git status`)

```powershell
cd C:\Projects\music-store-bot
git init
git status --short
git add .
git status
git commit -m "Prepare gospel music store bot"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git
git push -u origin main
```

If `origin` already exists, inspect it with `git remote -v`; update it only if needed using `git remote set-url origin https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git`. Never add `.env`, `*.db`, `.venv`, logs or customer payment screenshots. The `.gitignore` excludes these.

## Tests

Run `python -m unittest discover -s tests -v`. Tests use a temporary SQLite DB and cover initialization, registration, album publish/archive, volumes/tracks, orders, screenshot submission, approval/rejection, duplicate prevention, ownership, settings, reports, rollback, keyboard separation and rate limiting. Telegram network delivery, live Bot API behavior, FadeHost persistence/sleep and live payment verification require a real bot/account/provider and cannot be proven by offline tests.
