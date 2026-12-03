# Banking Exam Notification Monitor (RBI · SEBI · NABARD · IFSCA · PFRDA)

Runs on **GitHub Actions** every ~20 min (free, cloud, independent of your PC). Detects new/changed
recruitment/exam links on the official sites, verifies them, emails you once, and publishes a dashboard on **GitHub Pages**.

    config.py                 sources, keywords, limits (edit here)
    monitor.py                fetch -> detect -> verify -> email -> export
    tests/test_monitor.py     offline tests
    .github/workflows/        the 24/7 scheduler
    data/monitor.db           SQLite history (committed by the bot = your dedupe memory)
    docs/index.html + data.json   dashboard (Pages serves /docs)

## Setup (about 10 minutes)
0. Local use: `pip install -r requirements.txt` then `python -m playwright install chromium` (needed for IFSCA/NABARD, which load lists with JavaScript).
1. **Gmail App Password**: Google Account -> Security -> turn on 2-Step Verification -> App passwords -> create one (16 chars).
2. Create a **new GitHub repo** (public = unlimited free Actions minutes; the data is only public notices, no secrets) and push this folder.
3. Repo -> Settings -> Secrets and variables -> Actions -> add:
   `GMAIL_USER` (your Gmail), `GMAIL_APP_PASSWORD`, `ALERT_TO` (logeshvaransugumar@gmail.com).
   Optional: `HEALTHCHECK_URL` (free healthchecks.io check; it emails you if the monitor itself stops).
4. Settings -> Pages -> Deploy from branch -> `main` / `/docs`. Dashboard: `https://<user>.github.io/<repo>/`.
5. Actions tab -> *monitor* -> **Run workflow**. First run silently baselines what is already on the sites (no email flood);
   from then on only new/changed items alert. Set `ALERT_ON_FIRST_RUN = True` to be emailed for existing items too.
6. **Test email**: locally `export GMAIL_USER=... GMAIL_APP_PASSWORD=...; python -c "import monitor;print(monitor.send_mail('test','hello'))"`.

## Verify the sources FIRST (important)
`pip install -r requirements.txt && python monitor.py --check-sources`
Shows, per URL, whether it loads and how many relevant links it finds. The careers-page URLs in `config.py`
were not testable from my build environment - fix any that FAIL/return 0 using the real URLs from each site.

## How "never duplicate / never invent" works
- ID = sha1(org + official URL). Already-alerted IDs are never emailed again. Same URL with changed text => one "UPDATED" email.
- Only links on the five official domains pass. Before alerting, the linked page/PDF must load (verification);
  unreachable ones stay pending and retry. Failed emails also stay pending and retry next run.
- Deadline/exam dates are regex-read from the notice itself; if absent the email says "Not stated" - never guessed.
- Bare homepage banners can be missed or misclassified; the dates are an aid, the official link is the truth.

## Reliability and health
3 retries with backoff per fetch; per-source failure counters; health email after 6 consecutive failed runs (~2 h);
workflow exits non-zero if every source fails (GitHub then emails you too); dashboard flags STALE if no run in 90 min;
runs and errors are logged (dashboard "Run log" + data/monitor.db).

## Known limits (be aware)
- GitHub cron can lag 5-30 min under load, not exact timing. GitHub pauses scheduled runs after 60 days of no repo
  activity; the bot's commits count as activity, so this stays alive.
- Pages that render links only via JavaScript or sit behind captchas/WAF can't be read by plain HTTP; `--check-sources`
  reveals this (0 links). Fix: find the site's RSS/JSON listing or add Playwright.
- Scanned-image PDFs have no extractable text, so dates show "Not stated".
- Alternative hosts: Render/Railway cron job (~$1-5/mo) running `python monitor.py` with a persistent disk or Postgres.
