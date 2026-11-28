# JustQuit videos: a guide for non-developers

Everything here happens in your web browser on github.com. You never need to run anything on your computer.
The robot (GitHub Actions) runs once a day, reads the YouTube channels you chose, and updates `videos.json`. The app reads that file.

## 1. One-time setup

### A. Make a YouTube API key (free)
1. Go to https://console.cloud.google.com and sign in with your Google account.
2. Top bar, project picker, **New project**. Name it `justquit-videos`. Create.
3. Left menu: **APIs & Services > Library**. Search **YouTube Data API v3**. Click it, then **Enable**.
4. Left menu: **APIs & Services > Credentials**. **Create credentials > API key**. Copy the key.
5. Click the key's name, then **API restrictions > Restrict key > YouTube Data API v3 > Save**. (This means the key can only do this one thing.)
6. Keep the key private. Never paste it into a chat, a file or the app.

### B. Put the key in GitHub
1. Open your repo `justquit-content` on github.com.
2. **Settings > Secrets and variables > Actions > New repository secret**.
3. Name: `YT_API_KEY`. Secret: paste the key. **Add secret**.

### C. First run
1. Repo > **Actions** tab. If asked, click "I understand my workflows, enable them".
2. Click **Update videos** on the left > **Run workflow** (green button on the right).
3. Type `5` in the box to read further back in each channel the first time. Click **Run workflow**.
4. Wait about a minute. A green tick means it worked. Open the run to read the report (how many videos each channel gave).

## 2. Everyday jobs

### Add a channel
1. Open `channels.json` in the repo and click the pencil icon (Edit).
2. Add one line inside the list, keeping the commas between lines:
   `{"name": "Dr Example", "handle": "@DrExample", "path": "both", "tags": ["urge"], "minAge": 13},`
   - `handle` is the @name shown on the channel's YouTube page. (Or use `"channelId": "UC..."` instead.)
   - `path`: `islamic` (only people on the Islamic path), `general` (only the General path) or `both`.
   - `tags`: optional extra tags every video from this channel gets.
   - `minAge`: 13 or 18.
3. Click **Commit changes**. Then run it by hand (see "Run it now") to see the videos arrive.

### Remove a channel
Open `channels.json`, edit, and change that channel's line to include `"active": false` (or delete the line). Its old videos stay in the list; to hide them too, see "Hide one video" below, or ask me to hide a whole channel.

### Add a blocked word
1. Open `blocked_words.txt`, click the pencil.
2. Add the word or phrase on a new line. Whole words only (so `scam` does not block `scamper`).
3. Commit. The next run skips new videos with that word in the title or description, and also turns off any video already in the list that has it.

### Run it now
Repo > **Actions** > **Update videos** > **Run workflow** > **Run workflow**.

### Hide one video
In the app: open the video, tap the three dots, **Hide this video**. It hides on that phone and is saved in Settings > Hidden videos, where you can copy the list.
To hide it for everyone: open `overrides.json`, and put its id in the list, like `{"hide": ["AbCdEfGhIjK"]}` (the id is the 11 letters after `v=` in the YouTube link). Commit. It will never come back.

### Add a search topic (finds videos from ANY channel on YouTube)
Besides your channel list, the robot searches YouTube by topic every day, using `queries.json`. Each line is one search:
`{"q": "how to quit porn", "habit": "porn", "path": "both", "lang": "en", "minAge": 13}`
- `q`: what to search. `habit`: porn, masturbation, smoking, gaming, social, alcohol, anger, anxiety, depression (or "" for general topics like sleep or urge).
- `path`: `islamic`, `general` or `both`. `lang`: `en`, `ur` or `hi`. `minAge`: 13 or 18.
Add a line, remove a line, commit. It runs a few searches a day and goes round all of them (about 120 searches, 30 a day). Found videos must have 3,000+ views and come from a channel with 2,000+ subscribers, and pass every check below.

## 3. What the robot checks for each video
Public and allowed to embed. 1 to 20 minutes. Not live and not a premiere. Language English, Urdu, Hindi or Arabic (or not stated). No blocked word. Not a duplicate. Then it adds tags (urge, sleep, anger, anxiety, faith, smoking, gaming, scrolling and so on) from the words in the title and description.
Every day it also re-checks the videos already listed: if one is deleted, made private or stops allowing embedding, it is marked `"active": false` (it is never deleted from the file).

## 4. If something goes wrong
- **Red cross on a run:** open it, read the last lines. "Set YT_API_KEY" means step 1B is missing. "YouTube refused" usually means the key is restricted wrongly or the API is not enabled.
- **A channel gave nothing:** check its `handle` spelling (the report says `NOT FOUND`).
- **Quota:** the free limit is 10,000 units a day. A normal run costs about 6,300 (30 topic searches use 6,000 of it). Two big runs on the same day can use it all up; the robot then stops safely and carries on tomorrow.
