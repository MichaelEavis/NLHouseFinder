import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import app
import notify
import web
from core import LETTER_EN, Core, clean_search, matches
from lxml.html import fromstring as web_tree
from sources import SOURCES, Huurportaal, IkWilHuren, Source, Wonen123, area, euros, interior, kind, norm_city


def L(key, **kw):
    return dict(dict(key=key, url=f"https://x.nl/{key}", title=f"Kerkstraat {key}", city="Utrecht", price=1000, area=50,
                     kind="apartment", bedrooms=1), **kw)


class Fake(Source):
    id, name = "fake", "Fake"

    def __init__(self, id="fake", national=False):
        self.id, self.items, self.national = id, [], national

    def urls(self, city, pages):
        return ["https://x.nl/a"]

    def parse(self, body, url):
        return [dict(i) for i in self.items]


class Client:
    error = None

    def get(self, url):
        if self.error:
            raise self.error
        return b"", url


class Notes:
    def __init__(self):
        self.sent = []

    def send(self, conf, hits, names):
        self.sent.append([h["id"] for h in hits])


class Scan(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.client, self.notes = Fake("a"), Fake("b"), Client(), Notes()
        self.core = Core(":memory:", self.client, [self.a, self.b], self.notes)
        self.core.save_searches([{"cities": ["Utrecht"], "max_price": 1200}])

    def test_first_scan_is_silent_then_only_new_matches_alert(self):
        self.a.items = [L("1")]
        self.core.scan()
        self.assertEqual(self.notes.sent, [])
        self.assertEqual(len(self.core.state()["listings"]), 1)
        self.a.items += [L("2"), L("3", price=2000), L("4", city="Zeist"), L("5", posted_days=20)]
        self.core.scan()
        self.core.scan()
        self.assertEqual(self.notes.sent, [["a:2"]])

    def test_old_numbers_surfacing_later_do_not_alert(self):
        self.a.items = [L("10", seq=10)]
        self.core.scan()
        self.a.items = [L("9", seq=9), L("11", seq=11)]
        self.core.scan()
        self.assertEqual(self.notes.sent, [["a:11"]])

    def test_same_home_on_two_sites_alerts_once(self):
        self.core.scan()
        self.a.items, self.b.items = [L("7")], [L("7")]
        self.core.scan()
        self.assertEqual(sum(map(len, self.notes.sent)), 1)
        rows = self.core.state()["listings"]
        self.assertEqual((len(rows), len(rows[0]["also"])), (1, 1))

    def test_hidden_site_is_checked_but_neither_shown_nor_announced(self):
        self.core.save_settings({"hidden": ["a", "unknown"]})
        self.core.scan()
        self.a.items = [L("1"), L("2")]
        self.core.scan()
        self.assertEqual((self.notes.sent, self.core.state()["listings"]), ([], []))
        self.assertEqual(self.core.state()["sources"][0]["known"], 2)
        self.b.items = [L("2")]  # the same home on a visible site is still news
        self.core.scan()
        self.assertEqual(self.notes.sent, [["b:2"]])
        self.assertEqual([(l["id"], l["also"]) for l in self.core.state()["listings"]], [("b:2", [])])
        self.core.mark("a:1", "interested", "")
        self.assertEqual(len(self.core.state()["listings"]), 2)
        self.core.save_settings({"interval": 15})
        self.assertEqual(self.core.settings["hidden"], ["a"])
        self.core.save_settings({"hidden": []})
        self.assertEqual({l["title"] for l in self.core.state()["listings"]}, {"Kerkstraat 1", "Kerkstraat 2"})

    def test_blocked_site_pauses_and_reports(self):
        self.client.error = web.Blocked("site answered 403")
        self.core.scan()
        st = self.core.status["a"]
        self.assertIn("403", st["error"])
        self.client.error = None
        self.a.items = [L("1")]
        self.core.scan()
        self.assertEqual(self.core.state()["listings"], [])

    def test_empty_national_list_is_an_error_not_silence(self):
        self.a.national = True
        self.core.scan()
        self.assertIn("layout", self.core.status["a"]["error"])

    def test_count_stays_when_a_home_leaves_the_first_pages(self):
        self.a.items = [L("1"), L("2")]
        self.core.scan()
        self.a.items = [L("2")]
        self.core.scan()
        self.assertEqual(self.core.state()["sources"][0]["known"], 2)

    def test_marks_survive_and_validate(self):
        self.a.items = [L("1")]
        self.core.scan()
        self.core.mark("a:1", "responded", "belde")
        self.core.save_searches([{"cities": ["Breda"]}])
        self.assertEqual(self.core.state()["listings"][0]["note"], "belde")
        with self.assertRaises(ValueError):
            self.core.mark("a:1", "nope", "")


class Contacts(unittest.TestCase):
    def setUp(self):
        class Agency(Fake):
            how = "Call us"

            def contact_url(self, key, url):
                return url + "/contact"

            def parse_contact(self, body):
                return {"phone": "030 - 123 45 67", "email": None}
        self.a, self.b, self.client, self.notes = Agency("a"), Fake("b"), Client(), Notes()
        self.seen, real = [], self.client.get
        self.client.get = lambda url: (self.seen.append(url), real(url))[1]
        self.core = Core(":memory:", self.client, [self.a, self.b], self.notes)
        self.core.save_searches([{"cities": ["Utrecht"]}])

    def pages(self):
        return [u for u in self.seen if u.endswith("/contact")]

    def test_looked_up_once_and_used_for_the_same_home_elsewhere(self):
        self.b.items = [L("1", title="Kade 1")]
        self.a.items = [L("1", title="Kade 1")]
        self.core.scan()
        self.core.fill_contacts(self.core.state()["listings"], lambda: True)
        self.assertEqual(self.pages(), [])
        rows = [dict(r) for r in self.core.db.execute("select * from listings")]
        for _ in range(2):
            self.core.fill_contacts(rows)
        self.assertEqual(self.pages(), ["https://x.nl/1/contact"])
        self.assertEqual(self.core.state()["listings"][0]["contact"]["phone"], "030 - 123 45 67")

    def test_alert_says_whom_to_call(self):
        self.core.scan()
        self.a.items, sent = [L("5")], []
        self.notes.send = lambda conf, hits, names: sent.extend(notify.call(h) for h in hits)
        self.core.scan()
        self.assertEqual(sent, [" · Tel. 030 - 123 45 67"])

    def test_no_lookups_for_a_site_that_is_off_or_says_no(self):
        self.a.items = [L("1"), L("2")]
        self.core.scan()
        self.core.save_settings({"disabled": ["a"]})
        self.core.fill_contacts(self.core.state()["listings"])
        self.assertEqual(self.pages(), [])
        self.core.save_settings({"disabled": []})
        self.client.error = web.Blocked("site answered 403")
        for _ in range(2):
            self.core.fill_contacts(self.core.state()["listings"])
        self.assertEqual(len(self.pages()), 1)


class Languages(unittest.TestCase):
    def test_every_text_has_dutch(self):
        root = Path(__file__).parent.parent
        read = lambda f: (root / f).read_text("utf-8")
        nl, js, page = json.loads(read("static/nl.json")), read("static/app.js"), web_tree(read("static/index.html"))
        used = {m[1] or m[2] for m in re.finditer(r"""\bT\((?:"([^"]+)"|'([^']+)')""", js)}
        for name in ("KINDS", "INTERIORS", "TABS"):
            used |= set(re.findall(r': "([^"]+)"', re.search(rf"const {name} = {{(.+?)}};", js)[1]))
        used |= {t.strip() for t in page.xpath("//body//text()|//@placeholder|//@aria-label") if t.strip()}
        used |= {s.how for s in SOURCES}
        for f in ("core.py", "web.py", "app.py", "notify.py"):
            for m in re.finditer(r"""(?:ValueError|Blocked|RuntimeError)\(f?"([^"]+)"|"error": "([^"]+)"|else "(That [^"]+)"|append\(f"(\w+ alert failed): """
                                 r"""|say\([^"\n]+(?:"lang"\], )?"([^"]+)\"""", read(f)):
                n = iter(range(9))
                used.add(re.sub(r"\{[^}]*\}|\d+", lambda _: "{%d}" % next(n), next(g for g in m.groups() if g)))
        used |= {"MVGM, general number, also WhatsApp", "excl. service costs", "excl. €{0} service", "incl. utilities", "excl. utilities"}
        used -= {"NLHouseFinder", "English", "Nederlands"}
        self.assertEqual(used - set(nl), set(), "add the Dutch for these to static/nl.json")
        self.assertEqual(set(nl) - used, set(), "no longer used")
        for en, dutch in nl.items():
            self.assertEqual(sorted(re.findall(r"\{\d\}", en)), sorted(re.findall(r"\{\d\}", dutch)), en)

    def test_english_has_no_dutch(self):
        words = r"(?i)gestoffeerd|belangstelling|reageer|woning|verhuur|huur\b|kamer\b|straat|\b(de|het|een|van|voor|met|op|vanaf|adres|plaats|prijs|naam|bedrag)\b"
        texts = list(json.loads((Path(__file__).parent.parent / "static/nl.json").read_text("utf-8"))) + [LETTER_EN]
        self.assertEqual([t for t in texts if re.search(words, t.replace("Kamer.nl", ""))], [])

    def test_each_language_has_its_own_letter(self):
        core = Core(":memory:", Client(), [Fake("a")], Notes())
        self.assertEqual(core.settings["letter_en"], LETTER_EN)
        core.save_settings({"letter": "Hoi"})
        self.assertEqual((core.settings["letter"], core.settings["letter_en"]), ("Hoi", LETTER_EN))
        core.put("settings", {"letter": "My own letter"})  # as an earlier version saved it
        self.assertEqual(core.settings["letter_en"], "My own letter")
        core.save_settings({"letter_en": "Hi"})
        self.assertEqual((core.settings["letter"], core.settings["letter_en"]), ("My own letter", "Hi"))

    def test_alerts_follow_the_language(self):
        sent, real = [], notify.desktop
        notify.desktop = lambda title, body, url: sent.append((title, body))
        try:
            home = dict(L("1", price=None), source="a")
            for lang in ("en", "nl"):
                conf = dict(desktop=True, ntfy=False, ntfy_topic="", lang=lang)
                notify.send(conf, [home], {"a": "A"})
                notify.send(conf, [home] * 4, {"a": "A"})
        finally:
            notify.desktop = real
        self.assertEqual([sent[0][1], sent[1][0], sent[2][1], sent[3][0]],
                         ["rent not stated · 50 m² · A", "4 new homes", "huur niet vermeld · 50 m² · A", "4 nieuwe woningen"])

    def test_language_is_kept(self):
        core = Core(":memory:", Client(), [Fake("a")], Notes())
        self.assertEqual(core.settings["lang"], "en")
        core.save_settings({"lang": "nl"})
        core.save_settings({"interval": 15})
        self.assertEqual(core.settings["lang"], "nl")
        with self.assertRaises(ValueError):
            core.save_settings({"lang": "xx"})


class Rules(unittest.TestCase):
    def test_match(self):
        base = dict(L("1"), interior=None)
        s = lambda **k: clean_search({"cities": ["'s-Hertogenbosch"], **k}, 0)
        den = dict(base, city="Den Bosch")
        self.assertTrue(matches(den, s()))
        self.assertFalse(matches(base, s()))
        self.assertTrue(matches(den, s(interiors=["furnished"])))
        self.assertFalse(matches(den, s(interiors=["furnished"], unknown=False)))
        self.assertFalse(matches(den, s(min_bedrooms=2)))
        self.assertFalse(matches(dict(den, kind="room", bedrooms=None), s(min_bedrooms=1)))
        self.assertFalse(matches(den, s(kinds=["house"])))
        with self.assertRaises(ValueError):
            clean_search({"cities": []}, 0)

    def test_text(self):
        for t, v in {"€ 1.515,- /mnd": 1515, "€ 1.166,00": 1166, "€660 / maand": 660, "€1.250": 1250, "€ 2.600,-p/mnd": 2600,
                     "€1,048": 1048, "op aanvraag": None}.items():
            self.assertEqual(euros(t), v, t)
        self.assertEqual(area("18.9 m²"), 18)
        self.assertEqual((kind("Parkeerplaats"), kind("Woonhuis"), kind("Kamer")), ("skip", "house", "room"))
        self.assertEqual((interior("ongemeubileerd"), interior("Gestoffeerd"), interior("Furnished")), ("shell", "upholstered", "furnished"))
        self.assertEqual(norm_city("'s-Gravenhage"), "den haag")

    def test_ikwilhuren_photo_comes_from_the_working_server(self):
        page = """<div class="card"><div><img srcset="/media/6/ab/394x262/thumb.jpg 420w, /media/6/ab/576x383/thumb.jpg 576w"
            src="//b.static.nbo.nl/media/6/ab/768x510/thumb.jpg"></div><div class="card-body"><a href="/object/utrecht-ab12/">
            Appartement Kade 1</a><span>1031KH Utrecht</span><span>€ 1.733,- /mnd</span></div></div>"""
        self.assertEqual(IkWilHuren().parse(page.encode(), "")[0]["image"], "https://ikwilhuren.nu/media/6/ab/576x383/thumb.jpg")

    def test_huurportaal_stock_photo_is_not_shown_as_the_home(self):
        page = """<div class="flex w-full"><a href="/listings/x-ab1"><img src="https://img2.rentola.com/k=/0x240/%s"></a>
            <div class="p-2"><a href="/listings/x-ab1"></a><p class="line-clamp-2">appartement van 45 m²</p>
            <p class="truncate">Kade 1, 3581 KN Utrecht, Nederland</p><p>€660 / maand</p></div></div>"""
        for name, shown in (("property-fallback-images%2F5.jpg", False), ("real.jpg", True)):
            self.assertEqual(bool(Huurportaal().parse((page % name).encode(), "")[0]["image"]), shown)

    def test_saved_dead_photo_links_are_repaired(self):
        with tempfile.TemporaryDirectory() as d:
            for old in (True, False):
                core = Core(Path(d) / "t.db", Client(), [], Notes())
                if old:
                    with core.db:
                        core.db.execute("insert into listings(id,source,image) values('a','ikwilhuren',"
                                        "'https://b.static.nbo.nl/media/6/ab/768x510/thumb.jpg')")
                else:
                    self.assertEqual(core.db.execute("select image from listings").fetchone()[0],
                                     "https://ikwilhuren.nu/media/6/ab/576x383/thumb.jpg")
                core.db.close()

    def test_rename_keeps_saved_data(self):
        with tempfile.TemporaryDirectory() as d:
            old, new = Path(d) / "OldHouseFinder", Path(d) / "NLHouseFinder"
            old.mkdir()
            (old / "homes.db").write_text("mine")
            app.prepare_data(new)
            app.prepare_data(new)
            self.assertEqual(((new / "homes.db").read_text(), old.exists()), ("mine", False))
            old.mkdir()
            (old / "homes.db").write_text("other")
            app.prepare_data(new)
            self.assertEqual((new / "homes.db").read_text(), "mine")
            app.prepare_data(Path(d) / "empty" / "NLHouseFinder")
            self.assertTrue((Path(d) / "empty" / "NLHouseFinder").is_dir())

    def test_contact_details(self):
        office = "<p>Verhuurkantoor</p><p>MVGM Delft</p><p>Kade 1</p><p>2600AA Delft</p><a href='tel:1'>+31 88 43 24 780</a>"
        general = "<main><a href='https://wa.me/31884324700'>chat</a><p>x</p>%s</main>"
        self.assertEqual(IkWilHuren().parse_contact((general % office).encode()), {"name": "MVGM Delft", "phone": "+31 88 43 24 780"})
        self.assertEqual(IkWilHuren().parse_contact((general % "").encode())["phone"], "+31 88 432 4700")
        page = "<p>x</p><p>123Wonen Utrecht</p><p>Kade 1</p><p>3581 HD Utrecht</p><b>T</b> 030 - 760 33 94 <b>E</b> utrecht@123wonen.nl<p>y</p>"
        self.assertEqual(Wonen123().parse_contact(page.encode()),
                         {"name": "123Wonen Utrecht", "phone": "030 - 760 33 94", "email": "utrecht@123wonen.nl"})
        self.assertEqual(Wonen123().parse_contact(b"<p>nothing here</p>"), {})

    def test_robots(self):
        r = web.parse_robots("User-agent: Bad\nDisallow: /\n\nUser-agent: *\nDisallow: *sort=*\nDisallow: /x/\nAllow: /x/ok$\n")
        self.assertTrue(web.allowed(r, "/huren/?page=2"))
        self.assertFalse(web.allowed(r, "/huren/?sort=1"))
        self.assertFalse(web.allowed(r, "/x/okay"))
        self.assertTrue(web.allowed(r, "/x/ok"))


if __name__ == "__main__":
    unittest.main()
