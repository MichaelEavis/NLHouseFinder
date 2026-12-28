# NLHouseFinder

Looking for a rental home in the Netherlands? This app checks eight rental sites for you every 10 minutes and tells you when a new home fits what you want.

It's free, needs no account and runs on your own Windows computer.

## How to start it

1. **Get the app.** Either save the `NLHouseFinder.zip` someone sent you, or click the green **Code** button on this GitHub page and choose **Download ZIP**.
2. **Unzip it** to a normal folder, such as Documents: right-click the zip, choose **Extract All**, then **Extract**. Don't skip this; the app won't work properly from inside the zip.
3. **Open the new folder** and double-click **NLHouseFinder** (the one with type "Application", also shown as **NLHouseFinder.exe**).
4. **If Windows says "Windows protected your PC":** click **More info**, then **Run anyway**. Windows shows this for apps from makers it doesn't know. Only continue if you trust where you got it.

A black window appears, and the app opens in your web browser. **Keep the black window open.** Closing it stops the app.

You can ignore the other files in the folder.

### The other way: `start.bat`

The folder also has a file called **start** (or **start.bat**). It opens exactly the same app, but it needs Python. Most people don't need it.

1. Install Python 3.10 or newer from [python.org](https://www.python.org/downloads/). If the installer shows **Add python.exe to PATH**, tick that box.
2. Double-click **start.bat**. The first start takes a little longer, because it installs what it needs.

Your searches and notes are the same whichever one you use. Run only one at a time.

## How to use it

1. Click **Add search** and fill in at least a city. Rent, size and the rest are optional.
2. Click **Save search**. The first check can take a minute or two, and then the list fills up.
3. Click **Open** on a home to see it on the original website and reply there.

You **don't** get alerts for the homes in that first list. After that, you get one whenever a new match appears.

**Handy extras**

- **English or Dutch:** pick your language at the top of the page. It also changes the alerts. Each language has its own letter: English copies the English one, Dutch the Dutch one. The rental sites themselves are mostly in Dutch.
- **Letter:** write your reply once and replace everything in [brackets] with your own details. **Copy letter** then fills in the address and rent for each home.
- **No status:** use this menu to mark a home as interested, responded or viewing. It moves to its own tab, where you can add a note.
- **Contact:** each home shows how to respond, and the phone number or email address if the site lists one openly. Phone numbers appear gradually after a check. If your letter is finished, clicking an email address opens an email with it already filled in. Kamernet, Kamer.nl and Huurportaal only let you respond through their own site.
- **Show or hide a site:** untick a site in the list on the left to hide its homes and alerts, for example Kamer.nl if you see too many rooms. Tick it to bring them back. Homes you marked stay in their own tabs.
- **Too many rooms?** Click **Edit** on your search and tick only the types you want, such as studio or apartment.
- **Hide paid sites:** hides homes from sites where replying may need a paid account.

## Get alerts on your phone

1. Install the free app **ntfy** from your phone's app store.
2. In NLHouseFinder, click **Alerts** and tick **Push to my phone**.
3. In ntfy, subscribe to exactly the same **phone topic** as shown there.
4. Click **Save and send a test** and check that your phone gets a message.

Keep the topic to yourself: anyone who knows it can read your alerts. They're sent through the public service ntfy.sh.

## Good to know

- **It only checks while it's running.** The black window has to be open and the computer awake.
- **To stop:** close the black window. **To start again:** double-click the app again.
- **Closed the browser tab by accident?** Go to http://127.0.0.1:8377 while the black window is open.
- **Pararius, Funda, Huurwoningen.nl and Huurstunt aren't checked,** because they don't allow it. Click the Pararius and Funda links on the left of the app and switch on their own email alerts too.
- **Your searches and notes stay on your computer.** They aren't in the app's folder, so you can safely share that folder or replace it with a newer version.

## Something not working?

| What you see | What to do |
|---|---|
| "Blocked by your organization" | This is a work or school computer that only allows approved apps. Use your own computer, or ask the IT department. |
| The black window closes straight away | Make sure you unzipped it first (step 2), to a simple place such as Documents. |
| "Something went wrong. Python 3.10 or newer is needed" | You used **start.bat** without Python. Use **NLHouseFinder.exe** instead, or install Python first. |
| "NLHouseFinder is not running" in the browser | The black window was closed. Start the app again. |
| Red text under one of the sites | That site is refusing visits or has changed. The other sites keep working. |
| A home says "No photo" | The site has no photo for it, or its photo won't load. |

## Updating to a newer version

Close the app, delete the old folder and use the new one. Your searches and notes are kept.

---

## For developers

- **Get the code:** `git clone https://github.com/MichaelEavis/NLHouseFinder.git`, then run `start.bat`. Update with `git pull`.
- **Sites checked:** 123Wonen, NederWoon, ikwilhuren.nu (MVGM), VB&T, Codomo (Holland2Stay), Kamernet, Kamer.nl and Huurportaal. Each has a class in `sources.py`; if a site changes its layout, fix it there.
- **Polite by design:** follows robots.txt, waits between requests, and pauses a site for 6 hours if it says no.
- **Personal data:** stored in `%LOCALAPPDATA%\NLHouseFinder`. Delete that folder to start over.
- **Run the tests** (after the first `start.bat`): `.venv\Scripts\python -m unittest discover -s tests`
- **Rebuild the `.exe` and the shareable zip:** `.venv\Scripts\python build.py`. Do this after every code change, because the `.exe` contains its own copy of the code.
