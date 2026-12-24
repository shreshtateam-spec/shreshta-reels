"""Runs on GitHub Actions every ~15 min. Posts any due reel to @shreshtaofficial via the Instagram API,
with caption, cover (last-second thumbnail) and a collab invite. Video is fetched by Instagram from this
repo's raw GitHub link (original HD file). After posting, the video is removed from the repo."""
import json, os, sys, time, datetime as dt, subprocess, requests
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
TOKEN, IG = os.environ["IG_TOKEN"], os.environ["IG_USER_ID"]
REPO = os.environ.get("GITHUB_REPOSITORY", "shreshtateam-spec/shreshta-reels")
V = "v27.0"; G = f"https://graph.facebook.com/{V}"
MAX_LATE_H = 12
now = lambda: dt.datetime.now(IST)
def log(m): print(f"[{now():%Y-%m-%d %H:%M}] {m}", flush=True)
def tg(text):
    b, c = os.environ.get("TG_BOT_TOKEN"), os.environ.get("TG_CHAT_ID")
    if b and c:
        try: requests.post(f"https://api.telegram.org/bot{b}/sendMessage", data={"chat_id": c, "text": text}, timeout=30)
        except Exception: pass

def prepare(it):
    """Create the Instagram container and wait until processing is FINISHED. Returns container id."""
    url = f"https://raw.githubusercontent.com/{REPO}/main/{it['video']}"
    cap = open(it["caption_file"], encoding="utf-8").read().strip()
    p = {"media_type": "REELS", "video_url": url, "caption": cap, "share_to_feed": "true", "access_token": TOKEN,
         "thumb_offset": str(max(0, it["duration_ms"] - 400))}
    if it.get("collab"): p["collaborators"] = json.dumps(it["collab"])
    for attempt in range(1, 4):
        r = requests.post(f"{G}/{IG}/media", data=p, timeout=120).json()
        if "id" not in r: raise RuntimeError(f"container: {r}")
        cid = r["id"]; log(f"{it['id']}: container {cid}, waiting for processing (try {attempt})")
        for _ in range(60):
            time.sleep(10)
            st = requests.get(f"{G}/{cid}", params={"fields": "status_code,status", "access_token": TOKEN}, timeout=60).json()
            if st.get("status_code") in ("FINISHED", "ERROR", "EXPIRED"): break
        if st.get("status_code") == "FINISHED": break
        log(f"{it['id']}: processing failed: {st}"); time.sleep(30)
    else: raise RuntimeError(f"processing failed 3 times: {st}")
    return cid

def already_posted(it):
    """Safety: if a reel with the same caption opening is already on the page (posted by the backup), don't post twice."""
    head = open(it["caption_file"], encoding="utf-8").read().strip()[:60]
    r = requests.get(f"{G}/{IG}/media", params={"fields": "id,caption,permalink", "limit": 25, "access_token": TOKEN}, timeout=60).json()
    for m in r.get("data", []):
        if (m.get("caption") or "").strip()[:60] == head: return m["id"], m.get("permalink", "")
    return None

def publish_now(it, cid):
    dup = already_posted(it)
    if dup: log(f"{it['id']}: already on the page, not posting again"); return dup
    r = requests.post(f"{G}/{IG}/media_publish", data={"creation_id": cid, "access_token": TOKEN}, timeout=120).json()
    if "id" not in r: raise RuntimeError(f"publish: {r}")
    link = requests.get(f"{G}/{r['id']}", params={"fields": "permalink", "access_token": TOKEN}, timeout=60).json().get("permalink", "")
    return r["id"], link

LEAD_MIN = 150   # a run that starts up to 2.5 h before a reel's time waits and posts it at the exact minute
PREP_MIN = 12    # container is prepared this many minutes before the exact time

def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    s = json.load(open("schedule.json", encoding="utf-8"))
    if mode == "dryrun":
        prepare(next(i for i in s["items"] if i["id"] == sys.argv[2])); log("DRY RUN OK (processed, NOT published)"); return
    for it in sorted(s["items"], key=lambda i: i["when"]):
        if it["status"] != "scheduled": continue
        due = dt.datetime.strptime(it["when"], "%Y-%m-%d %H:%M").replace(tzinfo=IST)
        wait = (due - now()).total_seconds()
        if wait > LEAD_MIN * 60: log(f"next: {it['id']} at {it['when']} (not yet)"); break
        if -wait > MAX_LATE_H * 3600:
            it["status"] = "missed"; log(f"{it['id']}: missed"); tg(f"⚠️ Missed: {it['title']}"); continue
        try:
            if wait > PREP_MIN * 60:
                log(f"{it['id']}: waiting until {PREP_MIN} min before {it['when']}"); time.sleep(wait - PREP_MIN * 60)
            cid = prepare(it)
            rest = (due - now()).total_seconds()
            if rest > 0: log(f"{it['id']}: ready, waiting {int(rest)} s for exact time"); time.sleep(rest)
            mid, link = publish_now(it, cid)
            it.update(status="posted", posted_at=now().isoformat(), media_id=mid, permalink=link)
            log(f"{it['id']}: POSTED {link}")
            tg(f"✅ @shreshtaofficial posted: {it['title']}\n{link}\nCollab invite sent to @caramharsha – please accept.")
            subprocess.run(["git", "rm", "-q", it["video"]])
        except Exception as e:
            it["attempts"] = it.get("attempts", 0) + 1; it["last_error"] = str(e)[:400]
            if it["attempts"] >= 3: it["status"] = "failed"; tg(f"⚠️ FAILED: {it['title']}\n{str(e)[:300]}")
            log(f"{it['id']}: FAILED {e}")
        break  # one reel per run
    json.dump(s, open("schedule.json", "w", encoding="utf-8"), indent=2, ensure_ascii=False)

if __name__ == "__main__": main()
