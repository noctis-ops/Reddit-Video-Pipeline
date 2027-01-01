# -*- coding: utf-8 -*-
"""اختبارات وظيفية لخط الإنتاج (يُستخدم للتحقق، ليس جزءاً من السكربت الرئيسي)."""
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["PATH"] = "/tmp/bin:" + os.environ.get("PATH", "")

import reddit_hunter as rh

FAIL = []
def check(name, cond, extra=""):
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {name} {extra}")
    if not cond:
        FAIL.append(name)


# ---------- 1. pHash ----------
tools = rh.MediaTools()
h1 = rh.phash_gray_frame(__import__("numpy").zeros((32, 32), dtype="uint8"))
h2 = rh.phash_gray_frame(__import__("numpy").full((32, 32), 255, dtype="uint8"))
check("phash identical frames distance 0", rh.phash_distance(h1, h1) == 0)
check("phash distinct frames high distance", rh.phash_distance(h1, h2) > 30,
      f"(dist={rh.phash_distance(h1, h2)})")
check("phash is 64-bit hex", len(h1) == 16)

# ---------- 2. HashDatabase ----------
tmp = Path("/tmp/test_hunter"); shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir()
db = rh.HashDatabase(tmp / "used_hashes.json")
db.add({"post_id": "aaa", "media_id": "m1", "phash": ["0" * 16]})
db2 = rh.HashDatabase(tmp / "used_hashes.json")
check("hash db persists entries", len(db2.entries) == 1)
check("hash db known_id by post", db2.known_id("aaa", ""))
check("hash db known_id by media", db2.known_id("", "m1"))
check("hash db known_id negative", not db2.known_id("bb", "m2"))
dup = db2.find_visual_duplicate([h1] * 8, rh.Config())
check("hash db finds visual dup", dup == "aaa", f"(got {dup})")

# ---------- 3. Negative keywords ----------
kids = rh.build_negative_patterns("Kids_Fails")
check("kids rejects dog title", rh.match_negative_keyword("Kid falls off bike", kids) is None)
check("kids rejects dog title", rh.match_negative_keyword("Cute dog fails", kids) == "dog")
animals = rh.build_negative_patterns("Animals_Funny")
check("animals rejects kid title", rh.match_negative_keyword("Toddler learns to walk", animals) == "toddler")
funny = rh.build_negative_patterns("Funny_Fails")
check("funny rejects blood", rh.match_negative_keyword("blood everywhere fail", funny) == "blood")
check("funny allows clean", rh.match_negative_keyword("guy slips on ice", funny) is None)

# ---------- 4. DASH MPD parsing ----------
mpd = """<?xml version="1.0"?>
<MPD><Period><AdaptationSet mimeType="video/mp4">
<Representation id="v1080" bandwidth="2500000" height="1080"><BaseURL>DASH_1080.mp4</BaseURL></Representation>
<Representation id="v720" bandwidth="1200000" height="720"><BaseURL>DASH_720.mp4</BaseURL></Representation>
</AdaptationSet>
<AdaptationSet mimeType="audio/mp4">
<Representation id="a128" bandwidth="128000"><BaseURL>DASH_AUDIO_128.mp4</BaseURL></Representation>
</AdaptationSet></Period></MPD>"""
vids, auds = rh.RedditHarvester.parse_dash_manifest(mpd, "https://v.redd.it/abc123/DASHPlaylist.mpd")
check("dash videos sorted desc", vids[0].endswith("DASH_1080.mp4"), str(vids))
check("dash audio extracted", auds and auds[0].endswith("DASH_AUDIO_128.mp4"), str(auds))

# ---------- 5. MediaTools inspection ----------
probe = tools.probe(Path("/tmp/testmedia/valid.mp4"))
check("probe valid duration", abs(tools.duration(probe) - 10.0) < 0.2)
check("probe valid dims", tools.dimensions(probe) == (1280, 720))
check("probe valid has audio", tools.has_audio(probe))
probe_silent = tools.probe(Path("/tmp/testmedia/silent.mp4"))
check("probe silent has_audio false", not tools.has_audio(probe_silent))
probe_low = tools.probe(Path("/tmp/testmedia/lowres.mp4"))
check("probe lowres max dim 360", max(tools.dimensions(probe_low)) == 360)
probe_vert = tools.probe(Path("/tmp/testmedia/vertical.mp4"))
check("probe vertical max dim 1920", max(tools.dimensions(probe_vert)) == 1920)

# ---------- 6. is_silent + frame_hashes ----------
check("is_silent false on tone clip", not tools.is_silent(Path("/tmp/testmedia/valid.mp4")))
fh = tools.frame_hashes(Path("/tmp/testmedia/valid.mp4"), 8)
check("frame_hashes returns 8", len(fh) == 8, str(len(fh)))
fh2 = tools.frame_hashes(Path("/tmp/testmedia/vertical.mp4"), 8)
check("frame_hashes vert returns 8", len(fh2) == 8)

# ---------- 7. optimize_clip ----------
cfg = rh.Config(base_dir=tmp)
out = tmp / "optimized.mp4"
ok, err = tools.optimize_clip(Path("/tmp/testmedia/valid.mp4"), out, cfg)
check("optimize_clip succeeds", ok and out.exists(), err)
if out.exists():
    po = tools.probe(out)
    check("optimized keeps audio", tools.has_audio(po))
    check("optimized duration trimmed ~9s", abs(tools.duration(po) - 9.0) < 0.6,
          f"(got {tools.duration(po):.2f})")

# ---------- 8. BatchManager ----------
bm = rh.BatchManager(tmp, batch_size=5)
batch = bm.current_batch("Kids_Fails")
check("batch first index 01", batch.index == 1 and batch.folder.name == "Kids_Fails_Batch_01")
_p = rh.PostInfo(post_id="x", title="t", subreddit="r", author="a", score=1,
                 permalink="/r/x/comments/x/", media_id="m")
for i in range(5):
    bm.commit_clip(batch, out if out.exists() else Path("/tmp/testmedia/valid.mp4"), _p, fh)
check("batch has 5 clips", len(list(batch.folder.glob("clip_*.mp4"))) == 5)
check("batch READY flag", (batch.folder / "READY").exists())
check("batch manifest exists", (batch.folder / "manifest.json").exists())
mf = json.loads((batch.folder / "manifest.json").read_text())
check("manifest 5 entries", len(mf["clips"]) == 5)
b2 = bm.current_batch("Kids_Fails")
check("next batch index 02", b2.index == 2, b2.folder.name)

# ---------- 9. PostInfo extraction from reddit payload ----------
payload = {
    "id": "abc123", "title": "Funny dog fail", "subreddit": "funny", "author": "u",
    "score": 999, "permalink": "/r/funny/comments/abc123/x/",
    "secure_media": {"reddit_video": {
        "fallback_url": "https://v.redd.it/vidid99/DASH_720.mp4?source=fallback",
        "dash_url": "https://v.redd.it/vidid99/DASHPlaylist.mpd",
        "has_audio": True, "duration": 12,
    }},
}
harv = rh.RedditHarvester(cfg)
info = harv.extract_post_info(payload)
check("PostInfo media_id", info.media_id == "vidid99", info.media_id)
check("PostInfo fallback_url", "DASH_720.mp4" in info.fallback_url)
check("PostInfo score", info.score == 999)
check("PostInfo reddit_url", info.reddit_url == "https://www.reddit.com/comments/abc123/")

# ---------- 10. End-to-end pipeline with mocked harvester ----------
class MockHarvester:
    def __init__(self, cfg):
        self._real = rh.RedditHarvester(cfg)
        self.auth_mode = "oauth"
    def resolve_auth(self):
        pass
    def self_test(self):
        return True
    def fetch_listing(self, sub):
        return [{"id": "p1", "title": "Funny kid fall", "subreddit": "kidsarefuckingstupid",
                 "author": "a", "score": 500, "permalink": "/r/x/comments/p1/",
                 "secure_media": {"reddit_video": {"fallback_url": "https://v.redd.it/vidid1/DASH_720.mp4",
                                                    "has_audio": True, "duration": 10}}}]
    def extract_post_info(self, data):
        return self._real.extract_post_info(data)
    def download_media(self, post, temp_dir, tools):
        return Path("/tmp/testmedia/valid.mp4")

pipeline = rh.RedditHunterPipeline(cfg)
pipeline.harvester = MockHarvester(cfg)
report = pipeline.run()
check("pipeline accepted >=1", report.accepted >= 1, str(report.accepted))
check("pipeline temp cleaned", not any(cfg.temp_dir.glob("*.mp4")))
check("pipeline no crash errors", not any("Traceback" in e for e in report.errors), str(report.errors[:2]))

print()
if FAIL:
    print(f"FAILED: {len(FAIL)} -> {FAIL}")
    sys.exit(1)
print("ALL TESTS PASSED")
