"""Storage, matching, scan scheduling and alert decisions."""
import json
import re
import sqlite3
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

import notify
import web
from sources import SOURCES, norm_city

STAGES = ("interested", "responded", "viewing", "hidden")
KINDS = ("room", "studio", "apartment", "house")
INTERIORS = ("shell", "upholstered", "furnished")
FIELDS = ("url", "title", "city", "price", "price_note", "area", "bedrooms", "kind", "interior",
          "available", "image", "posted_days")
BLOCK_PAUSE = 6 * 3600
CONTACTS_PER_CHECK = 30  # home pages opened per site after each check, to look up contact details
CONTACT_DAYS = 30  # look again after this long
DEEP_EVERY = 4 * 3600
STALE_DAYS = 3  # a listing the site itself dates older than this is not announced as new

LETTER = """Beste verhuurder,

Met veel interesse zag ik uw woning {adres} in {plaats} ({prijs} per maand) op {site}.

Ik ben [naam], [leeftijd] jaar, en werk als [beroep] bij [werkgever]. Mijn bruto maandinkomen is [bedrag]. \
Ik zoek een woning voor [aantal] persoon/personen, per [datum]. Ik rook niet en heb geen huisdieren.

Inkomensgegevens en een verhuurdersverklaring kan ik direct toesturen. Ik kom graag langs voor een bezichtiging \
en ben flexibel in tijd.

Met vriendelijke groet,
[naam]
[telefoonnummer]"""

LETTER_EN = """Dear landlord,

I was very interested to see your home {address} in {city} ({rent} per month) on {site}.

I am [name], [age] years old, and I work as [job] at [employer]. My gross monthly income is [amount]. \
I am looking for a home for [number] person/people, from [date]. I do not smoke and have no pets.

I can send proof of income and a landlord reference right away. I would love to come for a viewing \
and am flexible about the time.

Kind regards,
[name]
[phone number]"""

DEFAULTS = {"interval": 10, "desktop": True, "ntfy": False, "ntfy_topic": "", "letter": LETTER, "letter_en": LETTER_EN, "disabled": [],
            "lang": "en", "hidden": []}  # hidden sites are still checked, but not shown and not announced


def matches(l, s):
    """Does listing l fit search s? Missing details pass only when s['unknown'] is on."""
    if l["kind"] == "skip" or norm_city(l["city"]) not in {norm_city(c) for c in s["cities"]}:
        return False
    unknown = s.get("unknown", True)

    def ok(value, test):
        return unknown if value is None else test(value)

    if s.get("min_price") and not ok(l["price"], lambda v: v >= s["min_price"]):
        return False
    if s.get("max_price") and not ok(l["price"], lambda v: v <= s["max_price"]):
        return False
    if s.get("min_area") and not ok(l["area"], lambda v: v >= s["min_area"]):
        return False
    if s.get("min_bedrooms"):
        if l["kind"] in ("room", "studio") or not ok(l["bedrooms"], lambda v: v >= s["min_bedrooms"]):
            return False
    if s.get("kinds") and not ok(l["kind"], lambda v: v in s["kinds"]):
        return False
    if s.get("interiors") and not ok(l["interior"], lambda v: v in s["interiors"]):
        return False
    return True


def clean_search(s, i):
    def n(key, top):
        v = s.get(key)
        return min(max(int(v), 0), top) or None if v not in (None, "") else None
    cities = list(dict.fromkeys(str(c).strip()[:60] for c in s.get("cities", []) if norm_city(str(c))))[:10]
    if not cities:
        raise ValueError("Add at least one city.")
    out = dict(id=int(s.get("id") or time.time() * 1000 + i), name=str(s.get("name") or "").strip()[:60] or ", ".join(cities)[:60],
               cities=cities, min_price=n("min_price", 20000), max_price=n("max_price", 20000),
               min_area=n("min_area", 1000), min_bedrooms=n("min_bedrooms", 10),
               kinds=[k for k in s.get("kinds", []) if k in KINDS],
               interiors=[k for k in s.get("interiors", []) if k in INTERIORS],
               unknown=bool(s.get("unknown", True)), active=bool(s.get("active", True)))
    if out["min_price"] and out["max_price"] and out["min_price"] > out["max_price"]:
        raise ValueError("The minimum rent is higher than the maximum.")
    return out


def dup_key(l):
    """Same street + house number + city means the same home on two sites."""
    if not re.search(r"[a-z]\D*\d", l["title"].lower()):
        return None
    return re.sub(r"[^a-z0-9]", "", l["title"].lower()) + "|" + norm_city(l["city"])


class Core:
    def __init__(self, path, client=None, sources=SOURCES, notifier=notify):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.client, self.sources, self.notifier = client or web.Client(), sources, notifier
        self.wake, self.scanning, self.next_scan = threading.Event(), False, 0
        with self.lock, self.db:
            self.db.executescript("""
            create table if not exists listings(id text primary key, source text, url text, title text, city text,
              price int, price_note text, area int, bedrooms int, kind text, interior text, available text,
              image text, posted_days int, dkey text, first_seen real, last_seen real, fresh int);
            create table if not exists marks(id text primary key, stage text, note text default '', at real);
            create table if not exists targets(id text primary key, seq int, deep_at real);
            create table if not exists contacts(url text primary key, data text, at real);
            create table if not exists kv(k text primary key, v text);""")
            # Homes saved by the first version have photo links to a server that no longer exists.
            self.db.execute("update listings set image='https://ikwilhuren.nu' || replace(substr(image, "
                            "instr(image, '/media/')), '768x510', '576x383') "
                            "where source='ikwilhuren' and image like 'https://_.static.nbo.nl/media/%'")
        self.status = self.get("status", {})

    def get(self, k, default):
        with self.lock:
            r = self.db.execute("select v from kv where k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else default

    def put(self, k, v):
        with self.lock, self.db:
            self.db.execute("insert or replace into kv values(?,?)", (k, json.dumps(v)))

    @property
    def settings(self):
        saved = self.get("settings", {})
        if "letter_en" not in saved and saved.get("letter", LETTER) != LETTER:
            saved["letter_en"] = saved["letter"]  # written before there was a letter per language: keep it in both
        return {**DEFAULTS, **saved}

    def save_settings(self, s):
        cur = self.settings
        topic = str(s.get("ntfy_topic", cur["ntfy_topic"])).strip()
        if topic and not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", topic):
            raise ValueError("The phone topic needs 8 to 64 letters, digits, - or _.")
        if s.get("ntfy", cur["ntfy"]) and not topic:
            raise ValueError("Phone alerts need a topic.")
        if s.get("lang", cur["lang"]) not in ("en", "nl"):
            raise ValueError("Unknown language.")
        self.put("settings", dict(interval=min(max(int(s.get("interval", cur["interval"])), 5), 240),
            desktop=bool(s.get("desktop", cur["desktop"])), ntfy=bool(s.get("ntfy", cur["ntfy"])), ntfy_topic=topic,
            lang=s.get("lang", cur["lang"]), letter=str(s.get("letter", cur["letter"]))[:8000],
            letter_en=str(s.get("letter_en", cur["letter_en"]))[:8000],
            disabled=[x.id for x in self.sources if x.id in s.get("disabled", cur["disabled"])],
            hidden=[x.id for x in self.sources if x.id in s.get("hidden", cur["hidden"])]))

    def save_searches(self, raw):
        clean = [clean_search(s, i) for i, s in enumerate(raw[:8])]
        before = {norm_city(c) for s in self.get("searches", []) if s["active"] for c in s["cities"]}
        self.put("searches", clean)
        if {norm_city(c) for s in clean if s["active"] for c in s["cities"]} - before:
            self.wake.set()
        return clean

    def mark(self, id, stage, note):
        if stage not in STAGES + ("",):
            raise ValueError("Unknown stage.")
        with self.lock, self.db:
            if not self.db.execute("select 1 from listings where id=?", (id,)).fetchone():
                raise ValueError("That listing no longer exists.")
            if stage or note:
                self.db.execute("insert or replace into marks values(?,?,?,?)", (id, stage, str(note)[:2000], time.time()))
            else:
                self.db.execute("delete from marks where id=?", (id,))

    # ---- scanning

    def store(self, src, items, baseline, max_seq):
        """Upsert listings; return the ones that are really new."""
        now, new, hidden = time.time(), [], self.settings["hidden"]
        with self.lock, self.db:
            for x in items:
                l = {f: x.get(f) for f in FIELDS}
                for f in ("title", "city", "available"):
                    l[f] = (l[f] or "").strip() or None
                if not l["title"] or not l["city"] or l["kind"] == "skip" or not str(l["url"]).startswith("https://"):
                    continue
                if not str(l["image"]).startswith("https://"):
                    l["image"] = None
                id = f"{src.id}:{x['key']}"
                known = self.db.execute("select 1 from listings where id=?", (id,)).fetchone()
                if known:
                    self.db.execute(f"update listings set {','.join(f + '=?' for f in FIELDS)}, last_seen=? where id=?",
                                    [l[f] for f in FIELDS] + [now, id])
                    continue
                dkey = dup_key(l)
                twins = self.db.execute("select source from listings where dkey=? and source<>?", (dkey, src.id)) if dkey else []
                twin = any(t["source"] not in hidden for t in twins)  # a home only seen on a hidden site is still news
                fresh = not (baseline or (l["posted_days"] or 0) > STALE_DAYS or
                             (x.get("seq") and max_seq and x["seq"] <= max_seq))
                self.db.execute(f"insert into listings(id,source,{','.join(FIELDS)},dkey,first_seen,last_seen,fresh) "
                                f"values({','.join('?' * (len(FIELDS) + 6))})",
                                [id, src.id] + [l[f] for f in FIELDS] + [dkey, now, now, int(fresh)])
                if fresh and not twin:
                    new.append({**l, "id": id, "source": src.id})
        return new

    def scan_target(self, src, city):
        tid = src.id if city is None else f"{src.id}:{norm_city(city)}"
        with self.lock:
            t = self.db.execute("select * from targets where id=?", (tid,)).fetchone()
        now = time.time()
        deep = t is None or (src.redeep and now - (t["deep_at"] or 0) > DEEP_EVERY)
        items, seen = [], set()
        for i, url in enumerate(src.urls(city, src.deep if deep else src.pages)):
            try:
                body, final = self.client.get(url)
            except web.NotFound:
                if src.national and i == 0:
                    raise ValueError("the listings page has moved") from None
                continue  # city or page number unknown to this site
            if not src.landed(url, final):
                continue
            page = [x for x in src.parse(body, final) if x["key"] not in seen]
            seen |= {x["key"] for x in page}
            items += page
        if src.national and not items:
            raise ValueError("no listings found on the page; the site layout probably changed")
        new = self.store(src, items, t is None, t["seq"] if t else None)
        top = max([x["seq"] for x in items if x.get("seq")] + [t["seq"] or 0 if t else 0])
        with self.lock, self.db:
            self.db.execute("insert or replace into targets values(?,?,?)", (tid, top, now if deep else t["deep_at"]))
        return items, new

    def scan_source(self, src, cities):
        st = dict(self.status.get(src.id, {}))
        if st.get("pause_until", 0) > time.time():
            return []
        found, new, errors = 0, [], []
        for city in [None] if src.national else cities:
            try:
                items, fresh = self.scan_target(src, city)
                new += fresh
                found += sum(1 for x in items if norm_city(x["city"]) in {norm_city(c) for c in cities})
            except web.Blocked as e:
                errors.append(str(e))
                st["pause_until"] = time.time() + BLOCK_PAUSE
                break
            except Exception as e:  # one broken site must never stop the others
                traceback.print_exc()
                errors.append(f"{type(e).__name__}: {e}"[:200])
        if not errors:
            st = {"ok_at": time.time(), "found": found, "ever": st.get("ever", 0) or found}
        else:
            st["found"] = found
        st["error"] = "; ".join(dict.fromkeys(errors)) or None
        with self.lock:
            self.status[src.id] = st
        return new

    def scan(self):
        searches = [s for s in self.get("searches", []) if s["active"]]
        cities = list({norm_city(c): c for s in searches for c in s["cities"]}.values())
        if not cities:
            return []
        self.scanning = True
        try:
            conf = self.settings
            on = [s for s in self.sources if s.id not in conf["disabled"]]
            with ThreadPoolExecutor(max(len(on), 1)) as pool:
                new = [l for batch in pool.map(lambda s: self.scan_source(s, cities), on) for l in batch]
            self.put("status", self.status)
            self.put("scanned_at", time.time())
            with self.lock, self.db:
                self.db.execute("delete from listings where last_seen<? and id not in (select id from marks)",
                                (time.time() - 60 * 86400,))
                self.db.execute("delete from contacts where at<?", (time.time() - 90 * 86400,))
            seen, hits, hidden = set(), [], self.settings["hidden"]
            for l in new:
                if l["source"] in hidden:
                    continue
                key = dup_key(l) or l["id"]
                if key not in seen and any(matches(l, s) for s in searches):
                    seen.add(key)
                    hits.append(l)
            if hits:
                self.fill_contacts([l for l in hits if len(hits) <= 3])  # so the alert can say whom to call
                for l in hits:
                    l["contact"] = self.contact(l)
                self.put("alert_error", self.notifier.send(conf, hits, {s.id: s.name for s in self.sources}))
            return hits
        finally:
            self.scanning = False

    # ---- contact details

    def src(self, id):
        return next((s for s in self.sources if s.id == id), None)

    def contact(self, l, cache=None):
        """How to respond to a home: the site's way, plus phone and email where the site lists them openly."""
        src = self.src(l["source"])
        if not src:
            return None
        key = l["id"].split(":", 1)[1]
        page = src.contact_url(key, l["url"])
        if cache is None:
            with self.lock:
                cache = {r[0]: r[1] for r in self.db.execute("select url, data from contacts where url=?", (page,))}
        return {"how": src.how, "reply": src.reply_url(key, l["url"]), **json.loads(cache.get(page) or "{}")}

    def fill_contacts(self, rows, stop=lambda: False):
        """Open the pages that list contact details, for homes where we do not have them yet."""
        since, todo, off = time.time() - CONTACT_DAYS * 86400, {}, self.settings["disabled"]
        with self.lock:
            have = {r[0] for r in self.db.execute("select url from contacts where at>?", (since,))}
        for l in rows:
            src = self.src(l["source"])
            page = src and src.id not in off and src.contact_url(l["id"].split(":", 1)[1], l["url"])
            if page and page not in have and self.status.get(src.id, {}).get("pause_until", 0) < time.time():
                todo.setdefault(src, {})[page] = None  # a dict keeps the order and drops doubles

        def fill(src):
            for page in list(todo[src])[:CONTACTS_PER_CHECK]:
                if stop():
                    return
                try:
                    data = src.parse_contact(self.client.get(page)[0])
                except web.NotFound:
                    data = {}  # the home is gone
                except web.Blocked as e:
                    with self.lock:
                        self.status[src.id] = {**self.status.get(src.id, {}), "error": str(e), "pause_until": time.time() + BLOCK_PAUSE}
                    return
                except Exception:
                    traceback.print_exc()
                    return  # try again after the next check
                with self.lock, self.db:
                    self.db.execute("insert or replace into contacts values(?,?,?)",
                                    (page, json.dumps({k: v for k, v in data.items() if v}), time.time()))
        if todo:
            with ThreadPoolExecutor(len(todo)) as pool:
                list(pool.map(fill, todo))

    def run(self):
        while True:
            self.wake.clear()
            try:
                self.scan()
            except Exception:
                traceback.print_exc()
            self.next_scan = time.time() + self.settings["interval"] * 60
            try:
                self.fill_contacts(self.state()["listings"], self.wake.is_set)
            except Exception:
                traceback.print_exc()
            self.wake.wait(max(0, self.next_scan - time.time()))

    # ---- what the page shows

    def state(self):
        searches = self.get("searches", [])
        active = [s for s in searches if s["active"]]
        with self.lock:
            rows = [dict(r) for r in self.db.execute(
                "select l.*, m.stage, m.note from listings l left join marks m on m.id=l.id order by first_seen desc, "
                "coalesce(posted_days, 0), l.rowid")]
            cache = {r[0]: r[1] for r in self.db.execute("select url, data from contacts")}
        known = {}  # matching homes per site, hidden sites included
        out, by_key, hidden = [], {}, self.settings["hidden"]
        for r in rows:
            r["searches"] = [s["name"] for s in active if matches(r, s)]
            if r["searches"]:
                known[r["source"]] = known.get(r["source"], 0) + 1
            if r["source"] in hidden and not r["stage"]:
                continue
            if not r["searches"] and not r["stage"]:
                continue
            r["also"], r["contact"] = [], self.contact(r, cache)
            twin = by_key.get(r["dkey"]) if r["dkey"] else None
            if twin and twin["source"] != r["source"] and not r["stage"]:
                twin["also"].append({"source": r["source"], "url": r["url"]})
                if r["contact"] and r["contact"].get("phone") and not twin["contact"].get("phone"):
                    twin["contact"] = r["contact"]  # the other site says whom to call
                continue
            if r["dkey"] and not twin:
                by_key[r["dkey"]] = r
            out.append(r)
        return dict(listings=out[:600], total=len(out), searches=searches, settings=self.settings, now=time.time(),
                    scanning=self.scanning, scanned_at=self.get("scanned_at", None), next_scan=self.next_scan,
                    alert_error=self.get("alert_error", None),
                    sources=[dict(id=s.id, name=s.name, home=s.home, paid=s.paid, national=s.national,
                                  known=known.get(s.id, 0), **self.status.get(s.id, {}))
                             for s in self.sources])
