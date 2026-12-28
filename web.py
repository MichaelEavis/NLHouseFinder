"""Polite HTTP: honest user agent, robots.txt respected, spaced requests, no block evasion."""
import gzip
import random
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

AGENT = "RentalFinder/0.1 (personal use)"
MAX_BYTES = 8_000_000
GAP = 2.5  # seconds between two requests to the same host


class Blocked(Exception):
    """The site does not want this request. Back off; never try to get around it."""


class NotFound(Exception):
    pass


def _open(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": AGENT, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "nl,en;q=0.7", "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read(MAX_BYTES + 1)
        if r.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        return body, r.geturl()


def parse_robots(text):
    """Return [(allow, regex, length)] for our agent, falling back to '*'."""
    groups, agents, rules, in_rules = {}, [], [], False
    for line in text.splitlines():
        key, sep, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if not sep:
            continue
        if key == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(value.lower())
            groups.setdefault(value.lower(), [])
        elif key in ("allow", "disallow"):
            in_rules = True
            if value:
                rx = re.escape(value).replace(r"\*", ".*")
                rx = rx[:-2] + "$" if rx.endswith(r"\$") else rx
                for a in agents:
                    groups[a].append((key == "allow", re.compile(rx), len(value)))
    return groups.get("rentalfinder", groups.get("*", []))


def allowed(rules, path):
    hits = [(length, allow) for allow, rx, length in rules if rx.match(path)]
    return max(hits)[1] if hits else True  # longest rule wins, allow wins ties


class Client:
    def __init__(self, gap=GAP):
        self.gap, self.robots, self.last = gap, {}, {}
        self.lock = threading.Lock()

    def _wait(self, host):
        with self.lock:
            at = max(time.time(), self.last.get(host, 0) + self.gap + random.random())
            self.last[host] = at
        time.sleep(max(0, at - time.time()))

    def _rules(self, scheme, host):
        cached = self.robots.get(host)
        if cached and time.time() - cached[0] < 86400:
            return cached[1]
        try:
            body, _ = _open(f"{scheme}://{host}/robots.txt")
            rules = parse_robots(body.decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code not in (404, 410):
                raise Blocked(f"robots.txt answered {e.code}") from None
            rules = []
        self.robots[host] = (time.time(), rules)
        return rules

    def check(self, url):
        u = urlsplit(url)
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        if not allowed(self._rules(u.scheme, u.netloc), path):
            raise Blocked("robots.txt does not allow this page")

    def get(self, url):
        self.check(url)
        self._wait(urlsplit(url).netloc)
        try:
            body, final = _open(url)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429, 503):
                raise Blocked(f"site answered {e.code}") from None
            if e.code in (404, 410):
                raise NotFound(url) from None
            raise
        if urlsplit(final).netloc != urlsplit(url).netloc:
            self.check(final)
        return body, final
