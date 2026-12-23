"""Exercise scoring and ranking without touching the launcher database."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from whatif_server import BUILTIN_CLIPS, CommentScorer, SocialStore, expand_actions


def play(release):
    return dict(kind="custom", route="上篮", scoring_snapshot={"total": 99},
                scoring_assessment=dict(status="assessable", reason="空位",
                                        release_chance=release, shot_zone="rim",
                                        contest="open", balance="set"))


class LeaderboardTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = SocialStore(folder.name)
        self.call = self.store.dispatch
        self.a, self.b = [self.call("register", dict(name=name, password="test"), "")["token"]
                          for name in ("甲队", "乙队")]
        self.clip = "match-401910066:full"
        self.call("comment", dict(id="post", clip=self.clip, text="上篮", plan=play("high")), self.a)

    def reply(self, key, token, mine, theirs):
        self.call("reply", dict(id=key, parent="post", duel=dict(mine=mine, theirs=theirs)), token)

    def test_scope_deduplication_zero_and_personal_record(self):
        self.reply("self", self.a, play("high"), play("low"))
        self.reply("missing", self.b, dict(kind="custom", route="待评"), play("high"))
        self.reply("valid", self.b, play("impossible"), play("high"))
        self.reply("duplicate", self.b, play("high"), play("low"))
        ranking = self.call("leaderboard", dict(scope="clip", clip=self.clip), self.b)
        self.assertEqual(ranking["totalDuels"], 1)
        self.assertEqual([row["index"] for row in ranking["rows"]], [67, 0])
        self.assertEqual(ranking["me"]["losses"], 1)
        self.assertEqual(self.call("leaderboard", dict(scope="all"), self.a)["me"]["wins"], 1)
        other = self.call("leaderboard", dict(scope="clip", clip="match-401910066:champ"), "")
        self.assertEqual(other["rows"], [])

    def test_draw_and_persistence(self):
        self.reply("tie", self.b, play("high"), play("high"))
        reopened = SocialStore(self.store.folder)
        ranking = reopened.dispatch("leaderboard", dict(scope="all"), "")
        self.assertEqual([row["draws"] for row in ranking["rows"]], [1, 1])
        self.assertIsNone(ranking["me"])

    def test_every_reel_has_a_scoring_context(self):
        page = next(Path(__file__).parent.glob("NBA-What-If*.html"))
        scorer = CommentScorer(self.store, page)
        self.assertEqual(set(scorer.scenes), {clip["builtin"] for clip in BUILTIN_CLIPS.values()})
        for name, scene in scorer.scenes.items():
            self.assertTrue(scene)
            self.assertEqual(len(scorer.formations[name]), 10)

    def test_invalid_possession_and_time(self):
        for action in (["pass", "A2", 0, .5, "A3"], ["shot", "A1", 1, 5, "rim"]):
            with self.assertRaises(ValueError):
                expand_actions([action])
