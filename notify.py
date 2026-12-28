"""Alerts: Windows desktop toast, and optionally a phone push through ntfy.sh."""
import base64
import json
import os
import subprocess
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

APP_URL = "http://127.0.0.1:8377/"
NTFY = "https://ntfy.sh/"
# All text is written in English in the code; this file holds the Dutch for each of them. The page uses it too.
DUTCH = json.loads((Path(__file__).parent / "static" / "nl.json").read_text("utf-8"))


def say(lang, text, *values):
    return (DUTCH.get(text, text) if lang == "nl" else text).format(*values)


TOAST = r"""
[void][Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom,ContentType=WindowsRuntime]
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml($env:HW_TOAST)
$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def place(l, lang):
    title = say(lang, "Address not given") if l["title"] == "Address not given" else l["title"]
    return f"{title}, {l['city']}"


def line(l, lang="en"):
    bits = [f"€{l['price']}" if l["price"] else say(lang, "rent not stated"), f"{l['area']} m²" if l["area"] else None]
    return " · ".join(b for b in bits if b)


def call(l):
    phone = (l.get("contact") or {}).get("phone")
    return f" · Tel. {phone}" if phone else ""


def desktop(title, body, url):
    q = {'"': "&quot;"}
    xml = (f'<toast activationType="protocol" launch="{escape(url, q)}"><visual><binding template="ToastGeneric">'
           f"<text>{escape(title)}</text><text>{escape(body)}</text></binding></visual></toast>")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                        base64.b64encode(TOAST.encode("utf-16-le")).decode()],
                       env={**os.environ, "HW_TOAST": xml}, capture_output=True, text=True, timeout=30,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode or "Exception" in r.stderr:
        raise RuntimeError("Windows refused the notification")


def phone(topic, title, body, url):
    data = json.dumps(dict(topic=topic, title=title, message=body, click=url, tags=["house"])).encode()
    req = urllib.request.Request(NTFY, data, {"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=15).close()


def send(conf, hits, names):
    """Send alerts; return an error text or None. More than three hits become one alert."""
    lang = conf.get("lang", "en")
    if len(hits) > 3:
        msgs = [(say(lang, "{0} new homes", len(hits)), "\n".join(f"{place(l, lang)}: {line(l, lang)}" for l in hits[:5]), None)]
    else:
        msgs = [(place(l, lang), f"{line(l, lang)} · {names.get(l['source'], l['source'])}{call(l)}", l["url"]) for l in hits]
    errors = []
    for title, body, url in msgs:
        if conf["desktop"]:
            try:
                desktop(title, body, url or APP_URL)
            except Exception as e:
                errors.append(f"Desktop alert failed: {e}")
        if conf["ntfy"] and conf["ntfy_topic"]:
            try:
                phone(conf["ntfy_topic"], title, body, url or hits[0]["url"])
            except Exception as e:
                errors.append(f"Phone alert failed: {e}")
    return "; ".join(dict.fromkeys(errors)) or None
