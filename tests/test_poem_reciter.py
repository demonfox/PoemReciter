import base64
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from PoemReciter import PoemReciter
from poem_reciter.analyzer import AnalysisConfigError, KimiPoemAnalyzer
from poem_reciter.models import EvaluationResult, LineAnalysis, Poem
from poem_reciter.repository import FilePoemRepository, normalize_poem_text, parse_header
from poem_reciter.service import ReciterService

try:
    from poem_reciter.app import create_app
    HAS_FLASK = True
except ModuleNotFoundError:
    HAS_FLASK = False

PROJECT_ROOT = Path(__file__).resolve().parent.parent
POEMS_FILE = PROJECT_ROOT / "Poems"


class TestNormalizationAndParsing(unittest.TestCase):
    def test_normalize_poem_text_trims_lines_and_blank_edges(self):
        raw = "  \n  春眠不觉晓 \r\n 处处闻啼鸟\n夜来风雨声  \n 花落知多少 \n\n "
        expected = "春眠不觉晓\n处处闻啼鸟\n夜来风雨声\n花落知多少"
        self.assertEqual(normalize_poem_text(raw), expected)

    def test_parse_header_with_dynasty(self):
        title, dynasty, author = parse_header("江亭夜月送别 【唐】王勃")
        self.assertEqual((title, dynasty, author), ("江亭夜月送别", "唐", "王勃"))

    def test_parse_header_without_space_before_dynasty(self):
        title, dynasty, author = parse_header("思帝乡.春日游【唐】韦庄")
        self.assertEqual((title, dynasty, author), ("思帝乡.春日游", "唐", "韦庄"))

    def test_parse_header_without_dynasty(self):
        title, dynasty, author = parse_header("浪淘沙.北戴河 毛泽东")
        self.assertEqual((title, dynasty, author), ("浪淘沙.北戴河", None, "毛泽东"))


class TestRepositoryAndService(unittest.TestCase):
    def setUp(self):
        self.repo = FilePoemRepository(POEMS_FILE)
        self.service = ReciterService(self.repo)

    def test_loads_all_poems_from_file(self):
        poems = self.service.get_all_poems()
        self.assertEqual(len(poems), 100)
        first = self.service.get_poem(1)
        self.assertIsNotNone(first)
        self.assertEqual(first.header, "江亭夜月送别 【唐】王勃")
        self.assertEqual(
            first.text,
            "乱烟笼碧砌\n飞月向南端\n寂寞离亭掩\n江山此夜寒",
        )

    def test_whitespace_trimmed_on_poem_32_and_42(self):
        poem_32 = self.service.get_poem(32)
        self.assertFalse(poem_32.lines[0].startswith(" "))
        poem_42 = self.service.get_poem(42)
        self.assertFalse(poem_42.lines[-1].endswith(" "))

    def test_evaluate_correct_with_extra_whitespace(self):
        poem = self.service.get_poem(1)
        user_input = "\n  乱烟笼碧砌  \n飞月向南端\n 寂寞离亭掩 \n江山此夜寒  \n"
        result = self.service.evaluate(poem.id, user_input)
        self.assertTrue(result.is_correct)
        self.assertTrue(all(lc.is_correct for lc in result.line_comparisons))

    def test_evaluate_incorrect_and_listener_hook(self):
        recorded: list[EvaluationResult] = []
        self.service.register_attempt_listener(recorded.append)

        result = self.service.evaluate(
            1,
            "乱烟笼碧砌\n飞月向北端\n寂寞离亭掩\n江山此夜寒",
        )
        self.assertFalse(result.is_correct)
        self.assertEqual(len(result.line_comparisons), 4)
        self.assertTrue(result.line_comparisons[0].is_correct)
        self.assertFalse(result.line_comparisons[1].is_correct)
        self.assertEqual(result.line_comparisons[1].expected, "飞月向南端")
        self.assertEqual(result.line_comparisons[1].actual, "飞月向北端")
        self.assertEqual(len(recorded), 1)
        self.assertEqual(recorded[0], result)

    def test_pick_random_poem_excludes_id(self):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as tf:
            tf.write("诗一 【唐】甲：第一句\\n第二句\n")
            tf.write("诗二 【唐】乙：第三句\\n第四句\n")
            temp_path = Path(tf.name)
        try:
            small_service = ReciterService(FilePoemRepository(temp_path))
            for _ in range(10):
                picked = small_service.pick_random_poem(exclude_id=1)
                self.assertEqual(picked.id, 2)
        finally:
            temp_path.unlink(missing_ok=True)

    def test_console_poem_reciter_compatibility(self):
        pr = PoemReciter()
        pr.loadPoems()
        self.assertEqual(len(pr.poems), 100)
        self.assertIn(pr.poemName, pr.poems)

    def test_generate_hint_reveals_about_quarter_of_chars(self):
        # Poem 51: 登飞来峰 (4 lines x 7 chars = 28 chars -> 25% is 7 chars)
        poem = self.service.get_poem(51)
        hint = self.service.generate_hint(51, rng=random.Random(42))
        self.assertEqual(hint.total_chars, 28)
        self.assertEqual(hint.revealed_chars, 7)
        self.assertEqual(hint.duration_seconds, 5)

        hint_lines = hint.hint_text.split("\n")
        self.assertEqual(len(hint_lines), 4)
        revealed_count = 0
        masked_count = 0
        for exp_line, h_line in zip(poem.lines, hint_lines):
            self.assertEqual(len(exp_line), len(h_line))
            for exp_ch, h_ch in zip(exp_line, h_line):
                if h_ch == "□":
                    masked_count += 1
                else:
                    self.assertEqual(h_ch, exp_ch)
                    revealed_count += 1
        self.assertEqual(revealed_count, 7)
        self.assertEqual(masked_count, 21)


@unittest.skipUnless(HAS_FLASK, "Flask is not installed in the current Python environment")
class TestFlaskApp(unittest.TestCase):
    def setUp(self):
        app = create_app(poems_path=POEMS_FILE)
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_index_route(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("诗词背诵", resp.get_data(as_text=True))

    def test_health_endpoint(self):
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["total_poems"], 100)

    def test_random_poem_endpoint(self):
        resp = self.client.get("/api/poems/random")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIn("id", data)
        self.assertIn("header", data)
        self.assertNotIn("text", data)

    def test_check_poem_endpoint(self):
        correct_resp = self.client.post(
            "/api/poems/1/check",
            json={"answer": "乱烟笼碧砌\n飞月向南端\n寂寞离亭掩\n江山此夜寒"},
        )
        self.assertEqual(correct_resp.status_code, 200)
        self.assertTrue(correct_resp.get_json()["is_correct"])

        wrong_resp = self.client.post(
            "/api/poems/1/check",
            json={"answer": "乱烟笼碧砌"},
        )
        self.assertEqual(wrong_resp.status_code, 200)
        self.assertFalse(wrong_resp.get_json()["is_correct"])

    def test_hint_endpoint_allows_only_once_per_round(self):
        random_resp = self.client.get("/api/poems/random")
        self.assertEqual(random_resp.status_code, 200)
        poem_data = random_resp.get_json()
        poem_id = poem_data["id"]
        round_id = poem_data["round_id"]

        first_hint = self.client.post(
            f"/api/poems/{poem_id}/hint",
            json={"round_id": round_id},
        )
        self.assertEqual(first_hint.status_code, 200)
        hint_json = first_hint.get_json()
        self.assertEqual(hint_json["poem_id"], poem_id)
        self.assertEqual(hint_json["duration_seconds"], 5)
        self.assertEqual(
            hint_json["revealed_chars"],
            max(1, round(hint_json["total_chars"] * 0.25)),
        )

        # Second hint request for the same poem round must be rejected
        second_hint = self.client.post(
            f"/api/poems/{poem_id}/hint",
            json={"round_id": round_id},
        )
        self.assertEqual(second_hint.status_code, 409)

    def test_check_poem_allows_only_once_per_round(self):
        random_resp = self.client.get("/api/poems/random")
        poem_data = random_resp.get_json()
        poem_id = poem_data["id"]
        round_id = poem_data["round_id"]

        first_check = self.client.post(
            f"/api/poems/{poem_id}/check",
            json={"answer": "随便写一句", "round_id": round_id},
        )
        self.assertEqual(first_check.status_code, 200)
        self.assertEqual(first_check.get_json()["poem_stats"]["attempt_count"], 1)

        # Duplicate submission on the same round must be rejected and not recorded
        second_check = self.client.post(
            f"/api/poems/{poem_id}/check",
            json={"answer": "看完答案再改一次", "round_id": round_id},
        )
        self.assertEqual(second_check.status_code, 409)

        # Requesting a hint after already submitting must also be rejected
        hint_after_submit = self.client.post(
            f"/api/poems/{poem_id}/hint",
            json={"round_id": round_id},
        )
        self.assertEqual(hint_after_submit.status_code, 409)

        stats = self.client.get("/api/stats?group_by=poem&recited_only=1").get_json()
        self.assertEqual(stats["summary"]["attempt_count"], 1)

    def test_analysis_requires_submission_and_caches_in_sqlite(self):
        calls: list[int] = []

        class FakeAnalyzer:
            def analyze(self, poem: Poem):
                calls.append(poem.id)
                line_items = [
                    LineAnalysis(
                        line_number=idx,
                        text=line,
                        meaning=f"第{idx}句释义",
                        memory_anchor=f"第{idx}句锚点",
                    )
                    for idx, line in enumerate(poem.lines, start=1)
                ]
                return f"《{poem.title}》整体脉络", line_items, "fake-kimi"

        app = create_app(poems_path=POEMS_FILE, analyzer=FakeAnalyzer())
        app.config["TESTING"] = True
        client = app.test_client()

        random_resp = client.get("/api/poems/random").get_json()
        poem_id = random_resp["id"]
        round_id = random_resp["round_id"]

        # Scheme A: requesting analysis before submitting must be rejected (403)
        pre_submit = client.post(
            f"/api/poems/{poem_id}/analysis",
            json={"round_id": round_id},
        )
        self.assertEqual(pre_submit.status_code, 403)
        self.assertEqual(len(calls), 0)

        # Submit the round first
        check_resp = client.post(
            f"/api/poems/{poem_id}/check",
            json={"answer": "", "round_id": round_id},
        )
        self.assertEqual(check_resp.status_code, 200)

        # First analysis call invokes analyzer and writes to SQLite cache
        first_analysis = client.post(
            f"/api/poems/{poem_id}/analysis",
            json={"round_id": round_id},
        )
        self.assertEqual(first_analysis.status_code, 200)
        first_data = first_analysis.get_json()
        self.assertFalse(first_data["cached"])
        self.assertEqual(first_data["model_name"], "fake-kimi")
        self.assertEqual(len(calls), 1)

        # Second analysis call hits SQLite cache without calling analyzer again
        second_analysis = client.post(
            f"/api/poems/{poem_id}/analysis",
            json={"round_id": round_id},
        )
        self.assertEqual(second_analysis.status_code, 200)
        second_data = second_analysis.get_json()
        self.assertTrue(second_data["cached"])
        self.assertEqual(second_data["overall_arc"], first_data["overall_arc"])
        self.assertEqual(len(calls), 1)

        # force_refresh=True bypasses cache and updates it
        refreshed = client.post(
            f"/api/poems/{poem_id}/analysis",
            json={"round_id": round_id, "force_refresh": True},
        )
        self.assertEqual(refreshed.status_code, 200)
        self.assertFalse(refreshed.get_json()["cached"])
        self.assertEqual(len(calls), 2)

        # Stats endpoint reports has_analysis=True for analyzed poem, and blocks active unsubmitted poem
        stats_resp = client.get("/api/stats?group_by=poem&recited_only=1").get_json()
        self.assertEqual(len(stats_resp["items"]), 1)
        self.assertTrue(stats_resp["items"][0]["has_analysis"])

        next_round = client.get(f"/api/poems/random?exclude={poem_id}").get_json()
        other_poem_id = next_round["id"]
        next_round_id = next_round["round_id"]

        # From stats panel: viewing analysis of previously recited poem succeeds while another poem is active
        from_stats_ok = client.post(
            f"/api/poems/{poem_id}/analysis",
            json={"active_round_id": next_round_id},
        )
        self.assertEqual(from_stats_ok.status_code, 200)
        self.assertTrue(from_stats_ok.get_json()["cached"])

        # From stats panel: viewing analysis of the currently active unsubmitted poem is blocked (403)
        from_stats_blocked = client.post(
            f"/api/poems/{other_poem_id}/analysis",
            json={"active_round_id": next_round_id},
        )
        self.assertEqual(from_stats_blocked.status_code, 403)

    def test_basic_auth_when_password_configured(self):
        app = create_app(poems_path=POEMS_FILE, auth_user="poem", auth_password="secret")
        app.config["TESTING"] = True
        client = app.test_client()

        # Health endpoint stays open for Docker HEALTHCHECK
        self.assertEqual(client.get("/api/health").status_code, 200)

        # Unauthenticated requests are rejected with WWW-Authenticate
        for path in ("/", "/api/poems/random"):
            resp = client.get(path)
            self.assertEqual(resp.status_code, 401)
            self.assertIn("Basic", resp.headers.get("WWW-Authenticate", ""))

        def _basic_header(user: str, password: str) -> dict[str, str]:
            token = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
            return {"Authorization": f"Basic {token}"}

        # Wrong credentials (including non-ASCII) are rejected
        self.assertEqual(client.get("/", headers=_basic_header("poem", "wrong")).status_code, 401)
        self.assertEqual(client.get("/", headers=_basic_header("other", "secret")).status_code, 401)
        self.assertEqual(client.get("/", headers=_basic_header("poem", "错误密码")).status_code, 401)

        # Valid credentials succeed
        self.assertEqual(client.get("/", headers=_basic_header("poem", "secret")).status_code, 200)
        self.assertEqual(
            client.get("/api/poems/random", headers=_basic_header("poem", "secret")).status_code,
            200,
        )


class TestKimiPoemAnalyzer(unittest.TestCase):
    def test_missing_api_key_raises_config_error(self):
        poem = Poem(id=1, header="测试 【唐】甲", text="第一句\n第二句", title="测试", dynasty="唐", author="甲")
        analyzer = KimiPoemAnalyzer(api_key="")
        with patch.dict("os.environ", {}, clear=True), patch(
            "poem_reciter.analyzer.load_dotenv_if_present"
        ):
            with self.assertRaises(AnalysisConfigError):
                analyzer.analyze(poem)

    def test_kimi_analyzer_parses_structured_json_and_aligns_lines(self):
        poem = Poem(
            id=1,
            header="登鹳雀楼 【唐】王之涣",
            text="白日依山尽\n黄河入海流\n欲穷千里目\n更上一层楼",
            title="登鹳雀楼",
            dynasty="唐",
            author="王之涣",
        )
        fake_api_response = {
            "model": "kimi-k3.1-pro-highspeed",
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "overall_arc": "前两句写登楼所见壮阔山河，后两句由景入理道出进取哲思。",
                                "lines": [
                                    {"line_number": 1, "meaning": "夕阳依傍群山缓缓沉落", "memory_anchor": "远景俯瞰，白日对黄河"},
                                    {"line_number": 2, "meaning": "滔滔黄河奔腾流入大海", "memory_anchor": "山尽对海流，空间极度开阔"},
                                    {"line_number": 3, "meaning": "想要看尽千里之外的风光", "memory_anchor": "由写景转入主观愿望"},
                                    {"line_number": 4, "meaning": "就要再登上一层高楼", "memory_anchor": "千里目对一层楼，千古哲理收束"},
                                ],
                            },
                            ensure_ascii=False,
                        )
                    }
                }
            ],
        }

        analyzer = KimiPoemAnalyzer(api_key="sk-test-key")
        with patch.object(analyzer, "_post_chat_completions", return_value=fake_api_response) as mock_post:
            overall_arc, line_analyses, model_name = analyzer.analyze(poem)

        self.assertEqual(model_name, "kimi-k3.1-pro-highspeed")
        self.assertIn("由景入理", overall_arc)
        self.assertEqual(len(line_analyses), 4)
        self.assertEqual(line_analyses[0].text, "白日依山尽")
        self.assertEqual(line_analyses[3].memory_anchor, "千里目对一层楼，千古哲理收束")

        called_url, called_key, called_payload = mock_post.call_args[0]
        self.assertEqual(called_url, "https://api.moonshot.cn/v1/chat/completions")
        self.assertEqual(called_key, "sk-test-key")
        self.assertEqual(called_payload["response_format"], {"type": "json_object"})
        self.assertEqual(called_payload["reasoning_effort"], "low")
        self.assertTrue(called_payload["stream"])
        self.assertNotIn("temperature", called_payload)

    def test_consume_sse_stream_reassembles_chunks_ignoring_reasoning_deltas(self):
        sse_lines = [
            line.encode("utf-8")
            for line in [
                'data: {"model":"kimi-k3.1-pro-highspeed","choices":[{"delta":{"reasoning_content":"thinking..."}}]}\n',
                "\n",
                'data: {"model":"kimi-k3.1-pro-highspeed","choices":[{"delta":{"content":"{\\"overall_arc\\": \\"脉络\\","}}]}\n',
                'data: {"model":"kimi-k3.1-pro-highspeed","choices":[{"delta":{"content":" \\"lines\\": []}"},"finish_reason":"stop"}]}\n',
                "data: [DONE]\n",
            ]
        ]
        assembled = KimiPoemAnalyzer._consume_sse_stream(sse_lines, "fallback-model")
        self.assertEqual(assembled["model"], "kimi-k3.1-pro-highspeed")
        self.assertEqual(
            assembled["choices"][0]["message"]["content"],
            '{"overall_arc": "脉络", "lines": []}',
        )


if __name__ == "__main__":
    unittest.main()
