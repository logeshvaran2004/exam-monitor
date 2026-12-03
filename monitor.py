#!/usr/bin/env python3
"""Official-site exam notification monitor. See README.md."""
import argparse, hashlib, io, json, logging, os, re, smtplib, sqlite3, ssl, sys, time
from datetime import datetime, timezone
from email.message import EmailMessage
from urllib.parse import urljoin, urlparse, unquote
import html as _h
import requests
from types import SimpleNamespace
from bs4 import BeautifulSoup
from dateutil import parser as dparse
import config

ROOT = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(ROOT, "data", "monitor.db")
OUT_PATH = os.path.join(ROOT, "docs", "data.json")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ExamNoticeMonitor/1.0)"}
NA = "Not stated in notice - check the official link"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

SCHEMA = """
CREATE TABLE IF NOT EXISTS notifications(id TEXT PRIMARY KEY, org TEXT, title TEXT, url TEXT, ntype TEXT,
  first_seen TEXT, notice_date TEXT, deadline TEXT, exam_date TEXT, enriched INT DEFAULT 0, attempts INT DEFAULT 0,
  alerted INT DEFAULT 0, seeded INT DEFAULT 0, updated INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS health(org TEXT PRIMARY KEY, last_ok TEXT, last_error TEXT, fails INT DEFAULT 0,
  last_run TEXT, last_count INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS logs(ts TEXT, level TEXT, msg TEXT);
"""
now = lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")

def connect(path=DB_PATH):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    c = sqlite3.connect(path); c.row_factory = sqlite3.Row; c.executescript(SCHEMA); return c

def log(c, level, msg):
    getattr(logging, level.lower())(msg)
    c.execute("INSERT INTO logs VALUES(?,?,?)", (now(), level, msg[:500]))
    c.execute("DELETE FROM logs WHERE rowid NOT IN (SELECT rowid FROM logs ORDER BY rowid DESC LIMIT 1000)")

def http_get(url, retries=3):
    err = None
    for i in range(retries):
        try:
            r = requests.get(url, headers=HEADERS, timeout=30, verify=config.VERIFY_SSL)
            r.raise_for_status(); return r
        except Exception as e:
            err = e; time.sleep(2 ** (i + 1))
    raise RuntimeError(f"{url}: {err}")

def needs_render(url):
    p = urlparse(url); host = (p.hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in config.RENDER_HOSTS) and not p.path.lower().endswith(".pdf")

def render_get(url, trace=None):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        try:
            pg = b.new_page(user_agent=HEADERS["User-Agent"])
            if trace is not None:
                pg.on("response", lambda r: trace.append((r.status, r.url)) if r.request.resource_type in ("xhr", "fetch") else None)
            pg.goto(url, wait_until="networkidle", timeout=60000)
            try: pg.wait_for_selector("table tbody tr td", timeout=12000)
            except Exception: pass
            pg.wait_for_timeout(2000)
            return SimpleNamespace(text=pg.content())
        finally: b.close()

def get_page(url, retries=3):
    """Listing pages: headless browser for JS sites, plain HTTP otherwise (and as fallback)."""
    if needs_render(url):
        for i in range(min(retries, 2)):
            try: return render_get(url)
            except Exception as e: logging.warning("render failed %s: %s", url, str(e)[:120]); time.sleep(3)
    return http_get(url, retries)

def is_listing(url):
    return any(url.startswith(p) for p in config.LISTING_PAGES)

def clean_url(u):
    p = urlparse(u)
    q = "&".join(kv for kv in p.query.split("&") if kv and not kv.lower().startswith("csrt="))
    return p._replace(query=q, fragment="").geturl()

def is_official(url):
    h = (urlparse(url).hostname or "").lower()
    return urlparse(url).scheme in ("http", "https") and any(h == d or h.endswith("." + d) for d in config.ALLOWED_DOMAINS)

def classify(title):
    for t, rx in config.TYPE_RULES:
        if re.search(rx, title, re.I): return t
    return "Other"

def relevant(title, url=""):
    if re.search(config.NOISE, title, re.I): return False
    return bool(re.search(config.RELEVANT, title, re.I) or re.search(config.URL_HINT, url, re.I))

GENERIC = r"^(view|download|click here|here|pdf|read more|details|apply( now)?|link)$"

def extract_links(html, base, listing=False):
    out, seen_t = {}, set()
    if re.search(r"<rss|<feed", html[:2000], re.I):          # RSS feed (e.g. RBI press releases)
        for it in re.findall(r"<item>(.*?)</item>", html, re.S | re.I):
            t = re.search(r"<title>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</title>", it, re.S | re.I)
            l = re.search(r"<link>\s*(.*?)\s*</link>", it, re.S | re.I)
            if not (t and l): continue
            title = re.sub(r"\s+", " ", _h.unescape(t.group(1))).strip(); url = clean_url(_h.unescape(l.group(1)).strip())
            if 8 <= len(title) <= 300 and is_official(url) and relevant(title, url): out.setdefault(url, title)
        return out
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("#", "javascript", "mailto", "tel")): continue
        title = re.sub(r"\s+", " ", a.get_text(" ", strip=True) or a.get("title", "")).strip()
        url = clean_url(urljoin(base, href))   # strips session tokens (csrt) so IDs stay stable
        row = a.find_parent("tr"); from_row = False
        if row is not None and (re.match(GENERIC, title, re.I) or len(title) < 8):
            title = re.sub(r"\s+", " ", re.sub(r"\b(View|Download)\b", "", row.get_text(" ", strip=True))).strip()[:300]; from_row = True
        if len(title) < 8 and re.search(config.URL_HINT, url, re.I):
            title = unquote(os.path.basename(urlparse(url).path)) or title
        if not (8 <= len(title) <= 300 and is_official(url)): continue
        ok = relevant(title, url) or (listing and row is not None and not re.search(config.NOISE, title, re.I))
        if not ok: continue
        if from_row:                      # View + Download links in one row = one notice
            if title in seen_t: continue
            seen_t.add(title)
        out.setdefault(url, title)
    return out

def discover(html, base):
    out = []
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        u = clean_url(urljoin(base, a["href"].strip()))
        t = a.get_text(" ", strip=True)
        if (is_official(u) and not u.lower().endswith((".pdf", ".doc", ".docx", ".jpg", ".png", ".zip"))
                and re.search(config.DISCOVER, t + " " + u, re.I) and u not in out):
            out.append(u)
    return out[:config.MAX_DISCOVERED]

DATE = r"\d{1,2}(?:st|nd|rd|th)?[\s\-/.,]+(?:[A-Za-z]{3,9}|\d{1,2})[\s\-/.,]+\d{4}"
DEADLINE = r"last date|closing date|apply (?:on or )?before|submitted? (?:on or )?before|apply online (?:till|until|by)"
EXAM = r"(?:exam(?:ination)?|online test|written test|test|phase[- ]?\w+)\s*(?:date|(?:will be |is |to be )?(?:held|scheduled|conducted))"

def to_iso(s):
    try: return dparse.parse(re.sub(r"(?<=\d)(st|nd|rd|th)", "", s), dayfirst=True).date().isoformat()
    except Exception: return None

def date_after(text, label_rx, window=120):
    for m in re.finditer(label_rx, text, re.I):
        d = re.search(DATE, text[m.end():m.end() + window])
        if d and to_iso(d.group()): return to_iso(d.group())
    return None

def page_text(resp):
    if len(resp.content) > 8_000_000: return ""
    if "pdf" in resp.headers.get("content-type", "").lower() or resp.url.lower().endswith(".pdf"):
        from pypdf import PdfReader
        rd = PdfReader(io.BytesIO(resp.content))
        return " ".join((p.extract_text() or "") for p in rd.pages[:6])[:200000]
    return BeautifulSoup(resp.text, "html.parser").get_text(" ")[:200000]

def extract_details(title, text):
    text = re.sub(r"\s+", " ", text)
    m = re.search(DATE, title)
    return {"notice_date": (to_iso(m.group()) if m else None) or date_after(text, r"dated|date of (?:issue|publication)|notification date"),
            "deadline": date_after(text, DEADLINE), "exam_date": date_after(text, EXAM)}

def scan_source(c, src, fetch=get_page):
    links, errors, seen, found = {}, [], set(src["urls"]), 0
    for u in src["urls"]:
        try:
            html = fetch(u).text; links.update(extract_links(html, u, is_listing(u)))
            for d in (discover(html, u) if src.get("discover", True) else []):
                if d in seen or found >= config.MAX_DISCOVERED: continue
                seen.add(d)
                try: links.update(extract_links(fetch(d, retries=1).text, d)); found += 1
                except Exception: pass
        except Exception as e: errors.append(str(e)); log(c, "WARNING", f"{src['org']} fetch failed: {e}")
    ok = len(errors) < len(src["urls"])
    h = c.execute("SELECT fails FROM health WHERE org=?", (src["org"],)).fetchone()
    fails = (h["fails"] if h else 0)
    if ok:
        c.execute("INSERT OR REPLACE INTO health VALUES(?,?,?,?,?,?)", (src["org"], now(), errors[0] if errors else None, 0, now(), len(links)))
        if not links: log(c, "WARNING", f"{src['org']}: page loaded but 0 relevant links (layout change or JS-rendered page?)")
    else:
        fails += 1
        c.execute("INSERT OR REPLACE INTO health VALUES(?,COALESCE((SELECT last_ok FROM health WHERE org=?),NULL),?,?,?,0)",
                  (src["org"], src["org"], errors[0], fails, now()))
        if fails == config.ALERT_AFTER_FAILS:
            send_mail(f"[Monitor health] {src['org']} unreachable for {fails} runs", f"{src['org']} failed {fails} consecutive runs.\n{errors[0]}")
        return 0
    first_time = c.execute("SELECT COUNT(*) FROM notifications WHERE org=?", (src["org"],)).fetchone()[0] == 0
    seed = first_time and not config.ALERT_ON_FIRST_RUN
    new = 0
    for url, title in links.items():
        nid = hashlib.sha1(f"{src['org']}|{url}".encode()).hexdigest()
        row = c.execute("SELECT title FROM notifications WHERE id=?", (nid,)).fetchone()
        if row is None:
            c.execute("INSERT INTO notifications(id,org,title,url,ntype,first_seen,alerted,seeded) VALUES(?,?,?,?,?,?,?,?)",
                      (nid, src["org"], title, url, classify(title), now(), int(seed), int(seed))); new += 1
        elif row["title"] != title:  # same link, changed text => treat as an update
            c.execute("UPDATE notifications SET title=?,ntype=?,alerted=0,updated=1,enriched=0,attempts=0 WHERE id=?", (title, classify(title), nid))
            new += 1
    log(c, "INFO", f"{src['org']}: {len(links)} relevant links, {new} new/updated" + (" (baseline seeded)" if seed else ""))
    return new

def enrich(c, fetch=http_get):
    rows = c.execute("SELECT * FROM notifications WHERE enriched=0 AND attempts<3 ORDER BY alerted ASC, first_seen DESC LIMIT ?", (config.MAX_ENRICH_PER_RUN,)).fetchall()
    for r in rows:
        try:
            resp = fetch(r["url"], retries=2); text = page_text(resp)
            if "pdf" not in resp.headers.get("content-type", "").lower() and not r["url"].lower().endswith(".pdf"):
                soup = BeautifulSoup(resp.text, "html.parser")
                for t in soup.find_all(["a", "iframe", "embed"]):
                    ref = (t.get("href") or t.get("src") or "").strip(); p = urljoin(r["url"], ref)
                    if ".pdf" in ref.lower() and is_official(p):
                        try: text += " " + page_text(fetch(p, retries=2))
                        except Exception: pass
                        break
            d = extract_details(r["title"], text)
            c.execute("UPDATE notifications SET notice_date=?,deadline=?,exam_date=?,enriched=1 WHERE id=?", (d["notice_date"], d["deadline"], d["exam_date"], r["id"]))
        except Exception as e:
            c.execute("UPDATE notifications SET attempts=attempts+1 WHERE id=?", (r["id"],))
            log(c, "WARNING", f"verify/fetch failed ({r['org']}): {e}")

def send_mail(subject, text, html=None):
    user, pw = os.environ.get("GMAIL_USER"), os.environ.get("GMAIL_APP_PASSWORD")
    to = os.environ.get("ALERT_TO", "logeshvaransugumar@gmail.com")
    if not user or not pw or os.environ.get("NO_EMAIL"):
        logging.error("Email not sent (credentials missing or --no-email): %s", subject); return False
    m = EmailMessage(); m["Subject"], m["From"], m["To"] = subject, user, to
    m.set_content(text)
    if html: m.add_alternative(html, subtype="html")
    for i in range(3):
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=30) as s:
                s.login(user, pw); s.send_message(m); return True
        except Exception as e:
            logging.error("SMTP attempt %d failed: %s", i + 1, e); time.sleep(5 * (i + 1))
    return False

def format_alert(r):
    f = lambda v: v or NA
    tag = "UPDATED " if r["updated"] else ""
    fields = [("Organization", r["org"]), ("Post / Notice", r["title"]), ("Type", r["ntype"]),
              ("Notification date", r["notice_date"] or f"{r['first_seen'][:10]} (first seen by monitor)"),
              ("Application deadline", f(r["deadline"])), ("Exam date", f(r["exam_date"])), ("Official link", r["url"])]
    text = "\n".join(f"{k}: {v}" for k, v in fields) + "\n\nDates are auto-read from the notice; always confirm in the official document."
    esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;")
    rows = "".join(f"<tr><td><b>{k}</b></td><td>{esc(v) if k != 'Official link' else f'<a href=\"{esc(v)}\">{esc(v)}</a>'}</td></tr>" for k, v in fields)
    return f"[{r['org']}] {tag}{r['ntype']}: {r['title'][:90]}", text, f"<table cellpadding=6>{rows}</table><p>Auto-read dates; confirm in the official document.</p>"

def send_pending(c):
    rows = c.execute("SELECT * FROM notifications WHERE alerted=0 AND enriched=1 AND ntype!='Other' ORDER BY first_seen LIMIT ?", (config.MAX_ALERTS_PER_RUN,)).fetchall()
    for r in rows:
        if not is_official(r["url"]): continue
        if send_mail(*format_alert(r)):
            c.execute("UPDATE notifications SET alerted=1 WHERE id=?", (r["id"],)); log(c, "INFO", f"Alert sent: {r['org']} - {r['title'][:80]}")
        else: log(c, "ERROR", f"Alert FAILED, will retry next run: {r['title'][:80]}")

def export(c, path=OUT_PATH):
    q = lambda s: [dict(x) for x in c.execute(s)]
    data = {"generated": now(), "notifications": q("SELECT * FROM notifications ORDER BY first_seen DESC"),
            "health": q("SELECT * FROM health"), "logs": q("SELECT * FROM logs ORDER BY rowid DESC LIMIT 150")}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(data, open(path, "w"), indent=1)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--no-email", action="store_true"); ap.add_argument("--check-sources", action="store_true"); ap.add_argument("--debug", metavar="URL")
    a = ap.parse_args()
    if a.no_email: os.environ["NO_EMAIL"] = "1"
    if a.debug:
        trace = []
        h = (render_get(a.debug, trace) if needs_render(a.debug) else get_page(a.debug, 1)).text
        soup = BeautifulSoup(h, "html.parser"); print("html length", len(h), "| table rows:", len(soup.find_all("tr")))
        for r in soup.find_all("tr")[:6]: print("ROW:", re.sub(r"\s+", " ", r.get_text(" ", strip=True))[:150])
        print("XHR/fetch calls seen:"); [print("  ", s, u) for s, u in trace]
        for x in soup.find_all("a", href=True)[:80]:
            t = re.sub(r"\s+", " ", x.get_text(" ", strip=True))[:90]; u = urljoin(a.debug, x["href"])
            print("KEEP" if t and relevant(t, u) and is_official(u) else "skip", "|", t, "|", u)
        print("discovered pages:", discover(h, a.debug)); return 0
    if a.check_sources:
        for s in config.SOURCES:
            tot = {}
            for u in s["urls"]:
                try:
                    h = get_page(u, 1).text; l = extract_links(h, u, is_listing(u)); tot.update(l)
                    print(s["org"], "OK ", len(l), "links:", u)
                    for d in (discover(h, u) if s.get("discover", True) else []):
                        if d in s["urls"]: continue
                        try: l2 = extract_links(get_page(d, 1).text, d); tot.update(l2); print("    ->", len(l2), "links:", d)
                        except Exception as e: print("    -> FAIL", d, str(e)[:80])
                except Exception as e: print(s["org"], "FAIL", e)
            print(">>", s["org"], "TOTAL unique relevant links:", len(tot), "\n")
        return 0
    c = connect(); okc = 0
    for s in config.SOURCES:
        try: scan_source(c, s); okc += c.execute("SELECT fails=0 FROM health WHERE org=?", (s["org"],)).fetchone()[0]
        except Exception as e: log(c, "ERROR", f"{s['org']} crashed: {e}")
    enrich(c); send_pending(c); export(c); c.commit()
    if os.environ.get("HEALTHCHECK_URL"):
        try: requests.get(os.environ["HEALTHCHECK_URL"], timeout=10)
        except Exception: pass
    return 0 if okc else 1

if __name__ == "__main__": sys.exit(main())