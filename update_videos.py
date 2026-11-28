#!/usr/bin/env python3
"""
JustQuit video feed builder. Runs on GitHub Actions every day (or by hand) and writes videos.json.

  YT_API_KEY=your_key python3 update_videos.py            # normal run
  YT_API_KEY=your_key python3 update_videos.py --pages 5  # also look further back in each channel's uploads

What it does, in order:
  1. Reads channels.json (the allowlist). A channel can be given by "handle" (@name) or "channelId"; handles are looked up once.
  2. For each channel, lists the newest uploads (playlistItems.list, 1 quota unit), then asks for each video's details (videos.list).
  3. Keeps a video only if: public, embeddable, 1 to 20 minutes, not live and not a premiere, language en/ur/hi/ar (or unknown),
     no blocked word in the title or description (blocked_words.txt), not already in the list.
  4. Tags it by keywords (keywords.json) and works out its habit.
  5. Re-checks every video already in videos.json (cheap: 1 unit per 50). Gone, private or no longer embeddable = active:false.
     Anything listed in overrides.json "hide" is always active:false.
Old entries are never deleted. search.list is never used. Typical cost: under 200 of the 10,000 free daily units.
"""
import argparse, datetime, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
LANGS = {"en", "ur", "hi", "ar"}
MIN_SEC, MAX_SEC = 60, 20 * 60
HABITS = ["porn", "masturbation", "smoking", "gaming", "social", "alcohol", "anger", "anxiety", "depression"]
ADULT_ONLY = {"alcohol"}


def load(name, default):
    p = os.path.join(HERE, name)
    return json.load(open(p, encoding="utf8")) if os.path.exists(p) else default


def save(name, data):
    with open(os.path.join(HERE, name), "w", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")


# ---------- pure rules (unit-tested, no network) ----------

def seconds(iso):
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def blocked_regex(words):
    """Whole words or phrases. A word that starts or ends with a symbol (like "% off") needs no word edge on that side."""
    words = [w.strip() for w in words if w.strip() and not w.strip().startswith("#")]
    if not words:
        return None
    def one(w):
        return (r"(?<!\w)" if w[0].isalnum() else "") + re.escape(w) + (r"(?!\w)" if w[-1].isalnum() else "")
    return re.compile("(" + "|".join(one(w) for w in words) + ")", re.I)


def norm_title(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def tag_video(title, desc, keywords):
    """keywords: {tag: [words]}. Title matches count double. Returns tags, strongest first."""
    score = {}
    for tag, words in keywords.items():
        for w in words:
            rx = re.compile(r"(?<!\w)" + re.escape(w.lower()), re.I)
            n = 2 * len(rx.findall(title or "")) + len(rx.findall((desc or "")[:600]))
            if n:
                score[tag] = score.get(tag, 0) + n
    return [t for t, _ in sorted(score.items(), key=lambda x: (-x[1], x[0]))]


def habit_of(tags):
    return next((t for t in tags if t in HABITS), "")


def check(item, blocked, accept_unknown_lang=True, now=None):
    """Why a videos.list item is rejected, or None if it passes. item is the raw API item."""
    sn, cd, st = item.get("snippet", {}), item.get("contentDetails", {}), item.get("status", {})
    if st.get("privacyStatus") != "public" or not st.get("embeddable"):
        return "not public or not embeddable"
    if st.get("madeForKids"):
        return "made for kids"
    if "liveStreamingDetails" in item or sn.get("liveBroadcastContent", "none") != "none":
        return "live or premiere"
    d = seconds(cd.get("duration"))
    if not (MIN_SEC <= d <= MAX_SEC):
        return "duration %ds" % d
    if "regionRestriction" in cd:
        return "region restricted"
    lang = (sn.get("defaultAudioLanguage") or sn.get("defaultLanguage") or "").split("-")[0].lower()
    if lang and lang not in LANGS:
        return "language " + lang
    if not lang and not accept_unknown_lang:
        return "language unknown"
    if blocked and blocked.search((sn.get("title", "") + " " + sn.get("description", ""))):
        return "blocked word"
    return None


def accept_discovered(item, subs, min_views=3000, min_subs=2000):
    """Extra bar for videos found by topic search (they come from channels nobody listed): enough views, a real channel."""
    views = int(item.get("statistics", {}).get("viewCount", 0) or 0)
    if views < min_views:
        return "views %d" % views
    if subs is None or subs < min_subs:
        return "small or hidden channel"
    return None


def topic_match(item, words):
    """For big general channels (lecturers, podcasts): keep a video only if its title or the start of its description mentions one of these words."""
    sn = item.get("snippet", {})
    text = (sn.get("title", "") + " " + (sn.get("description", "") or "")[:600]).lower()
    return any(re.search(r"(?<!\w)" + re.escape(w.lower()), text) for w in words)


def make_entry(item, channel, keywords, today, vertical=False):
    sn = item["snippet"]
    title = re.sub(r"\s+", " ", sn.get("title", "").split(" #")[0]).strip()[:100]
    tags = list(dict.fromkeys(list(channel.get("tags", [])) + tag_video(title, sn.get("description", ""), keywords)))[:8]
    habit = habit_of(tags) or channel.get("habit", "")
    if habit and habit not in tags: tags.append(habit)
    min_age = max(int(channel.get("minAge", 13)), 18 if habit in ADULT_ONLY else 13)
    return {"id": item["id"], "title": title, "channel": sn.get("channelTitle", channel.get("name", "")),
            "durationSec": seconds(item["contentDetails"]["duration"]), "tags": tags, "path": channel.get("path", "both"),
            "minAge": min_age, "habit": habit, "addedAt": today, "active": True, "vertical": vertical}


def merge(existing, new_entries, alive, hidden):
    """existing: list of entries. alive: {id: True/False} from the re-check (ids absent from the map were not checked).
    Returns (list, counts). Nothing is ever removed; gone or hidden videos become active:false."""
    by = {e["id"]: e for e in existing}
    added = 0
    for e in new_entries:
        if e["id"] not in by:
            by[e["id"]] = e; added += 1
    deactivated = reactivated = 0
    for vid, e in by.items():
        want = alive.get(vid, e["active"]) and vid not in hidden
        if e["active"] and not want: deactivated += 1
        if (not e["active"]) and want and vid in alive: reactivated += 1
        e["active"] = bool(want)
    return list(by.values()), {"added": added, "deactivated": deactivated, "reactivated": reactivated}


# ---------- YouTube ----------

class Quota(Exception): pass


def api(key, path, **params):
    params["key"] = key
    url = "https://www.googleapis.com/youtube/v3/" + path + "?" + urllib.parse.urlencode(params)
    for attempt in range(3):
        try:
            return json.load(urllib.request.urlopen(url, timeout=30))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf8", "ignore")
            if e.code in (403, 429) and "quota" in body.lower():
                raise Quota(body[:200])
            if e.code in (400, 403, 404):
                raise SystemExit("YouTube refused the request (%d): %s" % (e.code, body[:300]))
            time.sleep(2 * (attempt + 1))
        except Exception:
            time.sleep(2 * (attempt + 1))
    raise SystemExit("YouTube could not be reached.")


def details(key, ids):
    out = {}
    for i in range(0, len(ids), 50):
        r = api(key, "videos", part="snippet,contentDetails,status,liveStreamingDetails,statistics", id=",".join(ids[i:i + 50]))
        for it in r.get("items", []):
            out[it["id"]] = it
    return out


def is_vertical(video_id, seconds_):
    if seconds_ > 180:
        return False
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k): return None
    try:
        urllib.request.build_opener(NoRedirect).open(urllib.request.Request("https://www.youtube.com/shorts/" + video_id, method="HEAD"), timeout=15)
        return True
    except urllib.error.HTTPError as e:
        return e.code == 200
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--discover", type=int, default=0, help="topic searches to run today (100 quota units each, two per query); 0 = none")
    ap.add_argument("--pages", type=int, default=1, help="pages of 50 uploads to read per channel (1 = the newest 50)")
    a = ap.parse_args()
    key = os.environ.get("YT_API_KEY") or sys.exit("Set YT_API_KEY first (see GUIDE.md).")

    cfg = load("channels.json", {"channels": []})
    channels = cfg.get("channels", [])
    keywords = load("keywords.json", {})
    blocked = blocked_regex(open(os.path.join(HERE, "blocked_words.txt"), encoding="utf8").read().splitlines()) if os.path.exists(os.path.join(HERE, "blocked_words.txt")) else None
    hidden = set(load("overrides.json", {}).get("hide", []))
    data = load("videos.json", {"version": 1, "videos": []})
    existing = data["videos"]
    known = {e["id"] for e in existing}
    titles = {norm_title(e["title"]) for e in existing}
    today = datetime.date.today().isoformat()
    accept_unknown = cfg.get("acceptUnknownLanguage", True)
    new_entries, report = [], []

    try:
        for ch in channels:
            if ch.get("active") is False:
                continue
            if not ch.get("channelId"):
                h = ch.get("handle", "").lstrip("@")
                if not h:
                    report.append("SKIPPED (no handle or channelId): %s" % ch.get("name")); continue
                r = api(key, "channels", part="id", forHandle=h)
                if not r.get("items"):
                    report.append("NOT FOUND: @%s" % h); continue
                ch["channelId"] = r["items"][0]["id"]
            uploads = "UU" + ch["channelId"][2:]
            ids, token = [], None
            for _ in range(max(1, a.pages)):
                p = dict(part="contentDetails", playlistId=uploads, maxResults=50)
                if token: p["pageToken"] = token
                r = api(key, "playlistItems", **p)
                ids += [it["contentDetails"]["videoId"] for it in r.get("items", [])]
                token = r.get("nextPageToken")
                if not token: break
            fresh = [i for i in ids if i not in known]
            kept = skipped = 0
            for vid, item in details(key, fresh).items():
                why = check(item, blocked, accept_unknown)
                if why is None and ch.get("topicWords") and not topic_match(item, ch["topicWords"]): why = "off topic"
                t = norm_title(item["snippet"].get("title", ""))
                if why is None and t in titles: why = "duplicate title"
                if why is None and vid in hidden: why = "hidden"
                if why:
                    skipped += 1; continue
                e = make_entry(item, ch, keywords, today, False)
                new_entries.append(e); known.add(vid); titles.add(t); kept += 1
            report.append("%-28s read %-3d new %-3d kept %-3d skipped %d" % (ch.get("name", ch["channelId"])[:28], len(ids), len(fresh), kept, skipped))
    except Quota as q:
        report.append("QUOTA USED UP for today; what was collected so far is saved. " + str(q))

    # ---- topic search over all of YouTube (queries.json): finds channels nobody listed. Rotates through the queries, a few each day. ----
    state = load("state.json", {"next": 0})
    queries = load("queries.json", {"queries": []}).get("queries", [])
    if a.discover and queries:
        per_channel = {}
        try:
            n = a.discover
            batch = [queries[(state["next"] + i) % len(queries)] for i in range(min(n, len(queries)))]
            state["next"] = (state["next"] + len(batch)) % len(queries)
            found = {}                      # video id -> the query that found it
            for qd in batch:
                for dur in ("short", "medium"):
                    r = api(key, "search", part="id", type="video", q=qd["q"], maxResults=50, videoDuration=dur, videoEmbeddable="true",
                            relevanceLanguage=qd.get("lang", "en"), safeSearch="moderate")
                    for it in r.get("items", []):
                        vid = it["id"].get("videoId")
                        if vid and vid not in known and vid not in hidden: found.setdefault(vid, qd)
            got = details(key, list(found))
            subs = {}
            chans = sorted({it["snippet"]["channelId"] for it in got.values()})
            for i in range(0, len(chans), 50):
                for c in api(key, "channels", part="statistics", id=",".join(chans[i:i + 50])).get("items", []):
                    st = c.get("statistics", {})
                    subs[c["id"]] = None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0))
            kept = skipped = 0
            for vid, item in got.items():
                qd = found[vid]; sn = item["snippet"]
                why = check(item, blocked, True) or accept_discovered(item, subs.get(sn.get("channelId")))
                t = norm_title(sn.get("title", ""))
                if why is None and t in titles: why = "duplicate title"
                if why is None and per_channel.get(sn.get("channelId"), 0) >= 25: why = "channel cap"
                if why is None:
                    ch = {"name": sn.get("channelTitle", ""), "path": qd.get("path", "both"), "tags": [], "minAge": qd.get("minAge", 13), "habit": qd.get("habit", "")}
                    e = make_entry(item, ch, keywords, today, False)
                    if not e["habit"] and not e["tags"]: why = "no topic"      # nothing in it matches a genre: do not drift
                if why: skipped += 1; continue
                new_entries.append(e); known.add(vid); titles.add(t); kept += 1
                per_channel[sn.get("channelId")] = per_channel.get(sn.get("channelId"), 0) + 1
            report.append("DISCOVERY: %d queries, found %d, kept %d, skipped %d, from %d channels" % (len(batch), len(found), kept, skipped, len(per_channel)))
        except Quota as q:
            report.append("QUOTA USED UP during discovery; what was collected so far is saved. " + str(q))
        save("state.json", state)

    # Shorts check, in parallel and only for short clips (a Short answers /shorts/ID directly). 16 at a time, so thousands finish in minutes.
    from concurrent.futures import ThreadPoolExecutor
    todo = [e for e in new_entries if e["durationSec"] <= 180]
    with ThreadPoolExecutor(16) as ex:
        for e, flag in zip(todo, ex.map(lambda e: is_vertical(e["id"], e["durationSec"]), todo)):
            e["vertical"] = flag

    # re-check everything already listed (gone / private / no longer embeddable become active:false)
    alive = {}
    try:
        got = details(key, [e["id"] for e in existing])
        for e in existing:
            it = got.get(e["id"])
            alive[e["id"]] = bool(it) and it.get("status", {}).get("privacyStatus") == "public" and bool(it.get("status", {}).get("embeddable")) \
                and not (blocked and blocked.search(it["snippet"].get("title", "") + " " + it["snippet"].get("description", "")))
    except Quota:
        report.append("QUOTA: re-check skipped today")
    merged, counts = merge(existing, new_entries, alive, hidden)
    merged.sort(key=lambda e: (e["addedAt"], e["id"]), reverse=True)
    save("videos.json", {"version": 1, "videos": merged})
    save("channels.json", cfg)
    print("\n".join(report))
    print("added %d, deactivated %d, reactivated %d | active %d of %d" % (counts["added"], counts["deactivated"], counts["reactivated"], sum(e["active"] for e in merged), len(merged)))

if __name__ == "__main__":
    main()
