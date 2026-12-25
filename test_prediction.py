"""Offline regression checks for the prediction protocol and downloadable server."""
import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import whatif_server as server


class PredictionTest(unittest.TestCase):
    def setUp(self):
        self.data = dict(idea="分球", scene="持球人在弧顶", model="text", revision="current",
                         board={side+str(i): [30*i, 60] for side in "AD" for i in range(1, 6)})
        self.answer = dict(prediction="分给队友。", timeline=[["pass", "A1", 0, 0.5, "A2"]],
                           scoring_assessment=dict(status="insufficient", reason="尚未出手",
                                                   release_chance="unknown", shot_zone="unknown",
                                                   contest="unknown", balance="unknown"))
        config = patch.dict(server.config, model="text", base="http://localhost", key="test", revision="current")
        config.start()
        self.addCleanup(config.stop)
        opener = patch.object(server, "build_opener")
        self.open = opener.start().return_value.open
        self.addCleanup(opener.stop)

    def predict(self, answer):
        body = {"choices": [{"message": {"content": json.dumps(answer)}}],
                "usage": {"completion_tokens": 120}}
        self.open.return_value = io.BytesIO(json.dumps(body).encode())
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            result = server.predict(self.data)
        self.assertIn('"completion_tokens": 120', log.getvalue())
        self.assertNotIn(self.data["idea"], log.getvalue())
        return result

    def test_champ_profile(self):
        with patch.dict(server.config,model="deepseek-flash",base="https://api.deepseek.com"):
            self.data.update(model="deepseek-flash",prediction_point={"scene_level":"detailed","scene_description":"低位接球"},scene="")
            self.answer["timeline"]=[["pass","A1",1,1.5,"A2"],["move","D4",0,.8,[175,40]]]
            result=self.predict(self.answer)
            payload=json.loads(self.open.call_args[0][0].data)
            self.assertEqual(payload["thinking"],{"type":"disabled"})
            self.assertIn("预测点精析",payload["messages"][1]["content"])
            self.assertEqual(result["timeline"][0]["player"],"D4")
            self.answer["timeline"][0][1]="A3"
            with self.assertRaises(ValueError):
                self.predict(self.answer)
            self.data.pop("prediction_point")
            with self.assertRaises(ValueError):
                self.predict(self.answer)

    def test_scene_mode_uses_published_level_not_notes_or_model(self):
        point=dict(scene_level="detailed",scene_description="测试精析",time=7.1)
        self.data.update(prediction_point=point,scene="用户补充")
        self.predict(self.answer)
        request=json.loads(self.open.call_args[0][0].data)
        context=json.loads(request["messages"][1]["content"])
        self.assertEqual(context["预测点精析"],"测试精析")
        self.assertEqual(context["补充局面"],"用户补充")
        self.assertNotIn("thinking",request)
        with patch.dict(server.config,model="deepseek-flash",base="https://api.deepseek.com"):
            self.data.update(model="deepseek-flash",frame="data:image/jpeg;base64,/9j/2Q==")
            for level,description,mode in [("detailed","精析","disabled"),("basic","精析","enabled"),("detailed"," ","enabled")]:
                point.update(scene_level=level,scene_description=description)
                self.predict(self.answer)
                request=json.loads(self.open.call_args[0][0].data)
                self.assertEqual(request["thinking"]["type"],mode)
                self.assertEqual(request["messages"][1]["content"][1]["type"],"image_url")

    def test_compact_and_legacy_formats(self):
        result = self.predict(self.answer)
        self.assertEqual(result["video_prompt"], "")
        self.assertEqual(result["timeline"], [dict(type="pass", player="A1", start=0, end=.5, to="A2")])
        result["video_prompt"] = "已有提示词"
        self.assertEqual(self.predict(result), result)

    def test_only_comment_scoring_can_skip_invalid_animation(self):
        answer = dict(self.answer, timeline=[["pass"]])
        body = {"choices": [{"message": {"content": json.dumps(answer)}}]}
        self.open.return_value = io.BytesIO(json.dumps(body).encode())
        result = server.predict(self.data, comment=True)
        self.assertIsNone(result["timeline"])
        self.assertEqual(result["scoring_assessment"], self.answer["scoring_assessment"])

    def test_prompt_uses_existing_result(self):
        self.data.update(task="video_prompt", prediction="已有预测", timeline=self.answer["timeline"])
        self.assertEqual(self.predict({"video_prompt": "续拍"}), {"video_prompt": "续拍"})
        messages = json.loads(self.open.call_args[0][0].data)["messages"]
        self.assertEqual(json.loads(messages[1]["content"])["已有推演"], "已有预测")

    def test_invalid_results_rejected(self):
        for changes in (dict(timeline=[["pass"]]), dict(scoring_assessment=None)):
            with self.assertRaises(ValueError):
                self.predict({**self.answer, **changes})

    def test_stale_configuration_never_sent(self):
        self.data["revision"] = "previous"
        with self.assertRaises(ValueError):
            self.predict(self.answer)
        self.open.assert_not_called()

    def stream(self, parts, complete=True):
        events = [{"choices":[{"delta":{"reasoning_content":"private"}}]}]
        events.extend({"choices":[{"delta":{"content":part}}]} for part in parts)
        wire = b": ping\r\n\r\n" + b"".join(
            b"data: "+json.dumps(event,ensure_ascii=False).encode()+b"\r\n\r\n" for event in events)
        reply = io.BytesIO(wire + (b"data: [DONE]\n\n" if complete else b""))
        reply.headers = {"Content-Type":"text/event-stream; charset=utf-8"}
        self.open.return_value = reply
        self.events = []
        with contextlib.redirect_stdout(io.StringIO()):
            return server.predict(self.data,self.events.append)

    def test_stream_preview_and_final_validation(self):
        self.answer["prediction"] = '传给“底角”\\队友，"出手"！🏀'
        content = json.dumps(self.answer)
        result = self.stream(list("\x60\x60\x60json\n" + content + "\n\x60\x60\x60"))
        self.assertEqual(result["prediction"],self.answer["prediction"])
        self.assertEqual(self.events[-1],{"timeline":result["timeline"]})
        self.assertEqual(self.events[-2],{"stage":"timeline"})
        self.assertEqual(self.events[-3],{"text":result["prediction"]})
        self.assertTrue(any(e.get("text")=="传" for e in self.events))
        self.assertNotIn("private",str(self.events))
        self.assertTrue(json.loads(self.open.call_args[0][0].data)["stream"])

    def test_incomplete_stream_never_commits_or_retries(self):
        with self.assertRaises(ValueError):
            self.stream([json.dumps(self.answer)],complete=False)
        self.assertEqual(self.open.call_count,1)
        self.assertIn("timeline",self.events[-1])

    def test_bad_assessment_after_board_preview(self):
        with self.assertRaises(ValueError):
            self.stream([json.dumps(dict(self.answer, scoring_assessment=None))])
        self.assertIn("timeline",self.events[-1])

    def test_other_key_order_still_returns_full_result(self):
        answer = dict(timeline=self.answer["timeline"],prediction="接球",scoring_assessment=self.answer["scoring_assessment"])
        result = self.stream([json.dumps(answer,ensure_ascii=False)])
        self.assertEqual(result["prediction"],"接球")
        self.assertFalse(any("text" in e for e in self.events))

    def test_explicit_stream_rejection_only_retries_once(self):
        rejected = server.HTTPError("http://localhost",422,"unsupported",{},io.BytesIO(b"unsupported stream"))
        normal = io.BytesIO(json.dumps({"choices":[{"message":{"content":json.dumps(self.answer)}}]}).encode())
        self.open.side_effect = [rejected,normal]
        events = []
        with contextlib.redirect_stdout(io.StringIO()):
            result = server.predict(self.data,events.append)
        self.assertEqual(self.open.call_count,2)
        self.assertEqual(events,[{"fallback":True}])
        self.assertNotIn("stream",json.loads(self.open.call_args[0][0].data))
        self.assertEqual(result["prediction"],self.answer["prediction"])

    def test_downloadable_launcher_in_sync(self):
        root = Path(__file__).resolve().parent
        page = next(root.glob("NBA-What-If-*.html")).read_text(encoding="utf8")
        embedded = page.split('id="localLauncher">', 1)[1].split('</script>', 1)[0]
        self.assertEqual(embedded, (root / "whatif_server.py").read_text(encoding="utf8"))


if __name__ == "__main__":
    unittest.main()
