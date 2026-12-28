"""One adapter per rental site. Each turns a result page into a list of plain dicts."""
import json
import re
import unicodedata
from datetime import date
from urllib.parse import quote_plus, urljoin

from lxml import html

ALIASES = {"s gravenhage": "den haag", "the hague": "den haag", "s hertogenbosch": "den bosch",
           "hertogenbosch": "den bosch"}


def norm_city(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return ALIASES.get(s, s)


def euros(s):
    m = re.search(r"€\s*(\d[\d.,]*)", s or "")
    if not m:
        return None
    digits = re.sub(r"[.,]\d{2}$", "", m[1].rstrip(".,"))
    return int(re.sub(r"\D", "", digits))


def num(rx, s):
    m = re.search(rx, s or "", re.I)
    return int(float(m[1].replace(",", "."))) if m else None


def area(s):
    return num(r"(\d+(?:[.,]\d+)?)\s*m(?:²|2)", s)


def kind(s):
    s = (s or "").lower()
    for word, k in (("parkeer", "skip"), ("garage", "skip"), ("berging", "skip"), ("bedrijfs", "skip"),
                    ("studio", "studio"), ("appartement", "apartment"), ("apartment", "apartment"),
                    ("penthouse", "apartment"), ("maisonnette", "apartment"), ("bovenwoning", "apartment"),
                    ("benedenwoning", "apartment"), ("huis", "house"), ("woning", "house"), ("villa", "house"),
                    ("kamer", "room")):
        if word in s:
            return k
    return None


def interior(s):
    s = (s or "").lower()
    if "gemeubileerd" in s and "ongemeubileerd" not in s:
        return "furnished"
    if "gestoffeerd" in s:
        return "upholstered"
    if "kaal" in s or "ongemeubileerd" in s:
        return "shell"
    if re.search(r"\bfurnished", s):
        return "furnished"
    return None


def tree(body):
    return html.fromstring(body, parser=html.HTMLParser(encoding="utf-8"))


NO_ADDRESS = "Address not given"  # shown in the chosen language


def text(el):
    """Readable text with ' | ' between elements."""
    if el is None:
        return ""
    parts = [re.sub(r"\s+", " ", t).strip() for t in el.itertext() if isinstance(t, str)]
    return " | ".join(p for p in parts if p)


def one(el, path):
    got = el.xpath(path)
    return got[0] if got else None


def cls(name):
    return f'contains(concat(" ",normalize-space(@class)," ")," {name} ")'


def from_rooms(rooms, k):
    return max(rooms - 1, 0) if rooms and k in ("apartment", "house") else None


class Source:
    id = name = home = ""
    paid = False       # replying usually needs a paid account on that site
    national = False   # one national list instead of a page per city
    pages, deep = 1, 1  # pages in a normal scan / in the first (and periodic) deep scan
    redeep = False     # repeat the deep scan every few hours (list is not newest first)
    slugs = {}
    how = ""           # how this site wants people to respond, shown with each home

    def contact_url(self, key, url):
        """Page that openly lists a phone number or email for this home, if the site has one."""
        return None

    def parse_contact(self, body):
        return {}

    def reply_url(self, key, url):
        return url

    def slug(self, city):
        c = norm_city(city)
        return self.slugs.get(c, c.replace(" ", "-"))

    def urls(self, city, pages):
        raise NotImplementedError

    def landed(self, url, final):
        """False when the site bounced an unknown city to some other page."""
        return True

    def parse(self, body, url):
        raise NotImplementedError


class Kamernet(Source):
    id, name, home, paid = "kamernet", "Kamernet", "https://kamernet.nl", True
    how = "Message the landlord through Kamernet"
    pages, deep = 1, 3

    def urls(self, city, pages):
        base = f"{self.home}/huren/huurwoningen-{self.slug(city)}"
        return [base if p == 1 else f"{base}?pageNo={p}" for p in range(1, pages + 1)]

    def parse(self, body, url):
        t = tree(body)
        data = json.loads(one(t, '//script[@id="__NEXT_DATA__"]/text()'))
        res = data["props"]["pageProps"]["targetPageProps"]["findListingsResponse"]
        cards = {}
        for a in t.xpath("//a[@href]"):
            m = re.fullmatch(r"/huren/[^/]+/[^/]+/([a-z-]+)-(\d+)", a.get("href").split("?")[0])
            if m:
                cards[int(m[2])] = (a.get("href"), m[1], text(a))
        out = []
        for x in (res.get("listings") or []) + (res.get("topAdListings") or []):
            href, typ, card = cards.get(x["listingId"], (None, "", ""))
            if not href:
                continue
            out.append(dict(key=str(x["listingId"]), seq=x["listingId"], url=self.home + href,
                title=x["street"] or NO_ADDRESS, city=x["city"], price=x.get("totalRentalPrice"),
                price_note="incl. utilities" if x.get("utilitiesIncluded") else "excl. utilities",
                area=x.get("surfaceArea"), kind=kind(typ), interior=interior(card),
                available=(x.get("availabilityStartDate") or "")[:10] or None,
                image=x.get("resizedFullPreviewImageUrl")))
        return out


class KamerNL(Source):
    id, name, home, paid = "kamernl", "Kamer.nl", "https://www.kamer.nl", True  # robots.txt allows page 1 only; it is newest first
    kinds = ("kamer", "studio", "appartement")
    how = "Respond through Kamer.nl"

    def urls(self, city, pages):
        return [f"{self.home}/huren/{k}-{self.slug(city)}/" + (f"?page={p}" if p > 1 else "")
                for k in self.kinds for p in range(1, pages + 1)]

    def landed(self, url, final):
        return url.split("?")[0] == final.split("?")[0]

    def parse(self, body, url):
        out = []
        for c in tree(body).xpath(f'//div[{cls("serp-card")}]'):
            a = one(c, './/a[starts-with(@href,"/huren/")]')
            place = text(one(c, f'.//p[{cls("leading-snug")}]'))
            if a is None or not place:
                continue
            title, _, city = place.rpartition(", ")
            t = text(c)
            k = kind(a.get("href").split("/")[2].split("-")[0])
            out.append(dict(key=c.get("id"), seq=int(c.get("id")), url=self.home + a.get("href"),
                title=title or city, city=city, price=euros(t), area=area(t), kind=k,
                bedrooms=from_rooms(num(r"\| (\d+) kamers?\b", t), k), interior=interior(t),
                image=one(c, ".//img/@data-lazy-src")))
        return out


class Huurportaal(Source):
    id, name, home, paid = "huurportaal", "Huurportaal", "https://huurportaal.nl", True
    how = "Respond through Huurportaal"
    pages, deep = 1, 2
    slugs = {"den bosch": "s-hertogenbosch"}

    def urls(self, city, pages):
        base = f"{self.home}/huurwoningen/{self.slug(city)}"
        return [base if p == 1 else f"{base}?page={p}" for p in range(1, pages + 1)]

    def parse(self, body, url):
        out, seen = [], set()
        for a in tree(body).xpath('//a[starts-with(@href,"/listings/")]'):
            box = a.getparent()
            t = text(box)
            if "€" not in t or a.get("href") in seen:
                continue
            seen.add(a.get("href"))
            if not (box.get("class") or "").startswith("flex w-full"):
                box = box.getparent()
            addr = text(one(box, f'.//p[{cls("truncate")}]'))
            head = text(one(box, f'.//p[{cls("line-clamp-2")}]'))
            parts = [p.strip() for p in addr.split(",") if p.strip().lower() not in ("nederland", "netherlands")]
            city = re.sub(r"^\d{4}\s?[A-Z]{2}\b\s*", "", parts[-1]) if parts else ""
            age = re.search(r"(\d+) (minuut|minuten|uur|uren|dag|dagen|week|weken|maand|maanden) geleden", t)
            days = None
            if age:
                unit = age[2]
                days = int(age[1]) * (7 if unit.startswith("we") else 30 if unit.startswith("ma") else
                                      1 if unit.startswith("dag") else 0)
            img = one(box, ".//img/@src") or ""  # a stock photo is not this home, so leave it out
            out.append(dict(key=a.get("href").rsplit("-", 1)[-1], url=self.home + a.get("href"),
                title=parts[0] if len(parts) > 1 else NO_ADDRESS, city=city, price=euros(t), area=area(head),
                kind=kind(re.sub(r"\d+-slaapkamer", "", head)), bedrooms=num(r"(\d+)-slaapkamer", head),
                posted_days=days, image=None if "property-fallback-images" in img else img))
        return out


class Wonen123(Source):
    id, name, home = "123wonen", "123Wonen", "https://www.123wonen.nl"
    how = "Request a viewing on the home's page"

    def contact_url(self, key, url):
        return url

    def parse_contact(self, body):
        m = re.search(r"\| (123Wonen [^|]+) \| [^|]+ \| [^|]+ \| T \| (\+?\d[\d\s()-]{7,}\d)(?: \| E \| ([\w.+-]+@[\w.-]+\w))?",
                      text(tree(body)))
        return dict(name=m[1], phone=m[2], email=m[3]) if m else {}

    slugs = {"den bosch": "s-hertogenbosch"}

    def urls(self, city, pages):
        return [f"{self.home}/huurwoningen/in/{self.slug(city)}/sort/newest"]

    def parse(self, body, url):
        out = []
        for c in tree(body).xpath(f'//div[{cls("pandlist-container")}]'):
            href = (one(c, './/a[contains(@href,"/huur/")]/@href') or "").strip()
            head = text(one(c, f'.//div[{cls("pand-title")}]')).replace(" | ", " ")
            t = text(c)
            if not href or re.search(r"\| (verhuurd|onder optie|gereserveerd)\b", "| " + t, re.I):
                continue
            city, _, street = head.partition(",")
            spec = dict(re.findall(r"(Type|Interieur|Slaapkamers|Beschikbaarheid|Aangeboden sinds) \| ([^|]+)", t))
            posted = re.match(r"(\d\d)-(\d\d)-(\d{4})", spec.get("Aangeboden sinds", ""))
            out.append(dict(key=href.rsplit("/", 1)[-1], url=href, title=street.strip() or city, city=city.strip(),
                price=euros(t), area=area(t), kind=kind(spec.get("Type")), interior=interior(spec.get("Interieur")),
                bedrooms=num(r"(\d+)", spec.get("Slaapkamers")), available=spec.get("Beschikbaarheid", "").strip() or None,
                posted_days=(date.today() - date(int(posted[3]), int(posted[2]), int(posted[1]))).days if posted else None,
                image=one(c, f'.//div[{cls("pand-image")}]/@data-src')))
        return out


class NederWoon(Source):
    id, name, home = "nederwoon", "NederWoon", "https://www.nederwoon.nl"
    how = "Plan a viewing online (needs a NederWoon account)"

    def contact_url(self, key, url):
        return f"{self.home}/vestigingen-and-contact"  # one office for all homes; its email is hidden from bots, so left out

    def parse_contact(self, body):
        m = re.search(r"\| (?:NederWoon )?Verhuurmakelaars \| [^|]+ \| \d{4} ?[A-Z]{2} [^|]+ \| Telefoon (\d[\d\s-]{7,}\d)", text(tree(body)))
        return dict(name="NederWoon Verhuurmakelaars", phone=m[1]) if m else {}

    def reply_url(self, key, url):
        return f"{self.home}/sighting?id={key}"

    def urls(self, city, pages):
        return [f"{self.home}/search?city={quote_plus(norm_city(city).title())}"]

    def parse(self, body, url):
        out = []
        for a in tree(body).xpath(f'//a[{cls("see-page-button")}][starts-with(@href,"/huurwoning/")]'):
            row = one(a, f'ancestor::div[{cls("row")}][1]')
            t = text(row)
            place = text(one(a, "../following-sibling::p[1]"))
            typ = text(one(a, "../following-sibling::p[2]"))
            if re.search(r"\| (verhuurd|onder optie)\b", t, re.I):
                continue
            k = kind(typ)
            img = one(row, ".//img/@data-src")
            out.append(dict(key=a.get("href").split("/")[3], url=self.home + a.get("href"), title=text(a),
                city=re.sub(r"^\d{4}\s?[A-Z]{2}\s*", "", place), price=euros(t),
                price_note="excl. service costs" if "Kale huur" in t else None, area=area(t), kind=k,
                bedrooms=from_rooms(num(r"\| (\d+) kamers?\b", t), k), interior=interior(t),
                available=(re.search(r"Beschikbaar (?:per )?([^|]+)", t) or [None, None])[1],
                image=urljoin(self.home, img) if img else None))
        return out


class IkWilHuren(Source):
    id, name, home = "ikwilhuren", "ikwilhuren.nu (MVGM)", "https://ikwilhuren.nu"
    national, pages, deep = True, 3, 15
    how = "Register your interest on the home's page"

    def contact_url(self, key, url):
        return url

    def parse_contact(self, body):
        t = tree(body)
        m = re.search(r"\| Verhuurkantoor \| ([^|]+) \| [^|]+ \| [^|]+ \| (\+?\d[\d\s()-]{7,}\d)", text(t))
        if m:
            return dict(name=m[1], phone=m[2])
        general = re.search(r"wa\.me/31(\d{2})(\d{3})(\d{4})", one(t, '//a[contains(@href,"wa.me/31")]/@href') or "")
        return dict(name="MVGM, general number, also WhatsApp", phone="+31 {} {} {}".format(*general.groups())) if general else {}

    def urls(self, city, pages):
        return [f"{self.home}/aanbod/?sort=aanbodDESC" + (f"&page={p}" if p > 1 else "") for p in range(1, pages + 1)]

    def parse(self, body, url):
        out = []
        for a in tree(body).xpath('//a[starts-with(@href,"/object/")]'):
            card = one(a, f'ancestor::div[{cls("card-body")}][1]')
            if card is None:
                continue
            t = text(card)
            head = text(a)
            typ, _, street = head.partition(" ")
            place = re.search(r"\b\d{4}\s?[A-Z]{2} ([^|]+)", t)
            # srcset is what browsers show; src points to a photo server that no longer exists
            srcset = one(card, "..//img/@srcset")
            img = srcset.split(",")[-1].split()[0] if srcset else None
            out.append(dict(key=a.get("href").strip("/").rsplit("-", 1)[-1], url=self.home + a.get("href"),
                title=street if kind(typ) else head, city=place[1].strip() if place else "", price=euros(t),
                area=num(r"(\d+(?:[.,]\d+)?) m \| 2", t), kind=kind(head), bedrooms=num(r"(\d+) slaapkamer", t),
                available=(re.search(r"Beschikbaar vanaf ([\d-]+)", t) or [None, None])[1],
                image=urljoin(self.home, img) if img else None))
        return out


class VBT(Source):
    id, name, home = "vbt", "VB&T", "https://vbtverhuurmakelaars.nl"
    national, pages, deep, redeep = True, 2, 10, True
    how = "Use the reply form on the home's page"

    def urls(self, city, pages):
        return [f"{self.home}/woningen/{p}" for p in range(1, pages + 1)]

    def parse(self, body, url):
        out = []
        for a in tree(body).xpath(f'//a[{cls("property")}][starts-with(@href,"/woning/")]'):
            status = one(a, f'.//span[{cls("status")}]')
            if status is not None and not re.search(r"\bavailable\b", status.get("class")):
                continue
            t = text(a)
            img = re.search(r"url\(([^)]+)\)", one(a, f'.//div[{cls("visimage")}]/@style') or "")
            k = kind((re.search(r"Soort object \| ([^|]+)", t) or ["", ""])[1])
            service = re.search(r"Servicekosten \| (€ [^|]+)", t)
            out.append(dict(key=a.get("href").rsplit("/", 1)[-1], url=self.home + a.get("href"),
                title=text(one(a, f'.//span[{cls("normal")}]')), city=text(one(a, f'.//div[{cls("items")}]/div[1]')),
                price=euros(text(one(a, f'.//div[{cls("price")}]'))),
                price_note=f"excl. €{euros(service[1])} service" if service else None, area=area(t), kind=k,
                bedrooms=from_rooms(num(r"(\d+) Kamers", t), k),
                available=(re.search(r"\| Beschikbaar \| ([^|]+)\| Aantal", t) or [None, None])[1],
                image=urljoin(self.home, img[1].strip("'\"")) if img else None))
        return out


class Codomo(Source):
    id, name, home = "codomo", "Codomo (Holland2Stay)", "https://codomo.eu"
    national, pages, deep, redeep = True, 2, 12, True
    how = "Press Show interest on the home's page"

    def urls(self, city, pages):
        return [f"{self.home}/homes/nl/en" + (f"?page={p}" if p > 1 else "") for p in range(1, pages + 1)]

    def parse(self, body, url):
        out = []
        for a in tree(body).xpath('//h3/a[starts-with(@href,"/homes/nl/en/")]'):
            card = one(a, "../../..")
            t = text(card)
            title, _, city = text(a).rpartition(", ")
            extra = re.search(r"Excl\.\s*(€\s*[\d.,]+)", t.replace(" | ", " "))
            img = one(card, "..//img/@src | ../..//img/@src")
            out.append(dict(key=a.get("href").rsplit("/", 1)[-1], url=self.home + a.get("href"), title=title, city=city,
                price=euros(t), price_note=f"excl. €{euros(extra[1])} service" if extra else None,
                area=num(r"(\d+(?:\.\d+)?) \| m \| 2", t),
                kind="studio" if re.search(r"\bstudio\b", t, re.I) and "bedroom" not in t else
                     "room" if re.search(r"\broom\b", a.get("href").rsplit("/", 1)[-1].replace("-", " ")) else "apartment",
                bedrooms=num(r"(\d+) bedroom", t), interior=interior(t),
                available=(re.search(r"([A-Z][a-z]{2} \d+, \d{4}) \| Available", t) or [None, None])[1],
                image=urljoin(self.home, img.replace("width=3840", "width=640")) if img else None))
        return out


SOURCES = [Wonen123(), NederWoon(), IkWilHuren(), VBT(), Codomo(), Kamernet(), KamerNL(), Huurportaal()]
