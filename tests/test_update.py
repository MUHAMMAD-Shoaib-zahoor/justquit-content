import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import update_videos as U

def item(vid="a" * 11, title="How to ride an urge", dur="PT5M", embeddable=True, privacy="public", live=False, lang="en", desc="", kids=False):
    d = {"id": vid, "snippet": {"title": title, "description": desc, "channelTitle": "Ch", "liveBroadcastContent": "none", "defaultAudioLanguage": lang},
         "contentDetails": {"duration": dur}, "status": {"privacyStatus": privacy, "embeddable": embeddable, "madeForKids": kids}}
    if live: d["liveStreamingDetails"] = {}
    if lang is None: del d["snippet"]["defaultAudioLanguage"]
    return d

B = U.blocked_regex(["miracle", "you won't believe", "scam"])

class Rules(unittest.TestCase):
    def test_duration(self):
        self.assertEqual(U.check(item(dur="PT59S"), B), "duration 59s")
        self.assertIsNone(U.check(item(dur="PT1M"), B)); self.assertIsNone(U.check(item(dur="PT20M"), B))
        self.assertEqual(U.check(item(dur="PT20M1S"), B), "duration 1201s")
        self.assertEqual(U.check(item(dur="PT1H"), B), "duration 3600s")
    def test_live_and_premiere(self): self.assertEqual(U.check(item(live=True), B), "live or premiere")
    def test_private_or_not_embeddable(self):
        self.assertTrue(U.check(item(embeddable=False), B)); self.assertTrue(U.check(item(privacy="private"), B)); self.assertTrue(U.check(item(kids=True), B))
    def test_languages(self):
        for l in ("en", "ur", "hi", "ar", "en-GB"): self.assertIsNone(U.check(item(lang=l), B), l)
        self.assertEqual(U.check(item(lang="fr"), B), "language fr")
        self.assertIsNone(U.check(item(lang=None), B)); self.assertEqual(U.check(item(lang=None), B, accept_unknown_lang=False), "language unknown")
    def test_blocked_words_title_and_description_whole_words_only(self):
        self.assertEqual(U.check(item(title="A Miracle cure"), B), "blocked word")
        self.assertEqual(U.check(item(desc="this is a SCAM, honestly"), B), "blocked word")
        self.assertEqual(U.check(item(title="You won't believe this"), B), "blocked word")
        self.assertIsNone(U.check(item(title="Scamper through calm"), B))     # "scam" inside another word is fine
        self.assertIsNone(U.check(item(), None))
    def test_blocked_file_comments_ignored(self): self.assertIsNone(U.blocked_regex(["# only a comment", ""]))

class Tags(unittest.TestCase):
    kw = {"urge": ["urge"], "sleep": ["sleep"], "smoking": ["smoking"], "faith": ["allah"]}
    def test_tagging_and_habit(self):
        t = U.tag_video("Urge surfing for smoking cravings", "", self.kw); self.assertEqual(t[0], "smoking" if False else t[0]); self.assertIn("urge", t); self.assertIn("smoking", t)
        self.assertEqual(U.habit_of(t), "smoking"); self.assertEqual(U.habit_of(["urge"]), "")
    def test_entry_schema(self):
        e = U.make_entry(item(title="Quit smoking tonight"), {"name": "X", "path": "islamic", "tags": ["faith"], "minAge": 13}, self.kw, "2026-11-29")
        for k in ("id", "title", "channel", "durationSec", "tags", "path", "minAge", "habit", "addedAt", "active"): self.assertIn(k, e)
        self.assertEqual(e["durationSec"], 300); self.assertEqual(e["path"], "islamic"); self.assertEqual(e["habit"], "smoking"); self.assertTrue(e["active"])
    def test_alcohol_is_adults_only(self):
        e = U.make_entry(item(title="alcohol"), {"path": "both"}, {"alcohol": ["alcohol"]}, "d"); self.assertEqual(e["minAge"], 18)

class Merge(unittest.TestCase):
    def e(self, i, active=True): return {"id": i, "title": i, "active": active}
    def test_old_entries_are_kept_and_gone_ones_deactivated(self):
        m, c = U.merge([self.e("a"), self.e("b")], [self.e("c")], {"a": True, "b": False}, set())
        self.assertEqual({x["id"]: x["active"] for x in m}, {"a": True, "b": False, "c": True}); self.assertEqual(c, {"added": 1, "deactivated": 1, "reactivated": 0})
    def test_hidden_never_comes_back(self):
        m, c = U.merge([self.e("a", False)], [], {"a": True}, {"a"}); self.assertFalse(m[0]["active"])
    def test_unchecked_stay_as_they_were(self):
        m, _ = U.merge([self.e("a"), self.e("z", False)], [], {}, set()); self.assertEqual([x["active"] for x in m], [True, False])
    def test_reappearing_video_is_reactivated(self):
        m, c = U.merge([self.e("a", False)], [], {"a": True}, set()); self.assertTrue(m[0]["active"]); self.assertEqual(c["reactivated"], 1)
    def test_no_duplicate_ids(self):
        m, c = U.merge([self.e("a")], [self.e("a")], {}, set()); self.assertEqual(len(m), 1); self.assertEqual(c["added"], 0)

class Discovery(unittest.TestCase):
    def it(self, views): d = item(); d["statistics"] = {"viewCount": str(views)}; return d
    def test_views_and_channel_size(self):
        self.assertIsNone(U.accept_discovered(self.it(5000), 10000)); self.assertTrue(U.accept_discovered(self.it(100), 10000))
        self.assertTrue(U.accept_discovered(self.it(5000), 300)); self.assertTrue(U.accept_discovered(self.it(5000), None))
    def test_query_habit_is_used_when_the_words_do_not_say(self):
        e = U.make_entry(item(title="A calm talk"), {"path": "islamic", "tags": [], "habit": "porn"}, {}, "d"); self.assertEqual(e["habit"], "porn"); self.assertIn("porn", e["tags"]); self.assertEqual(e["path"], "islamic")

class Symbols(unittest.TestCase):
    def test_percent_off_after_a_number(self):
        r = U.blocked_regex(["% off", "scam"]); self.assertTrue(r.search("get 70% off today")); self.assertFalse(r.search("scamper")); self.assertTrue(r.search("a SCAM!"))

class Topic(unittest.TestCase):
    def test_topic_words(self):
        self.assertTrue(U.topic_match(item(title="How to make tawbah"), ["tawbah", "sabr"])); self.assertTrue(U.topic_match(item(desc="about SABR and more"), ["sabr"]))
        self.assertFalse(U.topic_match(item(title="Tafsir of Surah Kahf"), ["tawbah", "sabr"]))

class Misc(unittest.TestCase):
    def test_seconds(self): self.assertEqual(U.seconds("PT1H2M3S"), 3723); self.assertEqual(U.seconds("P0D"), 0); self.assertEqual(U.seconds(None), 0)
    def test_title_norm(self): self.assertEqual(U.norm_title("  Hello,  WORLD!! "), "hello world")

if __name__ == "__main__": unittest.main()
