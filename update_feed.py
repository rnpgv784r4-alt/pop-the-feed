import os, json, re, html, urllib.request, urllib.error, urllib.parse, xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
import time, base64

# (name, home page, [feed addresses to try in order], category)
# Categories must be exactly: Art, Entertainment, Oddities, History, Science
SITES = [
 ("Boing Boing", "https://boingboing.net", ["https://boingboing.net/feed"], "Oddities"),
 ("Kottke", "https://kottke.org", ["https://feeds.kottke.org/main"], "Oddities"),
 ("Atlas Obscura", "https://www.atlasobscura.com", ["https://www.atlasobscura.com/feeds/latest"], "Oddities"),
 ("Good News Network", "https://www.goodnewsnetwork.org", ["https://www.goodnewsnetwork.org/feed/"], "Oddities"),
 ("Reader's Digest", "https://www.rd.com", ["https://www.rd.com/feed/"], "Oddities"),

 ("Louder Than War", "https://louderthanwar.com", ["https://louderthanwar.com/feed/"], "Entertainment"),
 ("Bandcamp Daily", "https://daily.bandcamp.com", ["https://daily.bandcamp.com/feed"], "Entertainment"),
 ("Dangerous Minds", "https://dangerousminds.net", ["https://dangerousminds.net/feed"], "Entertainment"),
 ("Pitchfork", "https://pitchfork.com", ["https://pitchfork.com/feed/feed-news/rss", "https://pitchfork.com/rss/news/feed/"], "Entertainment"),
 ("Post-Punk.com", "https://post-punk.com", ["https://post-punk.com/feed/"], "Entertainment"),
 ("Bloody Disgusting", "https://bloody-disgusting.com", ["https://bloody-disgusting.com/feed/"], "Entertainment"),
 ("Little White Lies", "https://www.lwlies.com", ["https://www.lwlies.com/feed/"], "Entertainment"),
 ("BrooklynVegan", "https://www.brooklynvegan.com", ["https://www.brooklynvegan.com/feed/"], "Entertainment"),

 ("Beautiful Bizarre Magazine", "https://beautifulbizarre.net", ["https://beautifulbizarre.net/feed/"], "Art"),
 ("StreetArtNews", "https://streetartnews.net", ["https://streetartnews.net/feed"], "Art"),
 ("GraffitiStreet", "https://graffitistreet.com", ["https://graffitistreet.com/feed/"], "Art"),
 ("Sour Harvest", "https://www.sourharvest.com", ["https://www.sourharvest.com/feed/"], "Art"),
 ("DailyArt Magazine", "https://www.dailyartmagazine.com", ["https://www.dailyartmagazine.com/feed/"], "Art"),
 ("Creative Boom", "https://www.creativeboom.com", ["https://www.creativeboom.com/feed/"], "Art"),
 ("Colossal", "https://www.thisiscolossal.com", ["https://www.thisiscolossal.com/feed/"], "Art"),
 ("Hyperallergic", "https://hyperallergic.com", ["https://hyperallergic.com/feed/"], "Art"),
 ("It's Nice That", "https://www.itsnicethat.com", ["https://www.itsnicethat.com/rss"], "Art"),

 ("Please Kill Me", "https://pleasekillme.com", ["https://pleasekillme.com/feed/"], "History"),
 ("The Public Domain Review", "https://publicdomainreview.org", ["https://publicdomainreview.org/rss.xml"], "History"),
 ("Open Culture", "https://www.openculture.com", ["https://www.openculture.com/feed"], "History"),
 ("Smithsonian History", "https://www.smithsonianmag.com/category/smartnews-history-archaeology/", ["https://www.smithsonianmag.com/rss/history/"], "History"),

 ("The Kid Should See This", "https://thekidshouldseethis.com", ["https://thekidshouldseethis.com/feed"], "Science"),
 ("Phys.org", "https://phys.org", ["https://phys.org/rss-feed/"], "Science"),
 ("Biographic", "https://biographic.com", ["https://biographic.com/feed/"], "Science"),
 ("Mongabay", "https://news.mongabay.com", ["https://news.mongabay.com/feed/"], "Science"),
 ("Smithsonian Ocean", "https://ocean.si.edu", ["https://ocean.si.edu/rss.xml"], "Science"),
 ("NASA Earth Observatory", "https://science.nasa.gov/earth/earth-observatory/",
   ["https://science.nasa.gov/earth/earth-observatory/feed/", "https://earthobservatory.nasa.gov/feeds/earth-observatory.rss"], "Science"),
 ("Audubon", "https://www.audubon.org/magazine", ["https://www.audubon.org/magazine/rss.xml", "https://www.audubon.org/rss.xml"], "Science"),
]
CATS = ["Art", "Entertainment", "Oddities", "History", "Science", "Games"]
FEED_CAP = PER_FEED = 25     # newest items read from each site or search
PER_CAT = 120     # stories kept per category (the page picks 7-8 per sheet, newest unread first)
GAMES_CAT = "Games"   # games never age out, are not limited per site, and are read in full (up to GAMES_MAX)
GAMES_MAX = 500
MAX_AGE_DAYS = 30  # stories older than this are dropped (undated ones are kept)
READER_BONUS = 96 * 3600  # a story with a Reader view counts as this much newer when ranking
SEARCH_MAX = 12   # at most this many 'Search:' topic stories per category (they never have Reader text), so real sites fill the rest
SEARCH_IDS = set()  # id() of every story that came from a Search: topic
TOPIC_KEEP = 2    # newest stories kept for each followed person/topic, on top of the per-category limit, so topics always have something to show
TOPIC_IDS = {}    # id() of a kept topic story -> the topic it came from (written to s/topics.json for the app)
TOPIC_NOISE = re.compile(r"\b(guitar|lessons?|tutorials?|chords?|tabs|how to play|beginners?|karaoke|reaction|net worth|betting|odds|fantasy|career statistics|video highlights)\b", re.I)

def _plain(t):
    import unicodedata
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()).strip()

def topic_ok(story, topic):
    """A story found by a followed-topic search must really be about it: the name is in the title or summary,
    it isn't a lesson/stats/betting page, and it isn't a pasted list of several headlines."""
    title = story[1] or ""
    if TOPIC_NOISE.search(title) or title.count(" | ") >= 2:
        return False
    name = _plain(topic)
    if not name:
        return True
    return re.search(r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])", _plain(title + " " + (story[2] or ""))) is not None

MAX_PER_SITE = 4  # first pass: at most this many per site (Reader stories get 3 extra), so one busy site can't take over
FIX_NAMES = {"Hi-Frctose Magazine": "Hi-Fructose Magazine"}   # typos in config.json names
FIX_QUERIES = {"athanasius kirche": "Athanasius Kircher", "harry partc": "Harry Partch", "michael chrichton": "Michael Crichton"}
NO_FALLBACK = ("reddit.com", "deviantart.com")   # Google News has nothing useful for these
DROP = {"Smithsonian Ocean"}   # sources that block our servers; skipped even if they are in config.json
TOPIC_DAYS = 30   # topic searches only look at stories from the last N days
A = "{http://www.w3.org/2005/Atom}"
MEDIA = "{http://search.yahoo.com/mrss/}"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}"
DC = "{http://purl.org/dc/elements/1.1/}"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36", "Accept": "application/rss+xml, application/xml, text/xml, */*"}
AD = re.compile(r"\b(sponsored|advertorial|paid (post|partnership|content|promotion)|partner content|in partnership with|presented by|brand(ed)? content|promoted (post|content)|affiliate (links?|commission)|promo code|coupon code|discount code|deal alert|best deals?|gift guide|giveaway)\b", re.I)
SALE = re.compile(r"\(reg\.?\s*\$|\bTL;?DR\b|\blifetime (subscription|access|license|plan|deal)|one-time (purchase|payment|fee)|stacksocial|\bsave \d+%|\d+% off (with|your|at|sitewide|everything|code|when)|\d+% discount|limited[- ]time (offer|deal|price)|\bon sale\b|for just \$|only \$\d|\$\d[\d,.]* (right now|today|for life|lifetime)|\bcheck out (this|these) deals?\b|\bdeals? (of the day|roundup)\b", re.I)
DEALURL = re.compile(r"/(deals?|sponsored|promo|partner)(/|$)|[?&]utm_(medium|source)=(affiliate|sponsor)", re.I)
def is_ad(title, raw, cats="", link=""):
    body = html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))[:700]
    if DEALURL.search(link or "") or re.search(r"\b(deals?|sponsored|promo(tion)?s?|shopping)\b", cats or "", re.I):
        return True
    return bool(AD.search(title + " " + body + " " + cats) or SALE.search(title + " " + body))
def norm(t):
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()[:60]
JUNK = re.compile(r"appeared first on|member|reader-supported|matter to you|support (independent|our)|subscribe|newsletter|sign up", re.I)
IMG_EXT = re.compile(r"\.(jpe?g|png|webp|gif)(\?|$)", re.I)

def clean(s, n=190):
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    s = re.sub(r"\s+", " ", s).strip()
    s = " ".join(p for p in re.split(r"(?<=[.!?])\s+", s) if not JUNK.search(p))
    if len(s) > n:
        s = s[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return s

def text(e, *names):
    for n in names:
        x = e.find(n)
        if x is not None and (x.text or "").strip():
            return x.text
    return ""

def _get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25).read(3000000)

RETRY_LEFT = 12        # second tries allowed in one run, so retries can't push the job past its time limit
TIMEOUT_RETRY_LEFT = 3 # of those, how many may follow a timeout (each can cost another 40 seconds)

def _busy(e):
    """How long to wait before a second try, or None if trying again won't help (403, 404 and the like)."""
    if isinstance(e, urllib.error.HTTPError):
        if e.code == 429 or 500 <= e.code < 600:
            try:
                wait = int((e.headers or {}).get("Retry-After") or 5)
            except (TypeError, ValueError):
                wait = 5
            return max(2, min(wait, 15))
        return None
    if isinstance(e, (TimeoutError, urllib.error.URLError, ConnectionError)):
        return 3
    return None

def get(url, limit=40):
    # A site that is busy (too many requests, a server error, a timeout) gets one second try after a short wait.
    global RETRY_LEFT, TIMEOUT_RETRY_LEFT
    try:
        return _get_once(url, limit)
    except Exception as e:
        wait = _busy(e)
        timed_out = isinstance(e, TimeoutError) or "timed out" in str(e).lower()
        if wait is None or RETRY_LEFT <= 0 or (timed_out and TIMEOUT_RETRY_LEFT <= 0):
            raise
        RETRY_LEFT -= 1
        if timed_out:
            TIMEOUT_RETRY_LEFT -= 1
        print("  busy, trying again in %ds:" % wait, url, e)
        time.sleep(wait)
        return _get_once(url, limit)

def _get_once(url, limit=40):
    # hard time limit per feed: a slow or stuck site is skipped instead of holding up the whole run
    import threading
    box = {}
    def run():
        try:
            box["d"] = _get(url)
        except Exception as e:
            box["e"] = e
    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(limit)
    if th.is_alive():
        raise TimeoutError("feed took longer than %ds" % limit)
    if "e" in box:
        raise box["e"]
    return box["d"]

def parse_date(s):
    s = (s or "").strip()
    if not s:
        return 0
    ts = 0
    try:
        ts = int(parsedate_to_datetime(s).timestamp())
    except Exception:
        try:
            ts = int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
        except Exception:
            return 0
    return min(ts, int(time.time()) + 3600)

def good_img(u):
    u = html.unescape((u or "").strip())
    if u.startswith("//"):
        u = "https:" + u
    if u.startswith("http://"):
        u = "https://" + u[7:]
    if not u.startswith("https://") or re.search(r"pixel|1x1|spacer|blank\.gif|/ads?/", u, re.I):
        return ""
    return u

BODY_JUNK = re.compile(r"appeared first on|read more|continue reading|subscribe|sign up for|newsletter|support (independent|our)|click here|follow us", re.I)
BODY_MAX = 4200   # characters of article text kept per story
BODY_IMGS = 5

HTML_LEAK = re.compile(r"srcset=|<source|</?picture|class=[\"']|data-[a-z-]+=[\"']|https?://\S+\s\d+w\b|^\s*[\w-]+=[\"']")
def bad_body(body):
    return any(k in ("p", "h") and HTML_LEAK.search(v or "") for k, v in (body or []) if isinstance(v, str))

def reader_body(raw, desc=""):
    """Reader view content, ONLY from the full text a publisher puts in its own feed (content:encoded).
    Returns [["p",text],["h",text],["i",url],...] (+ ["m",""] when cut short), or None when the feed only has an excerpt."""
    # a YouTube video in the article is kept (as its ID) so the Reader can play it in place
    raw = re.sub(r"(?is)<iframe\b[^>]*?(?:data-src|src)=[\"'][^\"']*?youtube(?:-nocookie)?\.com/embed/([A-Za-z0-9_-]{11})[^>]*>.*?</iframe>",
                 lambda m: "\n\x02" + m.group(1) + "\x02\n", raw or "")
    raw = re.sub(r"(?is)<(script|style|figcaption|iframe|noscript|aside|form)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?is)<!--.*?-->", " ", raw)
    raw = re.sub(r"(?is)</?(?:picture|source|svg|path|button|video|audio|track)\b[^<>]*>", " ", raw)
    raw = re.sub(r"<[^<>]*>", lambda m: re.sub(r"\s+", " ", m.group(0)), raw)   # tags split over lines must not leak
    if len(re.sub(r"<[^>]+>", "", raw)) < 700:
        return None
    raw = re.sub(r"(?is)<img\b[^>]*?(?:data-src|src)=[\"']([^\"']+)[\"'][^>]*>", lambda m: "\n\x00" + m.group(1) + "\x00\n", raw)
    raw = re.sub(r"(?is)<h[1-6][^>]*>(.*?)</h[1-6]>", lambda m: "\n\x01" + m.group(1) + "\n", raw)
    raw = re.sub(r"(?i)</(p|div|li|blockquote|ul|ol|figure|tr)>|<br\s*/?>", "\n", raw)
    out, chars, imgs, cut = [], 0, 0, False
    for line in raw.split("\n"):
        line = line.strip()
        if not line:
            continue
        if line.startswith("\x02"):
            vid = line.strip("\x02")
            if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) and sum(1 for b in out if b[0] == "v") < 2 and ["v", vid] not in out:
                out.append(["v", vid])
            continue
        if line.startswith("\x00"):
            u = good_img(line.strip("\x00"))
            if u and imgs < BODY_IMGS and out:
                out.append(["i", u])
                imgs += 1
            continue
        head = line.startswith("\x01")
        t = html.unescape(re.sub(r"<[^>]+>", " ", line.lstrip("\x01")))
        t = re.sub(r"\s+", " ", t).strip()
        if len(t) < (3 if head else 30) or BODY_JUNK.search(t) or HTML_LEAK.search(t):
            continue
        if chars + len(t) > BODY_MAX:
            room = BODY_MAX - chars
            if room > 160:
                t = t[:room].rsplit(" ", 1)[0].rstrip(",;:") + "\u2026"
                out.append(["p", t])
            cut = True
            break
        out.append(["h" if head else "p", t])
        chars += len(t)
    plain = html.unescape(re.sub(r"<[^>]+>", " ", raw))[-500:]
    preview = bool(re.search(r"(?i)read the (full )?(essay|story|article|piece)|continue reading|read the rest|read more", plain))
    texts = sum(len(v) for k, v in out if k in ("p", "h"))
    if texts < max(500, len(desc) * 2):
        return None
    while out and out[-1][0] == "i":
        out.pop()
    if cut or preview:
        out.append(["m", "preview" if preview else ""])
    return out

NPR_FAILS = {"page": 0, "text": 0}   # consecutive failed fetches this run; after 3 we stop using that source

def npr_text_url(link):
    m = re.search(r"npr\.org/\d{4}/\d{2}/\d{2}/([^/?#]+)", link or "")
    return "https://text.npr.org/" + m.group(1) if m else ""

def _npr_fetch(kind, url):
    """Fetch one page; counts consecutive failures per source so a blocked source is skipped for the rest of the run."""
    if NPR_FAILS[kind] >= 3:
        return None
    try:
        page = get(url, 15).decode("utf-8", "replace")
        NPR_FAILS[kind] = 0
        return page
    except Exception as e:
        NPR_FAILS[kind] += 1
        print("  npr", kind, "failed", url, e)
        return None

def npr_enrich(stories):
    """NPR feeds only carry a one-line summary. First try the article page itself (text AND inline pictures, in order);
    if NPR refuses that, fall back to text.npr.org (text only)."""
    for st in stories:
        if (len(st) > 7 and not bad_body(st[7])) or not npr_text_url(st[3]):
            continue
        body = None
        page = _npr_fetch("page", st[3].split("?")[0])
        if page:
            m = re.search(r'(?is)<div[^>]+id=["\']storytext["\'][^>]*>(.*)', page)
            if m:
                region = m.group(1)
                end = re.search(r"(?is)</article>|<div[^>]+class=[\"'][^\"']*(?:story-footer|storyfooter|share-tools|tags-container)", region)
                body = reader_body(region[:end.start()] if end else region[:250000], st[2])
        if not body:
            page = _npr_fetch("text", npr_text_url(st[3]))
            if page:
                m = re.search(r"(?is)<article\b.*?</article>", page) or re.search(r"(?is)<main\b.*?</main>", page) or re.search(r"(?is)<body\b.*?</body>", page)
                paras = re.findall(r"(?is)<p\b[^>]*>.*?</p>", m.group(0) if m else page)
                body = reader_body("\n".join(paras), st[2])
        if body:
            if len(st) > 7:
                st[7] = body
            else:
                st.append(body)

def find_image(it, raw):
    for tag in (MEDIA + "thumbnail", MEDIA + "content"):
        for e in it.iter(tag):
            u = e.get("url") or ""
            if u and (tag.endswith("thumbnail") or e.get("medium") == "image" or (e.get("type") or "").startswith("image") or IMG_EXT.search(u)):
                if good_img(u):
                    return good_img(u)
    for e in it.findall("enclosure"):
        if (e.get("type") or "").startswith("image") and good_img(e.get("url")):
            return good_img(e.get("url"))
    for m in re.finditer(r"<img[^>]+src=[\"']([^\"']+)", raw or "", re.I):
        if good_img(m.group(1)):
            return good_img(m.group(1))
    return ""

CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
def foreign(title):
    """Headlines in Chinese, Japanese or Korean (e.g. Eos posts translations of its stories) are skipped: the app is in English."""
    return len(CJK.findall(title or "")) >= 4

def parse_xml(name, data):
    root = ET.fromstring(data)
    out = []
    for it in root.findall(".//item") or root.findall(".//" + A + "entry"):
        title = clean(text(it, "title", A + "title"), 110)
        link = text(it, "link")
        if not link:
            l = it.find(A + "link")
            link = l.get("href") if l is not None else ""
        raw = text(it, "description", A + "summary", A + "content") + " " + text(it, CONTENT + "encoded")
        desc = clean(text(it, "description", A + "summary", A + "content"))
        ts = parse_date(text(it, "pubDate", "published", "updated", A + "published", A + "updated", DC + "date"))
        cats = " ".join((c.text or "") for c in it.findall("category")) + " " + " ".join((c.get("term") or "") for c in it.findall(A + "category"))
        if is_ad(title, raw, cats, link) or foreign(title):
            continue
        if title and link.strip().startswith("http"):
            story = [name, title, desc or "Tap the button below for the full story.", link.strip(), "", find_image(it, raw), ts]
            body = reader_body(text(it, CONTENT + "encoded") or text(it, A + "content"), desc)
            if body:
                story.append(body)
            out.append(story)
        if len(out) >= FEED_CAP:
            break
    return out

def loose(name, data):
    s = data.decode("utf-8", "ignore")
    out = []
    for blk in re.findall(r"<(?:item|entry)\b.*?</(?:item|entry)>", s, re.S | re.I):
        def f(tag):
            m = re.search(r"<%s\b[^>]*>(.*?)</%s>" % (tag, tag), blk, re.S | re.I)
            return re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1)) if m else ""
        title = clean(f("title"), 110)
        link = html.unescape(f("link").strip())
        if not link:
            m = re.search(r"<link[^>]+href=[\"']([^\"']+)", blk, re.I)
            link = html.unescape(m.group(1)) if m else ""
        desc = clean(f("description") or f("summary") or f("content"))
        ts = parse_date(html.unescape(f("pubDate") or f("published") or f("updated")))
        if is_ad(title, f("description") or f("summary") or f("content"), " ".join(re.findall(r"<category[^>]*>(.*?)</category>", blk, re.S | re.I)), link) or foreign(title):
            continue
        im = re.search(r"<media:(?:thumbnail|content)[^>]+url=[\"']([^\"']+)", blk, re.I) or re.search(r"<img[^>]+src=[\"']([^\"']+)", html.unescape(blk), re.I)
        if title and link.startswith("http"):
            out.append([name, title, desc or "Tap the button below for the full story.", link, "", good_img(im.group(1)) if im else "", ts])
        if len(out) >= FEED_CAP:
            break
    return out

def parse(name, data):
    starts = [i for i in (data.find(b"<?xml"), data.find(b"<rss"), data.find(b"<feed")) if i >= 0]
    if starts:
        data = data[min(starts):]
    ends = [data.rfind(t) + len(t) for t in (b"</rss>", b"</feed>") if data.rfind(t) >= 0]
    if ends:
        data = data[:max(ends)]
    try:
        got = parse_xml(name, data)
        if got:
            return got
    except Exception:
        pass
    return loose(name, data)

def reddit_feeds(*urls):
    """Feed addresses to try for a subreddit. Reddit often turns away servers on www.reddit.com but lets old.reddit.com through."""
    out = []
    for u in urls:
        m = re.match(r"https?://(?:www\.|old\.|new\.|m\.)?reddit\.com/r/([A-Za-z0-9_]+)", str(u or ""), re.I)
        if m:
            for f in ("https://old.reddit.com/r/%s/.rss" % m.group(1), "https://www.reddit.com/r/%s/.rss" % m.group(1)):
                if f not in out:
                    out.append(f)
    return out

def discover(home):
    page = get(home).decode("utf-8", "ignore")
    for m in re.finditer(r"<link[^>]+>", page, re.I):
        tag = m.group(0)
        if re.search(r"application/(rss|atom)\+xml", tag, re.I):
            h = re.search(r'href=["\']([^"\']+)', tag)
            if h:
                return [urllib.parse.urljoin(home, html.unescape(h.group(1)))]
    return []

PLAYLIST_RE = re.compile(r"youtube\.com/playlist\?[^\s]*?list=([A-Za-z0-9_-]{10,})", re.I)

def _walk(o, key):
    """Every dict under o that has the given key (YouTube's page data is deeply nested)."""
    if isinstance(o, dict):
        if key in o:
            yield o[key]
        for v in o.values():
            yield from _walk(v, key)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v, key)

def _pl_meta(data, meta):
    """Fill meta with the playlist's own title ("pt") and its channel ("by"), from whichever page layout YouTube sent."""
    def txt(o):
        if isinstance(o, str): return o
        if isinstance(o, dict):
            if "simpleText" in o: return o["simpleText"]
            if "runs" in o: return "".join(r.get("text", "") for r in o["runs"])
            if "content" in o and isinstance(o["content"], str): return o["content"]
        return ""
    for r in _walk(data, "playlistMetadataRenderer"):
        if isinstance(r, dict) and not meta.get("pt"): meta["pt"] = txt(r.get("title"))
    for r in _walk(data, "ownerText"):
        if r and not meta.get("by"): meta["by"] = txt(r)
    for h in _walk(data, "pageHeaderViewModel"):   # newer layout: the channel shows as "by <name>"
        for c in _walk(h, "content"):
            if isinstance(c, str) and c.startswith("by ") and not meta.get("by"): meta["by"] = c[3:].strip()
    for r in _walk(data, "shortBylineText"):        # last resort: the channel of most of its videos
        b = txt(r)
        if b: meta.setdefault("_bylines", []).append(b)

def yt_playlist(name, pid, cat):
    """A YouTube playlist: one story per video, in the playlist's own order, so the app can hand them out one at a time, in order."""
    vids, meta = [], {}
    def grab(data):
        try: _pl_meta(data, meta)
        except Exception: pass
        for r in _walk(data, "playlistVideoRenderer"):
            vid = r.get("videoId")
            t = "".join(x.get("text", "") for x in (r.get("title", {}) or {}).get("runs", []))
            if vid and t and not t.startswith("[") and vid not in [v[0] for v in vids]:
                vids.append((vid, t))
        for r in _walk(data, "lockupViewModel"):   # YouTube's newer page layout
            vid = r.get("contentId")
            t = (((r.get("metadata") or {}).get("lockupMetadataViewModel") or {}).get("title") or {}).get("content", "")
            if vid and t and len(vid) == 11 and not t.startswith("[") and vid not in [v[0] for v in vids]:
                vids.append((vid, t))
    try:
        req = urllib.request.Request("https://www.youtube.com/playlist?list=%s&hl=en" % pid,
                                     headers=dict(UA, **{"Cookie": "CONSENT=YES+1; SOCS=CAI", "Accept-Language": "en-US,en;q=0.9"}))
        page = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "ignore")
        m = re.search(r"ytInitialData\s*=\s*(\{.*?\});\s*</script>", page, re.S)
        if m:
            grab(json.loads(m.group(1)))
        print("  playlist page: %d chars, data %s, %d videos" % (len(page), "found" if m else "NOT found", len(vids)))
    except Exception as e:
        print("  playlist page failed", pid, e)
    if len(vids) < 2:
        # second route: YouTube's own data endpoint, which answers servers more often than the web page does
        try:
            body = json.dumps({"context": {"client": {"clientName": "WEB", "clientVersion": "2.20250101.00.00", "hl": "en", "gl": "US"}},
                               "browseId": "VL" + pid}).encode()
            req = urllib.request.Request("https://www.youtube.com/youtubei/v1/browse?prettyPrint=false", data=body,
                                         headers=dict(UA, **{"Content-Type": "application/json", "Cookie": "CONSENT=YES+1; SOCS=CAI", "Origin": "https://www.youtube.com"}))
            grab(json.loads(urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "ignore")))
            print("  playlist data endpoint: %d videos" % len(vids))
        except Exception as e:
            print("  playlist data endpoint failed", pid, e)
    if not vids:
        try:
            feed = urllib.request.urlopen(urllib.request.Request("https://www.youtube.com/feeds/videos.xml?playlist_id=" + pid, headers=UA), timeout=25).read().decode("utf-8", "ignore")
            ents = []
            for ent in re.findall(r"<entry>(.*?)</entry>", feed, re.S):
                v = re.search(r"<yt:videoId>([^<]+)", ent)
                t = re.search(r"<title>([^<]*)", ent)
                d = re.search(r"<published>([^<]+)", ent)
                if v and t:
                    ents.append((d.group(1) if d else "", v.group(1), html.unescape(t.group(1))))
            vids = [(v, t) for _, v, t in sorted(ents)]   # oldest first
            print("  playlist: used the 15-video feed for", pid)
        except Exception as e:
            print("  playlist feed failed", pid, e)
    if not meta.get("by") and meta.get("_bylines"):
        bl = meta["_bylines"]; meta["by"] = max(set(bl), key=bl.count)
    if not meta.get("by") or not meta.get("pt"):
        try:   # the small RSS feed names the playlist and its channel
            feed = urllib.request.urlopen(urllib.request.Request("https://www.youtube.com/feeds/videos.xml?playlist_id=" + pid, headers=UA), timeout=20).read().decode("utf-8", "ignore")
            top = feed.split("<entry>")[0]
            t = re.search(r"<title>([^<]*)", top); a = re.search(r"<author>\s*<name>([^<]*)", top)
            if t and not meta.get("pt"): meta["pt"] = html.unescape(t.group(1)).strip()
            if a and not meta.get("by"): meta["by"] = html.unescape(a.group(1)).strip()
        except Exception as e:
            print("  playlist name lookup failed", pid, e)
    info = {k: meta[k][:80] for k in ("pt", "by") if meta.get(k)}
    print("  playlist", pid, "title:", info.get("pt", "?"), "| by:", info.get("by", "?"))
    now = int(time.time())
    out = []
    for k, (vid, t) in enumerate(vids, 1):
        out.append([name, t, "Video %d of %d in %s." % (k, len(vids), name), "https://www.youtube.com/watch?v=" + vid, cat,
                    "https://i.ytimg.com/vi/%s/hqdefault.jpg" % vid, now - k, [], dict({"series": pid, "seq": k, "of": len(vids)}, **info)])
    return out

def pick(stories):
    """Keep the newest PER_CAT stories in each category, spread across sites."""
    seen, titles, uniq = set(), set(), []
    for s in stories:
        k = norm(s[1])
        if s[3] not in seen and k not in titles:
            seen.add(s[3])
            titles.add(k)
            uniq.append(s)
    # playlist videos are never cut by age or per-site limits: the app hands them out one at a time, in order
    ser = [s for s in uniq if len(s) > 8 and isinstance(s[8], dict) and s[8].get("series")]
    uniq = [s for s in uniq if not (len(s) > 8 and isinstance(s[8], dict) and s[8].get("series"))]
    final = []
    for cat in CATS:
        # stories with a Reader view (full text in the feed) come first, newest first within each group
        pool = sorted([s for s in uniq if s[4] == cat], key=lambda s: -(s[6] + (READER_BONUS if len(s) > 7 else 0)))
        chosen, count = [], {}
        cap = GAMES_MAX if cat == GAMES_CAT else PER_CAT
        per_site = 10**6 if cat == GAMES_CAT else MAX_PER_SITE
        nsearch = 0
        for s in pool:
            srch = id(s) in SEARCH_IDS
            if len(chosen) < cap and count.get(s[0], 0) < per_site + (3 if len(s) > 7 else 0) and not (srch and nsearch >= SEARCH_MAX):
                chosen.append(s)
                count[s[0]] = count.get(s[0], 0) + 1
                nsearch += srch
        # still room: more from real sites first, search topics only as a last resort
        for s in [x for x in pool if id(x) not in SEARCH_IDS] + [x for x in pool if id(x) in SEARCH_IDS]:
            if len(chosen) >= cap:
                break
            if s not in chosen:
                chosen.append(s)
        if cat != GAMES_CAT:   # topic lane: every followed topic keeps its newest few stories even when real sites fill the category
            per = {}
            for s in chosen:
                t = TOPIC_IDS.get(id(s))
                if t:
                    per[t] = per.get(t, 0) + 1
            for s in pool:
                t = TOPIC_IDS.get(id(s))
                if t and per.get(t, 0) < TOPIC_KEEP and s not in chosen:
                    chosen.append(s)
                    per[t] = per.get(t, 0) + 1
        chosen = [s for s in ser if s[4] == cat] + chosen
        final += sorted(chosen, key=lambda s: -s[6])
    return final

def _meta(page, prop):
    for p in (r'<meta[^>]+(?:property|name)=["\']%s["\'][^>]*content=["\']([^"\']*)' % re.escape(prop),
              r'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']%s["\']' % re.escape(prop)):
        m = re.search(p, page, re.I)
        if m:
            return html.unescape(m.group(1)).strip()
    return ""

def _embed(kind, ident):
    return "https://bandcamp.com/EmbeddedPlayer/%s=%s/size=large/bgcol=dfc6f1/linkcol=5b2d91/tracklist=false/artwork=small/transparent=true/" % (kind, ident)

def bc_player(page):
    """Official Bandcamp embed address, read from a page's own embed / page metadata."""
    m = re.search(r"EmbeddedPlayer/(?:v=\d+/)?(album|track)=(\d+)", page)
    if m:
        return _embed(m.group(1), m.group(2))
    m = re.search(r'bc-page-properties[^>]*content=["\']([^"\']+)', page, re.I)
    if m:
        try:
            p = json.loads(html.unescape(m.group(1)))
            kind = {"a": "album", "t": "track"}.get(p.get("item_type"))
            if kind and p.get("item_id"):
                return _embed(kind, p["item_id"])
        except Exception:
            pass
    return ""

def daily_music():
    """Bandcamp Daily's Album of the Day: artwork, title, blurb, artist links and the official embedded player."""
    base = "https://daily.bandcamp.com"
    try:
        url = ""
        try:   # newest first: the site's own feed carries publish dates, the listing page may keep an older pick on top
            feed = get(base + "/feed", 25).decode("utf-8", "ignore")
            best = None
            for it in re.findall(r"(?is)<item\b.*?</item>", feed):
                lk = re.search(r"(?is)<link>\s*(?:<!\[CDATA\[)?\s*(https?://[^<\s\]]+)", it)
                dt = re.search(r"(?is)<pubDate>(.*?)</pubDate>", it)
                if not lk or "/album-of-the-day/" not in lk.group(1) or not lk.group(1).split("?")[0].endswith("-review"):
                    continue
                ts = parse_date(dt.group(1).strip()) if dt else 0
                if best is None or (ts or 0) > best[0]:
                    best = (ts or 0, lk.group(1).split("?")[0])
            if best:
                url = best[1]
        except Exception as e:
            print("Daily music feed:", e)
        cands = [url] if url else []
        try:
            lst = get(base + "/album-of-the-day", 25).decode("utf-8", "ignore")
            for h in re.findall(r'href=["\']((?:https://daily\.bandcamp\.com)?/album-of-the-day/[^"\'#?]+-review)["\']', lst):
                u = urllib.parse.urljoin(base, h)
                if u not in cands:
                    cands.append(u)
        except Exception as e:
            print("Daily music listing:", e)
        if not cands:
            print("Daily music: no review link found")
            return None
        pages, dated = {}, []
        for u in cands[:5]:
            try:
                pg = get(u, 25).decode("utf-8", "ignore")
            except Exception:
                continue
            pages[u] = pg
            d = parse_date(_meta(pg, "article:published_time") or (re.search(r'"datePublished"\s*:\s*"([^"]+)"', pg) or [None, ""])[1] or (re.search(r'<time[^>]+datetime=["\']([^"\']+)', pg) or [None, ""])[1])
            print("  Daily candidate:", u, d)
            dated.append((d, u))
        dated.sort(key=lambda x: -x[0])
        url = dated[0][1] if dated else cands[0]
        if len(dated) > 1 and dated[0][0]:
            # No new review today? Rotate through the recent ones, one per day, until the next review is published.
            try:
                from zoneinfo import ZoneInfo
                tz = ZoneInfo("America/Chicago")
                age = (datetime.now(tz).date() - datetime.fromtimestamp(dated[0][0], tz).date()).days
            except Exception:
                age = 0
            if age >= 2:
                url = dated[(age - 1) % len(dated)][1]
                print("  Daily: newest review is %d days old, rotating to #%d" % (age, (age - 1) % len(dated) + 1))
        if url not in pages:
            pages[url] = get(url, 25).decode("utf-8", "ignore")
        page = pages[url]
        print("Daily music pick:", url)
    except Exception as e:
        print("Daily music failed:", e)
        return None
    main = _daily_build(page, url)
    if not main:
        return None
    # the other recent Album of the Day reviews, so the app can offer "next artist"
    more = []
    for d, u in dated:
        if u == url or u not in pages or len(more) >= 4:
            continue
        try:
            e = _daily_build(pages[u], u)
        except Exception as ex:
            print("  Daily extra failed:", u, ex)
            continue
        if e and e[8].get("album"):
            x = dict(e[8])
            x.update({"img": e[5], "url": e[3], "title": e[1]})
            more.append(x)
    main[8]["more"] = more
    print("Daily shuffle list:", 1 + len(more), "artists")
    return main


def _daily_build(page, url):
    title, img, blurb = _meta(page, "og:title"), _meta(page, "og:image"), _meta(page, "og:description")
    mm = re.match(r'^(.*?),\s*[\u201c"\u2018\'](.*?)[\u201d"\u2019\']\s*$', title)
    artist, album = (mm.group(1).strip(), mm.group(2).strip()) if mm else ("", title)
    links, seen = [], set()
    for href, txt in re.findall(r'<a\b[^>]*href=["\'](https?://[a-z0-9-]+\.bandcamp\.com[^"\']*)["\'][^>]*>(.*?)</a>', page, re.S | re.I):
        host = re.match(r"https?://([a-z0-9-]+)\.", href).group(1).lower()
        if host in ("daily", "www") or host in seen:
            continue
        seen.add(host)
        name = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(txt))).strip() or host
        links.append({"n": name + " on Bandcamp", "u": "https://%s.bandcamp.com/" % host, "host": host, "t": name.lower()})
    links.sort(key=lambda l: 0 if artist and l["t"] == artist.lower() else 1)
    links = links[:3]
    player = bc_player(page)
    tries = 0
    for l in links:
        if player or tries >= 4:
            break
        cands = re.findall(r'https?://%s\.bandcamp\.com/(?:album|track)/[A-Za-z0-9_-]+' % re.escape(l["host"]), page)[:1]
        try:
            if not cands:
                tries += 1
                music = get("https://%s.bandcamp.com/music" % l["host"], 25).decode("utf-8", "ignore")
                words = [w for w in re.findall(r"[a-z0-9]+", album.lower()) if len(w) > 2]
                hrefs = re.findall(r'href=["\'](/(?:album|track)/[A-Za-z0-9_-]+)', music)
                best = [h for h in hrefs if words and all(w in h.lower() for w in words[:2])] or hrefs[:1]
                cands = ["https://%s.bandcamp.com%s" % (l["host"], best[0])] if best else []
            if cands:
                tries += 1
                player = bc_player(get(cands[0], 25).decode("utf-8", "ignore"))
        except Exception as e:
            print("  Daily music: could not read", l["host"], e)
    for l in links:
        l.pop("host", None)
        l.pop("t", None)
    try:
        ts = int(time.mktime(time.strptime(_meta(page, "article:published_time")[:19], "%Y-%m-%dT%H:%M:%S")))
    except Exception:
        ts = int(time.time())
    print("Daily music:", artist or "?", "-", album or "?", "| player", "found" if player else "NOT found", "|", len(links), "artist links")
    return ["Bandcamp Daily", title or "Album of the Day", blurb, url, "DailyMusic", img, ts, [],
            {"artist": artist, "album": album, "blurb": blurb, "player": player, "links": links}]

def og_image(url):
    pats = (r'<meta[^>]+property=["\']og:image(?::secure_url)?["\'][^>]*content=["\']([^"\']+)',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*property=["\']og:image["\']',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]*content=["\']([^"\']+)')
    try:
        page = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=10).read(400000).decode("utf-8", "ignore")
        for p in pats:
            m = re.search(p, page, re.I)
            if m:
                return good_img(urllib.parse.urljoin(url, html.unescape(m.group(1))))
    except Exception:
        pass
    return ""

GN = re.compile(r"^https?://news\.google\.com/(?:rss/)?articles/([^?/#]+)")
def gn_id(url):
    m = GN.match(url or "")
    return m.group(1) if m else None

def gn_old(gid):
    """Older Google News links carry the real address inside the id itself."""
    try:
        b = base64.urlsafe_b64decode(gid + "=" * (-len(gid) % 4))
    except Exception:
        return ""
    if b.startswith(b"\x08\x13\x22"):
        b = b[3:]
    if b.endswith(b"\xd2\x01\x00"):
        b = b[:-3]
    if not b:
        return ""
    if b[0] >= 0x80 and len(b) > 1:
        n, start = (b[0] & 0x7F) | (b[1] << 7), 2
    else:
        n, start = b[0], 1
    u = b[start:start + n].decode("utf-8", "ignore")
    return u if u.startswith("http") else ""

def gn_parse_batch(text):
    parts = text.split("\n\n")
    data = json.loads(parts[1])[:-2]
    u = json.loads(data[0][2])[1]
    return u if isinstance(u, str) and u.startswith("http") else ""

def gn_new(gid):
    """Newer links need one question to Google's own page, which answers with the real address."""
    page = ""
    for base in ("https://news.google.com/rss/articles/", "https://news.google.com/articles/"):
        try:
            page = get(base + gid).decode("utf-8", "ignore")
        except Exception:
            continue
        if "data-n-a-sg" in page:
            break
    sg = re.search(r'data-n-a-sg="([^"]+)"', page)
    ts = re.search(r'data-n-a-ts="([^"]+)"', page)
    if not (sg and ts):
        return ""
    inner = ('["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,null,null,null,null,null,0,1],"X","X",1,[1,1,1],1,1,null,0,0,null,0],"%s",%s,"%s"]'
             % (gid, ts.group(1), sg.group(1)))
    body = ("f.req=" + urllib.parse.quote(json.dumps([[["Fbv4je", inner]]]))).encode()
    req = urllib.request.Request("https://news.google.com/_/DotsSplashUi/data/batchexecute", data=body,
                                 headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8", "User-Agent": UA["User-Agent"]})
    return gn_parse_batch(urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore"))

def gn_resolve(url):
    gid = gn_id(url)
    if not gid:
        return ""
    try:
        u = gn_old(gid) or gn_new(gid)
    except Exception as e:
        print("  could not resolve", url[:70], e)
        return ""
    return u if u and not gn_id(u) else ""

HOWTO = re.compile(r"how[\s-]to[\s-]play|\brules\b|how to win|game guide", re.I)

def game_link(url):
    """A 'how to play' page links to the game itself: find that link (Play / Play now / Play online buttons, or an embedded game)."""
    page = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=12).read(600000).decode("utf-8", "ignore")
    here = urllib.parse.urlparse(url).netloc.lower().replace("www.", "")
    best = None
    for href, txt in re.findall(r'<a\b[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', page, re.S | re.I):
        t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(txt))).strip().lower()
        u = urllib.parse.urljoin(url, html.unescape(href).strip())
        if not u.startswith("http") or u.split("?")[0].rstrip("/") == url.split("?")[0].rstrip("/"):
            continue
        if HOWTO.search(t) or HOWTO.search(u) or re.search(r"facebook|twitter|pinterest|instagram|youtube|mailto|/tag/|/category/", u, re.I):
            continue
        score = 0
        if re.match(r"^(play|start|launch)\b", t) or re.search(r"\bplay (now|online|free|it|here|the game|for free)\b|play .{0,40} on ", t):
            score += 10
        if re.search(r"/(play|game|games)/", u, re.I):
            score += 3
        if not score:
            continue
        if urllib.parse.urlparse(u).netloc.lower().replace("www.", "") != here:
            score += 2
        if best is None or score > best[0]:
            best = (score, u)
    if best:
        return best[1]
    m = re.search(r'<iframe[^>]+src=["\']([^"\']+)', page, re.I)
    if m and re.search(r"game|play|embed", m.group(1), re.I):
        return urllib.parse.urljoin(url, html.unescape(m.group(1)))
    return ""

def og_meta(url):
    """Picture and description from an article's own page."""
    img, desc = "", ""
    try:
        page = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=10).read(400000).decode("utf-8", "ignore")
    except Exception:
        return "", ""
    for p in (r'<meta[^>]+property=["\']og:image(?::secure_url)?["\'][^>]*content=["\']([^"\']+)',
              r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*property=["\']og:image["\']',
              r'<meta[^>]+name=["\']twitter:image["\'][^>]*content=["\']([^"\']+)'):
        m = re.search(p, page, re.I)
        if m:
            img = good_img(urllib.parse.urljoin(url, html.unescape(m.group(1))))
            if img:
                break
    for p in (r'<meta[^>]+property=["\']og:description["\'][^>]*content=["\']([^"\']+)',
              r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*property=["\']og:description["\']',
              r'<meta[^>]+name=["\']description["\'][^>]*content=["\']([^"\']+)'):
        m = re.search(p, page, re.I)
        if m:
            desc = clean(m.group(1))
            if desc:
                break
    return img, desc

def load_cfg():
    try:
        return json.load(open("config.json"))
    except Exception:
        return {}

def pin_story(url, cat):
    """Read a pinned article's own page and build a story from its title, summary and picture."""
    try:
        page = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=12).read(500000).decode("utf-8", "ignore")
    except Exception as e:
        print("  pin failed", url, e)
        return None
    def meta(*keys):
        for k in keys:
            for p in (r'<meta[^>]+(?:property|name)=["\']%s["\'][^>]*content=["\']([^"\']*)' % k,
                      r'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']%s["\']' % k):
                m = re.search(p, page, re.I)
                if m and m.group(1).strip():
                    return html.unescape(m.group(1)).strip()
        return ""
    t = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    title = clean(meta("og:title", "twitter:title") or (t.group(1) if t else ""), 110)
    if not title:
        return None
    desc = clean(meta("og:description", "description", "twitter:description")) or "Tap the button below for the full story."
    site = clean(meta("og:site_name"), 40) or urllib.parse.urlparse(url).netloc.replace("www.", "")
    im = meta("og:image", "twitter:image")
    img = good_img(urllib.parse.urljoin(url, im)) if im else ""
    return [site, title, desc, url, cat, img, int(time.time())]

SITE = "https://rnpgv784r4-alt.github.io/pop-the-feed/"

def share_id(url):
    """Short stable id for a story link. The app computes the same thing (FNV-1a 64 -> base36, 9 chars)."""
    h = 0xcbf29ce484222325
    for b in url.encode("utf-8"):
        h = ((h ^ b) * 0x100000001b3) & 0xffffffffffffffff
    n, out = h % (36 ** 9), ""
    while n:
        n, r = divmod(n, 36)
        out = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + out
    return out.rjust(9, "0")

# the page a shared Daily album link points at: it only exists so a text message can show the cover and title; it sends people straight into the Daily window in the app
PAGE_TPL = """<!doctype html><html lang="en"><head><meta charset="utf-8"><!--g:{{NOW}}--><!--v:5--><title>{{TITLE}}</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta property="og:type" content="music.album"><meta property="og:site_name" content="Pop The Feed">
<meta property="og:title" content="{{TITLE}}"><meta property="og:description" content="{{DESC}}">
<meta property="og:image" content="{{IMG}}"><meta property="og:url" content="{{URL}}">
<meta name="twitter:card" content="summary_large_image">
<meta http-equiv="refresh" content="0;url={{NEXT}}">
<style>html,body{margin:0;height:100%;background:#2a0a45;color:#d8c6f2;font:15px -apple-system,Helvetica,Arial,sans-serif}body{display:flex;align-items:center;justify-content:center}a{color:#fff}</style>
</head><body><script>location.replace({{NEXTJS}})</script><p>Opening Pop The Feed&hellip; <a href="{{NEXT}}">tap here if nothing happens</a></p></body></html>"""

def write_share_pages(stories):
    """One tiny page per story in s/: gives chat apps and social sites a title + picture, then opens the app on that story."""
    import html, re as _re
    from urllib.parse import quote
    os.makedirs("s", exist_ok=True)
    now, keep = int(time.time()), set()
    for st in stories:
        if st[4] == "DailyMusic" or not st[3]:
            continue
        sid = share_id(st[3])
        keep.add(sid + ".html")
        fn = os.path.join("s", sid + ".html")
        if os.path.exists(fn):
            try:
                if "<!--v:2-->" in open(fn, encoding="utf-8").read(400):
                    continue
            except Exception:
                continue
        title = st[1] or "Pop The Feed"
        desc = st[2] if st[2] and not st[2].startswith("Tap the button") else "Read this story on Pop The Feed."
        if st[0]:
            desc = "Source: " + st[0] + " \u2014 " + desc
        img = st[5] if st[5] and st[5].startswith("http") else SITE + "apple-touch-icon.PNG"
        e = lambda x: html.escape(x or "", quote=True)
        target = "../index.html?r=" + quote(st[3], safe="") + "&n=" + quote(st[0] or "", safe="") + "&t=" + quote(title[:160], safe="")
        page = ('<!doctype html><html><head><meta charset="utf-8"><!--g:%d--><!--v:2--><title>%s</title>'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                '<meta property="og:type" content="article"><meta property="og:site_name" content="Pop The Feed">'
                '<meta property="og:title" content="%s"><meta property="og:description" content="%s">'
                '<meta property="og:image" content="%s"><meta property="og:url" content="%s">'
                '<meta name="twitter:card" content="summary_large_image">'
                '<meta http-equiv="refresh" content="0;url=%s"></head><body>'
                '<script>location.replace(%s)</script><p><a href="%s">Open in Pop The Feed</a></p></body></html>'
                ) % (now, e(title), e(title), e(desc[:300]), e(img), e(SITE + "s/" + sid + ".html"), e(target), json.dumps(target), e(target))
        open(fn, "w", encoding="utf-8").write(page)
    # Daily music: one page per album (today's pick and the "next artist" ones). It gives the text message a cover + title, then opens the Daily window on that album.
    for st in stories:
        if st[4] != "DailyMusic":
            continue
        ex = st[8] if len(st) > 8 and isinstance(st[8], dict) else {}
        items = [{"album": ex.get("album") or st[1], "artist": ex.get("artist") or "", "blurb": ex.get("blurb") or st[2] or "", "player": ex.get("player") or "", "img": st[5], "links": ex.get("links") or [], "url": st[3]}]
        items += [m for m in (ex.get("more") or []) if isinstance(m, dict)]
        for pos, it in enumerate(items):
            pl = it.get("player") or ""
            if not pl.startswith("https://bandcamp.com/EmbeddedPlayer/"):
                continue
            did = share_id(pl)
            keep.add("d" + did + ".html")
            title = (it.get("album") or "Album of the Day") + ((" \u2014 " + it["artist"]) if it.get("artist") else "")
            desc = "Bandcamp Daily pick. " + (it.get("blurb") or "Press play on Pop The Feed.")
            img = it.get("img") if str(it.get("img") or "").startswith("http") else SITE + "apple-touch-icon.PNG"
            e = lambda x: html.escape(x or "", quote=True)
            target = "../index.html?d=" + did
            player = pl.replace("bgcol=ffffff", "bgcol=dfc6f1").replace("linkcol=0687f5", "linkcol=5b2d91")
            cover = ('<img id="dimg" src="%s" alt="" referrerpolicy="no-referrer">' % e(img)) if str(it.get("img") or "").startswith("http") else ""
            lks = ""
            for l in list(it.get("links") or []) + ([{"n": "Read the review", "u": it.get("url")}] if str(it.get("url") or "").startswith("http") else []):
                if isinstance(l, dict) and str(l.get("u") or "").startswith("http"):
                    lks += '<a href="%s" target="_blank" rel="noopener noreferrer">%s &#8250;</a>' % (e(l["u"]), e(l.get("n") or "Bandcamp"))
            ctr = ('<span id="dct">Artist %d of %d</span>' % (pos + 1, len(items))) if len(items) > 1 else ""
            page = PAGE_TPL
            for k, v in (("{{NOW}}", str(now)), ("{{TITLE}}", e(title)), ("{{DESC}}", e(desc[:300])), ("{{IMG}}", e(img)), ("{{URL}}", e(SITE + "s/d" + did + ".html")),
                         ("{{COVER}}", cover), ("{{ALBUM}}", e(it.get("album") or "Album of the Day")), ("{{ARTIST}}", ("by " + e(it["artist"])) if it.get("artist") else ""),
                         ("{{BLURB}}", e(it.get("blurb") or "")), ("{{PLAYER}}", e(player)), ("{{NEXT}}", e(target)), ("{{NEXTJS}}", json.dumps(target).replace("</", "<\\/")), ("{{CTR}}", ctr), ("{{LINKS}}", lks)):
                page = page.replace(k, v)
            open(os.path.join("s", "d" + did + ".html"), "w", encoding="utf-8").write(page)
    # drop pages of stories that left the feed more than 30 days ago
    for f in os.listdir("s"):
        if f in keep or not f.endswith(".html"):
            continue
        try:
            m = _re.search(r"<!--g:(\d+)-->", open(os.path.join("s", f), encoding="utf-8").read(600))
            if not m or now - int(m.group(1)) > 30 * 86400:
                os.remove(os.path.join("s", f))
        except Exception:
            pass
    print("share pages:", len(keep))

# ---- per-user feeds: each phone can add up to 3 categories and a few sources (saved in Firebase by the app) ----
USER_DB = "https://pop-the-feed-default-rtdb.firebaseio.com"
USER_CATS, USER_SITES, USER_PER_SITE, USER_MAX_USERS = 3, 8, 15, 60
USER_TOPICS, USER_PER_TOPIC = 6, 8
USER_PL_RE = re.compile(r"(?:youtube\.com|youtu\.be)/[^\s]*?[?&]list=([A-Za-z0-9_-]{10,})", re.I)   # also catches a video link that carries a playlist (watch?v=...&list=...)
USER_PLAYLIST_MAX = 50   # videos kept from each YouTube playlist a user adds
NATIVE_CATS = ["Art", "Entertainment", "Oddities", "History", "Science"]   # users can also add sources and topics to these (only they see them)
BASE_CATS = {"art", "entertainment", "oddities", "history", "science", "games"}

def _uname(n):
    return re.sub(r"[\"\\<>]", "", str(n or "")).strip()[:14]

def user_stories():
    """Reads every user's saved categories and sources and writes s/u-<id>.json with their stories."""
    global FEED_CAP
    try:
        users = json.loads(get(USER_DB + "/users.json").decode("utf-8", "ignore")) or {}
    except Exception as e:
        print("user feeds: could not read users:", e)
        return
    if not isinstance(users, dict):
        return
    # newest saves first, only the most recent USER_MAX_USERS (done here: Firebase needs an index for server-side sorting)
    users = dict(sorted(users.items(), key=lambda kv: -((kv[1].get("ts") if isinstance(kv[1], dict) and isinstance(kv[1].get("ts"), (int, float)) else 0)))[:USER_MAX_USERS])
    os.makedirs("s", exist_ok=True)
    n_users = 0
    for uid, u in users.items():
        if not re.fullmatch(r"[A-Za-z0-9]{12,40}", str(uid)) or not isinstance(u, dict):
            continue
        cats = []
        for c in (u.get("cats") or [])[:USER_CATS]:
            nm = _uname(c.get("n") if isinstance(c, dict) else "")
            if nm and nm.lower() not in BASE_CATS and nm.lower() not in [x.lower() for x in cats]:
                cats.append(nm)
        out = []
        for st in (u.get("sites") or [])[:USER_SITES]:
            if not isinstance(st, dict):
                continue
            url, cat = str(st.get("url") or ""), _uname(st.get("cat"))
            cat = next((c for c in cats + NATIVE_CATS if c.lower() == cat.lower()), None)
            if not cat or not re.match(r"https://[^\s]+$", url):
                continue
            name = _uname(st.get("name")) or urllib.parse.urlparse(url).netloc.replace("www.", "")
            pm = PLAYLIST_RE.search(url) or USER_PL_RE.search(url)
            if pm:
                # a YouTube playlist: its own videos, in the playlist's order (the app hands them out one at a time)
                try:
                    pl = yt_playlist(name, pm.group(1), cat)[:USER_PLAYLIST_MAX]
                except Exception as e:
                    pl = []
                    print("  user playlist failed", name, e)
                print("  user playlist", name, len(pl), "videos")
                out += pl
                continue
            FEED_CAP = USER_PER_SITE
            got = []
            for f in reddit_feeds(url):
                try:
                    got = parse(name, get(f))
                except Exception as e:
                    print("  user reddit feed failed", name, f, e)
                if got:
                    break
            try:
                if not got and re.search(r"(/feed|/rss|\.xml|\.rss|/atom)", url, re.I):
                    got = parse(name, get(url))
                if not got:
                    for f in discover(url):
                        got = parse(name, get(f))
                        if got:
                            break
            except Exception as e:
                print("  user site failed", name, e)
            if not got:
                try:
                    dom = urllib.parse.urlparse(url).netloc.lower().replace("www.", "")
                    got = parse(name, get("https://news.google.com/rss/search?q=" + urllib.parse.quote("site:%s when:30d" % dom) + "&hl=en-US&gl=US&ceid=US:en"))
                    for g in got:
                        g[0] = name
                except Exception as e:
                    print("  user site fallback failed", name, e)
            for g in got[:USER_PER_SITE]:
                g[4] = cat
                out.append(g)
        topic_out = []
        for tp in (u.get("topics") or [])[:USER_TOPICS]:
            if not isinstance(tp, dict):
                continue
            q, cat = re.sub(r'["\\<>]', "", str(tp.get("q") or "")).strip()[:40], _uname(tp.get("cat"))
            cat = next((c for c in cats + NATIVE_CATS if c.lower() == cat.lower()), None)
            if not q or not cat:
                continue
            FEED_CAP = USER_PER_TOPIC
            try:
                got = parse(q, get("https://news.google.com/rss/search?q=" + urllib.parse.quote('"%s" when:%dd' % (q, TOPIC_DAYS)) + "&hl=en-US&gl=US&ceid=US:en"))
            except Exception as e:
                print("  user topic failed", q, e)
                got = []
            for g in got[:USER_PER_TOPIC]:
                g[0] = "Search: " + q
                g[4] = cat
                topic_out.append(g)
        for g in topic_out:
            try:
                if gn_id(g[3]):
                    r = gn_resolve(g[3])
                    if r:
                        g[3] = r
                if not gn_id(g[3]) and not g[5]:
                    img, desc = og_meta(g[3])
                    g[5] = img
                    if desc and g[2].startswith("Tap the button"):
                        g[2] = desc
            except Exception:
                pass
        out += topic_out
        seen, uniq = set(), []
        for g in sorted(out, key=lambda x: -x[6]):
            if g[3] not in seen:
                seen.add(g[3])
                uniq.append(g)
        isser = lambda g: len(g) > 8 and isinstance(g[8], dict) and g[8].get("series")
        # playlist videos keep their order and are never cut; everything else is capped
        uniq = sorted([g for g in uniq if isser(g)], key=lambda g: (str(g[8]["series"]), g[8]["seq"])) + [g for g in uniq if not isser(g)][:90]
        try:
            json.dump(uniq, open(os.path.join("s", "u-%s.json" % uid), "w"), ensure_ascii=False)
            n_users += 1
            print("user", uid[:6], len(cats), "categories,", len(uniq), "stories")
        except Exception as e:
            print("user file failed", uid[:6], e)
    print("user feeds:", n_users, "users")

URL_TOPICS = []   # a web address typed into Topics: treated like a pinned article

def game_story(name, home):
    """A game site is the game: one card that opens the site itself (picture and blurb from its own page)."""
    st = pin_story(home, GAMES_CAT) if home else None
    if st:
        st[0], st[1] = name, name
        return st
    return [name, name, "Tap the button below to play.", home, GAMES_CAT, "", int(time.time())]

def main():
    cfg = load_cfg()
    sites = [(x["name"], x.get("home", ""), x.get("feeds", []), x["cat"]) for x in cfg["sites"] if x.get("cat") in CATS] if cfg.get("sites") else list(SITES)
    sites = [(FIX_NAMES.get(x[0], x[0]),) + tuple(x[1:]) for x in sites if x[0] not in DROP]
    seen_q = set()
    for t in cfg.get("topics", []):
        t = dict(t, q=FIX_QUERIES.get(t.get("q", "").strip().lower(), t.get("q", "")))
        k = (t.get("q", "").strip().lower(), t.get("cat"))
        if k in seen_q:
            continue
        seen_q.add(k)
        if t.get("q") and t.get("cat") in CATS and re.match(r"https?://", t["q"].strip()):
            URL_TOPICS.append((t["q"].strip(), t["cat"]))
        elif t.get("q") and t.get("cat") in CATS:
            sites.append(("Search: " + t["q"], "", ["https://news.google.com/rss/search?q=" + urllib.parse.quote('"%s" when:%dd' % (t["q"], TOPIC_DAYS)) + "&hl=en-US&gl=US&ceid=US:en"], t["cat"]))
    blocked = [b.strip().lower() for b in cfg.get("blocked", []) if b.strip()]
    stories = []
    global FEED_CAP
    for name, home, feeds, cat in sites:
        FEED_CAP = GAMES_MAX if cat == GAMES_CAT else PER_FEED
        got = []
        pm = PLAYLIST_RE.search(" ".join([str(home or "")] + [str(f) for f in (feeds or [])]))
        if pm:
            got = yt_playlist(name, pm.group(1), cat)
            print(name, len(got), "(YouTube playlist)")
            stories += got
            continue
        if cat == GAMES_CAT and not feeds and home:
            # no feed address given: the site itself is the game, so one card that opens it
            got = [game_story(name, home)]
            print(name, "1 (game page)")
            stories += got
            continue
        tries = list(feeds) + [f for f in reddit_feeds(home, *feeds) if f not in feeds]
        for url in tries:
            try:
                got = parse(name, get(url))
            except Exception as e:
                print("  try failed", name, url, e)
            if got:
                if url not in feeds:
                    print("  found feed for", name, url)
                break
        if not got and home:
            try:
                for url in discover(home):
                    got = parse(name, get(url))
                    if got:
                        print("  found feed for", name, url)
                        break
            except Exception as e:
                print("  discovery failed", name, e)
        if not got and home and not name.startswith("Search: ") and not any(d in home for d in NO_FALLBACK):
            # The site blocks our servers (or has no feed we can read): ask Google News for its latest stories instead
            try:
                dom = urllib.parse.urlparse(home).netloc.lower().replace("www.", "")
                q = "site:%s when:%dd" % (dom, TOPIC_DAYS)
                got = parse(name, get("https://news.google.com/rss/search?q=" + urllib.parse.quote(q) + "&hl=en-US&gl=US&ceid=US:en"))
                first = re.sub(r"[^a-z0-9 ]", "", name.lower()).split()[:1]
                for g in got:
                    m = re.match(r"^(.*\S)\s+[-\u2013\u2014]\s+([^-\u2013\u2014]{2,40})$", g[1])
                    if m and first and first[0] in m.group(2).lower():
                        g[1] = m.group(1)
                    g[0] = name
                if got:
                    print("  used Google News for", name)
            except Exception as e:
                print("  Google News fallback failed", name, e)
        if got and "npr.org" in (home or "") + " ".join(feeds):
            npr_enrich(got)
        print(name, ("%d (%d with Reader text)" % (len(got), sum(1 for g in got if len(g) > 7))) if got else "SKIPPED")
        for s in got:
            s[4] = cat
            if name.startswith("Search: "):
                SEARCH_IDS.add(id(s))
                # Google News titles end with " - Publisher": show the publisher as the source
                m = re.match(r"^(.*\S)\s+[-\u2013\u2014]\s+([^-\u2013\u2014]{2,40})$", s[1])
                if m:
                    s[1], s[0] = m.group(1), m.group(2).strip()
                    if s[2].startswith(s[1]):
                        s[2] = "Tap the button below for the full story."
        if name.startswith("Search: "):
            tq = name[len("Search: "):]
            got = [g for g in got if topic_ok(g, tq)]
            for g in got:
                TOPIC_IDS[id(g)] = tq
        if name.lower().startswith("deviantart"):
            # tag feeds are full of auctions, adoptables, commissions and mature posts: keep plain artwork only
            bad = re.compile(r"auction|adoptable|\badopt\b|commission|paypal|\bsb:|\bbids?\b|autobuy|nsfw|nude|18\+|mature|for sale|\bytp\b|\bpoints?\b|ko-?fi|patreon", re.I)
            got = [g for g in got if not bad.search(g[1] + " " + g[2])]
        stories += got
    stories = [s for s in stories if not any(b in s[3].lower() or b in s[1].lower() for b in blocked)]
    cutoff = int(time.time()) - MAX_AGE_DAYS * 86400
    stories = [s for s in stories if s[6] == 0 or s[6] >= cutoff or s[4] == GAMES_CAT]
    pins = [pin_story(p["url"], p["cat"]) for p in cfg.get("pins", []) if p.get("url") and p.get("cat") in CATS] + [pin_story(u, c) for u, c in URL_TOPICS]
    stories = [p for p in pins if p] + stories
    final = pick(stories)
    dm = daily_music()
    if dm:
        final.append(dm)
    # Topic stories come as Google News redirects: find the real article address so we can read its picture
    cand = [s for s in final if gn_id(s[3])][:200]
    with ThreadPoolExecutor(4) as ex:
        resolved = list(ex.map(lambda s: gn_resolve(s[3]), cand))
    ok = 0
    for s, u in zip(cand, resolved):
        if u:
            s[3] = u
            ok += 1
    print("resolved", ok, "of", len(cand), "Google News links")
    final = [s for s in final if not (DEALURL.search(s[3]) or any(b in s[3].lower() for b in blocked))]
    need = [s for s in final if not gn_id(s[3]) and (not s[5] or s[2].startswith("Tap the button"))]
    with ThreadPoolExecutor(8) as ex:
        for s, (img, desc) in zip(need, ex.map(lambda s: og_meta(s[3]), need)):
            if not s[5]:
                s[5] = img
            if desc and s[2].startswith("Tap the button"):
                s[2] = desc
    for c in CATS:
        mine = [s for s in final if s[4] == c]
        print(c, len(mine), "stories,", sum(1 for s in mine if s[5]), "with pictures,", sum(1 for s in mine if len(s) > 7), "with Reader view")
    if len(final) >= 20:
        json.dump(final, open("stories.json", "w"), ensure_ascii=False, indent=1)
        print("wrote", len(final))
        try:   # which stories came from a followed person/topic (the app uses this for its "wildcard" slots)
            json.dump({x[3]: TOPIC_IDS[id(x)] for x in final if id(x) in TOPIC_IDS}, open(os.path.join("s", "topics.json"), "w"), ensure_ascii=False)
            print("topic stories:", sum(1 for x in final if id(x) in TOPIC_IDS))
        except Exception as ex:
            print("topic list failed:", ex)
        try:
            write_share_pages(final)
        except Exception as ex:
            print("share pages failed:", ex)
    else:
        print("too few stories; keeping old file")
    try:
        user_stories()
    except Exception as ex:
        print("user feeds failed:", ex)

if __name__ == "__main__":
    main()
