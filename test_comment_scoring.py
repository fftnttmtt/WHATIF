"""Offline coverage for comment inference, persistence and backfill."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import json

from whatif_server import CommentScorer, SocialStore, checked_assessment


class CommentScoringTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = SocialStore(folder.name)
        self.calls = []
        self.settings = dict(configured=True, model="deepseek-flash", vision=True, revision="a")
        self.clip = "match-401910066:champ"
        self.scorer = CommentScorer(self.store, next(Path(__file__).parent.glob("NBA-What-If*.html")), self.infer)

    def infer(self, payload):
        self.calls.append(payload["idea"])
        self.assertIn("每条评论都必须给出进球概率",payload["scene"])
        self.assertNotIn("insufficient",payload["scene"])
        if "prediction_point" in payload:
            self.assertNotIn("frame",payload)
            self.assertEqual(payload["prediction_point"]["scene_level"],"detailed")
        else:
            self.assertTrue(payload["frame"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(len(payload["board"]), 10)
        assessment = dict(status="assessable", reason="篮下空位", release_chance="high",
                          shot_zone="rim", contest="open", balance="set")
        if payload["idea"] == "好球":
            assessment.update(status="insufficient",release_chance="unknown",shot_zone="unknown",
                              contest="unknown",balance="unknown")
        return dict(prediction="预测", timeline=[{}], scoring_assessment=assessment)

    def post(self, text):
        token = self.store.dispatch("register", dict(name="球迷",password="test"), "")["token"]
        data = dict(id="new", text=text, clip=self.clip)
        self.store.dispatch("comment", data, token)
        self.store.dispatch("comment", data, token)

    def latest(self):
        return self.store.dispatch("comments", dict(clip=self.clip), "")["comments"][-1]

    def backfill(self):
        self.assertFalse(self.scorer.step(dict(configured=False)))
        for _ in range(2):
            self.assertTrue(self.scorer.step(self.settings))
        self.assertFalse(self.scorer.step(self.settings))
        self.assertEqual(len(self.calls), 2)

    def test_only_first_point_is_detailed(self):
        self.assertEqual(set(self.scorer.points),{"champ"})
        calls=[]
        def infer(payload):
            calls.append(payload)
            return self.infer(payload)
        self.scorer.infer=infer
        for name in ("champ","kuz"):
            self.scorer.evaluate("match-401910066:"+name,{"text":"传球"},self.settings)
        self.assertEqual(calls[0]["prediction_point"],self.scorer.points["champ"])
        self.assertNotIn("prediction_point",calls[1])
        self.assertIn("frame",calls[1])

    def test_post_and_persistence(self):
        self.backfill()
        self.post("直接上篮")
        self.assertTrue(self.scorer.step(self.settings))
        self.assertEqual(self.latest()["plan"]["scoring_snapshot"]["total"], 67)
        self.assertEqual(self.calls.count("直接上篮"), 1)
        self.assertFalse(self.scorer.step(dict(self.settings,revision="b")))

    def test_legacy_model_unknowns_are_labelled(self):
        self.backfill()
        self.post("好球")
        self.scorer.step(self.settings)
        self.assertEqual(self.latest()["evaluation"]["state"], "estimated")
        self.assertGreater(self.latest()["plan"]["scoring_snapshot"]["total"],0)
        self.assertFalse(self.scorer.step(self.settings))

    def test_old_insufficient_comment_rescored_only_once(self):
        self.backfill()
        self.post("试试传球")
        with self.store.connection() as db:
            item = json.loads(db.execute("SELECT payload FROM comments WHERE id='new'").fetchone()[0])
            item.update(plan=dict(route=item["text"],scoring_snapshot=None,
                                  scoring_assessment=dict(status="insufficient",reason="未知",
                                      release_chance="unknown",shot_zone="unknown",contest="unknown",balance="unknown")),
                        evaluation={"state":"insufficient"})
            db.execute("UPDATE comments SET payload=? WHERE id='new'",(json.dumps(item),))
        self.assertTrue(self.scorer.step(self.settings))
        self.assertEqual(self.latest()["plan"]["scoring_snapshot"]["total"],67)
        self.assertEqual(self.latest()["text"],"试试传球")
        self.assertFalse(self.scorer.step(self.settings))
        self.assertEqual(self.calls.count("试试传球"),1)

    def test_attached_grades_need_no_model_and_zero_is_valid(self):
        self.backfill()
        self.post("时间耗尽")
        grade = checked_assessment(dict(status="assessable",reason="已无合法出手时间",
            release_chance="impossible",shot_zone="rim",contest="open",balance="set"))
        with self.store.connection() as db:
            item = json.loads(db.execute("SELECT payload FROM comments WHERE id='new'").fetchone()[0])
            item["plan"] = dict(kind="custom",route="原打法",scoring_assessment=grade)
            db.execute("UPDATE comments SET payload=? WHERE id='new'",(json.dumps(item),))
        self.assertTrue(self.scorer.step(self.settings))
        self.assertEqual(self.latest()["plan"]["route"],"原打法")
        self.assertEqual(self.latest()["plan"]["scoring_snapshot"]["total"],0)
        self.assertFalse(self.scorer.step(self.settings))
        self.assertEqual(len(self.calls),2)

    def test_failure_waits_for_reconfiguration(self):
        self.backfill()
        self.post("分球底角")
        self.scorer.infer = lambda payload: {}
        self.scorer.step(self.settings)
        self.assertEqual(self.latest()["evaluation"]["state"], "failed")
        self.assertFalse(self.scorer.step(self.settings))
        self.scorer.infer = self.infer
        self.scorer.step(dict(self.settings, revision="b"))
        self.assertEqual(self.latest()["evaluation"]["state"], "scored")
