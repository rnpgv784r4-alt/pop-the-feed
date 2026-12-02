#!/usr/bin/env python3
"""Pop The Feed - automatic health check. Runs on every upload (see .github/workflows/check.yml).
Plain-English report: each line says what was checked and why it matters.
Uses only Python's standard library (plus Node and, optionally, Playwright for the page test)."""
import json, os, re, subprocess, sys, tempfile, threading, http.server, functools

ROOT = os.path.dirname(os.path.abspath(__file__))
results = []  # (level, title, why)

def ok(t, why=""): results.append(("ok", t, why))
def warn(t, why=""): results.append(("warn", t, why))
def bad(t, why=""): results.append(("bad", t, why))

def read(p):
    with open(os.path.join(ROOT, p), encoding="utf-8", errors="replace") as f:
        return f.read()

# 1. Main files exist and the app isn't getting too heavy
for f in ("index.html", "admin.html"):
    if os.path.exists(os.path.join(ROOT, f)): ok(f"{f} is present")
    else: bad(f"{f} is missing", "The site would break or lose its admin page.")
if os.path.exists(os.path.join(ROOT, "index.html")):
    mb = os.path.getsize(os.path.join(ROOT, "index.html")) / 1e6
    if mb > 4: bad(f"index.html is {mb:.1f} MB", "Over 4 MB makes the app slow to open and uses lots of phone memory.")
    elif mb > 3: warn(f"index.html is {mb:.1f} MB", "Getting heavy. Big files load slowly and can make scrolling stutter on phones.")
    else: ok(f"index.html size is fine ({mb:.1f} MB)", "Smaller files open faster and use less phone memory.")

# 2. JavaScript has no typing mistakes (a single one can blank the whole page)
for f in ("index.html", "admin.html"):
    p = os.path.join(ROOT, f)
    if not os.path.exists(p): continue
    html = read(f)
    blocks = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, re.S | re.I)
    broken = 0
    for i, code in enumerate(blocks):
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as t:
            t.write(code); name = t.name
        r = subprocess.run(["node", "--check", name], capture_output=True, text=True)
        os.unlink(name)
        if r.returncode:
            broken += 1
            msg = next((l for l in r.stderr.splitlines() if "Error" in l), "unknown error")
            bad(f"{f}: script #{i+1} has a code error", f"{msg}. The page would likely show nothing or stop working.")
    if not broken: ok(f"{f}: all {len(blocks)} scripts are valid", "A single typo in the code can break the whole page.")

# 3. Secrets must never be uploaded
patterns = {
    "GitHub token": r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}",
    "Anthropic/OpenAI key": r"sk-(ant|proj)-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{40,}",
    "AWS key": r"AKIA[0-9A-Z]{16}",
    "Private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "Cloudflare token assignment": r"(?i)(GH_TOKEN|CF_API_TOKEN|SECRET)\s*[:=]\s*['\"][A-Za-z0-9_\-]{20,}['\"]",
}
found = []
skip_dirs = {".git", "node_modules", "s"}
for d, dirs, files in os.walk(ROOT):
    dirs[:] = [x for x in dirs if x not in skip_dirs]
    for fn in files:
        if not fn.lower().endswith((".html", ".js", ".py", ".json", ".yml", ".yaml", ".md", ".txt", ".env")): continue
        if fn == "check.py": continue
        p = os.path.join(d, fn)
        if os.path.getsize(p) > 6_000_000: continue
        txt = open(p, encoding="utf-8", errors="ignore").read()
        for label, rx in patterns.items():
            if re.search(rx, txt): found.append(f"{os.path.relpath(p, ROOT)} ({label})")
if found: bad("Possible secret key found in: " + ", ".join(found), "Anyone could read it on the public site. Remove it and replace the key.")
else: ok("No secret keys found in the files", "Keys uploaded to a public repo get stolen within minutes.")

# 4. Data files are valid
for f in ("stories.json", "config.json"):
    p = os.path.join(ROOT, f)
    if not os.path.exists(p): warn(f"{f} not found", "Expected for the live site.") if f == "stories.json" else bad(f"{f} not found", "The hourly update needs it.")
    else:
        try: json.load(open(p, encoding="utf-8")); ok(f"{f} is valid")
        except Exception as e: bad(f"{f} is broken", f"{e}. The feed would not load or update.")

# 5. Every picture/file the pages point to really exists, with exact capital letters
#    (GitHub's server treats bubbles.JPG and bubbles.jpg as different files; a phone shows blank art)
names = set(os.listdir(ROOT))
missing = set()
for f in ("index.html", "admin.html"):
    if not os.path.exists(os.path.join(ROOT, f)): continue
    html = re.sub(r"data:[^'\")]{200,}", "", read(f))
    html = re.sub(r"'/9j/[A-Za-z0-9+/=]{200,}'", "''", html)
    for m in re.findall(r"['\"(]([A-Za-z0-9_\-]+\.(?:jpg|JPG|jpeg|png|PNG|webp|mp4|json|css|ico|svg))['\"\)]", html):
        if m not in names: missing.add(m)
if missing: warn("Files the pages use are missing or have the wrong capital letters: " + ", ".join(sorted(missing)),
                "Pictures would show blank on the live site, even if they work on your computer.")
else: ok("All pictures and files the pages use are present", "Includes exact capital letters, which the live site cares about.")

# 6. Real browser test: open the page, make sure there are no errors and popping works
try:
    from playwright.sync_api import sync_playwright
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=ROOT)
    handler.log_message = lambda *a, **k: None
    class Q(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a, **k): pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=ROOT))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    with sync_playwright() as p:
        b = p.chromium.launch()
        for label, vp in (("phone", {"width": 390, "height": 844}), ("desktop", {"width": 1280, "height": 800})):
            pg = b.new_page(viewport=vp)
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(f"http://127.0.0.1:{port}") else r.fulfill(status=200, body="{}", content_type="application/json"))
            pg.goto(f"http://127.0.0.1:{port}/index.html"); pg.wait_for_timeout(2500)
            if errs: bad(f"Opening the app on {label} causes errors", "; ".join(errs[:2]))
            elif label == "desktop":
                ok("desktop: page opens with no errors", "Computers get a separate desktop page, so this checks that one loads.")
            else:
                try:
                    n0 = pg.evaluate("popped"); pg.evaluate("tapXY=null;pop(0)"); pg.wait_for_timeout(500)
                    n1 = pg.evaluate("popped")
                    if n1 > n0: ok(f"{label}: app opens and popping a bubble works", "This is the core of the app.")
                    else: bad(f"{label}: popping a bubble did not register", "The main feature is broken.")
                except Exception as e: bad(f"{label}: popping test failed", str(e)[:200])
            pg.close()
        b.close()
    srv.shutdown()
except ImportError:
    warn("Browser test skipped", "Playwright isn't installed here, so the page was not opened.")
except Exception as e:
    warn("Browser test could not finish", str(e)[:200])

# 7. Out-of-date pieces: GitHub action versions, Node/Python end-of-life, outside packages
#    Looks things up online when it can; otherwise uses the dates known when this file was written.
import datetime, glob, urllib.request
TODAY = datetime.date.today()
def fetch_json(url):
    h = {"User-Agent": "ptf-health-check", "Accept": "application/json"}
    if "api.github.com" in url and os.environ.get("GITHUB_TOKEN"):
        h["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=10) as r:
            return json.load(r)
    except Exception:
        return None

wf_text = {}
for p in sorted(glob.glob(os.path.join(ROOT, ".github", "workflows", "*.y*ml"))):
    wf_text[os.path.basename(p)] = open(p, encoding="utf-8").read()

# 7a. Action versions (e.g. actions/checkout@v4)
KNOWN_ACTIONS = {"actions/checkout": 5, "actions/setup-node": 5, "actions/setup-python": 6}  # fallback, Dec 2026
old_actions, looked_up = [], True
for wf, txt in wf_text.items():
    for name, ver in sorted(set(re.findall(r"uses:\s*([\w.-]+/[\w.-]+)@v(\d+)", txt))):
        latest = None
        d = fetch_json(f"https://api.github.com/repos/{name}/releases/latest")
        if d and re.match(r"v?(\d+)", str(d.get("tag_name", ""))):
            latest = int(re.match(r"v?(\d+)", d["tag_name"]).group(1))
        else:
            looked_up = False; latest = KNOWN_ACTIONS.get(name)
        if latest and int(ver) < latest:
            old_actions.append(f"{name}@v{ver} in {wf} (newest: v{latest})")
if old_actions:
    warn("Older GitHub action versions: " + "; ".join(old_actions),
         "Old versions keep working for a while, then GitHub turns them off and the hourly update or this check stops.")
else:
    ok("GitHub action versions are current" + ("" if looked_up else " (checked against saved list)"),
       "Old ones eventually get switched off by GitHub.")

# 7b. Node and Python end-of-life
EOL = {("nodejs", "18"): "2025-04-30", ("nodejs", "20"): "2026-04-30", ("nodejs", "22"): "2027-04-30",
       ("nodejs", "24"): "2028-04-30", ("python", "3.9"): "2025-10-31", ("python", "3.10"): "2026-10-31",
       ("python", "3.11"): "2027-10-31", ("python", "3.12"): "2028-10-31", ("python", "3.13"): "2029-10-31"}
def eol_date(prod, cycle):
    d = fetch_json(f"https://endoflife.date/api/{prod}/{cycle}.json")
    v = d.get("eol") if isinstance(d, dict) else None
    if isinstance(v, str):
        try: return datetime.date.fromisoformat(v)
        except ValueError: pass
    s = EOL.get((prod, cycle))
    return datetime.date.fromisoformat(s) if s else None
used = set()
for wf, txt in wf_text.items():
    for v in re.findall(r"node-version:\s*['\"]?(\d+)", txt): used.add(("nodejs", "Node", v, wf))
    for v in re.findall(r"python-version:\s*['\"]?(\d+\.\d+)", txt): used.add(("python", "Python", v, wf))
eol_bad, eol_soon, eol_ok = [], [], []
for prod, label, v, wf in sorted(used):
    d = eol_date(prod, v)
    if not d: eol_soon.append(f"{label} {v} in {wf} (support date unknown)"); continue
    if d <= TODAY: eol_bad.append(f"{label} {v} in {wf} (support ended {d:%b %Y})")
    elif (d - TODAY).days < 183: eol_soon.append(f"{label} {v} in {wf} (support ends {d:%b %Y})")
    else: eol_ok.append(f"{label} {v}")
if eol_bad: warn("Out of support: " + "; ".join(eol_bad), "No more security fixes. Move to a newer version soon.")
if eol_soon: warn("Support ending soon: " + "; ".join(eol_soon), "Plan to move to a newer version.")
if eol_ok and not eol_bad and not eol_soon:
    ok("Node and Python versions are still supported (" + ", ".join(eol_ok) + ")", "Old versions stop getting security fixes.")

# 7c. Outside packages: the hourly update should only use Python's built-in parts
extra = set()
for f in ("update_feed.py",):
    p = os.path.join(ROOT, f)
    if not os.path.exists(p): continue
    for m in re.findall(r"^\s*(?:import|from)\s+([\w.]+(?:\s*,\s*[\w.]+)*)", read(f), re.M):
        for name in re.split(r"\s*,\s*", m):
            top = name.split(".")[0].split(" ")[0]
            if top and top not in sys.stdlib_module_names: extra.add(top)
if extra:
    warn("update_feed.py uses outside packages: " + ", ".join(sorted(extra)),
         "The hourly update doesn't install them, so it may fail. Outside packages also need updating over time.")
else:
    ok("The hourly update uses no outside packages", "Nothing extra to install or keep up to date.")

# Report
icon = {"ok": "✅", "warn": "⚠️", "bad": "❌"}
lines = ["# Pop The Feed health check", ""]
for lvl, t, why in results:
    lines.append(f"{icon[lvl]} **{t}**" + (f" — {why}" if why else ""))
nb = sum(1 for r in results if r[0] == "bad"); nw = sum(1 for r in results if r[0] == "warn")
lines += ["", ("**Result: PROBLEMS FOUND** — " + str(nb) + " to fix." if nb else f"**Result: all clear**" + (f" ({nw} heads-up)." if nw else "."))]
report = "\n".join(lines)
print(report)
if os.environ.get("GITHUB_STEP_SUMMARY"):
    open(os.environ["GITHUB_STEP_SUMMARY"], "a").write(report + "\n")
sys.exit(1 if nb else 0)
