from collections import OrderedDict
import hmac
import os
from pathlib import Path
import time
from typing import Optional
import uuid

from flask import Flask, jsonify, render_template, request

from poem_reciter.analyzer import (
    AnalysisConfigError,
    AnalysisUpstreamError,
    KimiPoemAnalyzer,
    PoemAnalyzer,
)
from poem_reciter.models import EvaluationResult
from poem_reciter.repository import FilePoemRepository, PoemRepository, extract_poem_chars
from poem_reciter.service import ReciterService
from poem_reciter.storage import StatsStore

DEFAULT_POEMS_PATH = Path(__file__).resolve().parent.parent / "Poems"
DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "poem_reciter.db"


def create_app(
    poems_path: Optional[str | Path] = None,
    repository: Optional[PoemRepository] = None,
    db_path: Optional[str | Path] = None,
    stats_store: Optional[StatsStore] = None,
    analyzer: Optional[PoemAnalyzer] = None,
    auth_user: Optional[str] = None,
    auth_password: Optional[str] = None,
) -> Flask:
    """Flask application factory."""
    app = Flask(__name__)

    resolved_auth_user = (
        auth_user if auth_user is not None else os.environ.get("POEM_RECITER_USER", "poem")
    ).strip() or "poem"
    resolved_auth_password = (
        auth_password if auth_password is not None else os.environ.get("POEM_RECITER_PASSWORD", "")
    ).strip()

    @app.before_request
    def require_basic_auth():
        if not resolved_auth_password or request.path == "/api/health":
            return None
        auth = request.authorization
        if (
            auth is not None
            and auth.type == "basic"
            and auth.username is not None
            and auth.password is not None
            and hmac.compare_digest(auth.username.encode("utf-8"), resolved_auth_user.encode("utf-8"))
            and hmac.compare_digest(auth.password.encode("utf-8"), resolved_auth_password.encode("utf-8"))
        ):
            return None
        response = jsonify({"error": "需要登录后访问 PoemReciter。"})
        response.status_code = 401
        response.headers["WWW-Authenticate"] = 'Basic realm="PoemReciter", charset="UTF-8"'
        return response

    if repository is None:
        resolved_path = poems_path or os.environ.get("POEMS_FILE_PATH", DEFAULT_POEMS_PATH)
        repository = FilePoemRepository(resolved_path)

    service = ReciterService(repository)
    poem_analyzer: PoemAnalyzer = analyzer if analyzer is not None else KimiPoemAnalyzer()
    app.config["RECITER_SERVICE"] = service
    app.config["POEM_ANALYZER"] = poem_analyzer

    explicit_store: Optional[StatsStore] = stats_store
    if explicit_store is None and db_path is not None:
        explicit_store = StatsStore(db_path)
        explicit_store.sync_poems(service.get_all_poems())

    lazy_store_cache: dict[str, StatsStore] = {}
    last_recorded_stats: dict[int, dict] = {}
    active_rounds: OrderedDict[str, dict] = OrderedDict()
    max_tracked_rounds = 500

    def get_store() -> StatsStore:
        if explicit_store is not None:
            return explicit_store
        mode = "testing" if app.config.get("TESTING") else "default"
        if mode not in lazy_store_cache:
            target_db = (
                ":memory:"
                if mode == "testing"
                else os.environ.get("POEM_RECITER_DB_PATH", DEFAULT_DB_PATH)
            )
            store = StatsStore(target_db)
            store.sync_poems(service.get_all_poems())
            lazy_store_cache[mode] = store
            app.config["STATS_STORE"] = store
        return lazy_store_cache[mode]

    if explicit_store is not None:
        app.config["STATS_STORE"] = explicit_store

    def _on_attempt(result: EvaluationResult) -> None:
        store = get_store()
        last_recorded_stats[result.poem_id] = store.record_attempt(result)

    service.register_attempt_listener(_on_attempt)

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/health")
    def health():
        return jsonify(
            {
                "status": "ok",
                "total_poems": len(service.get_all_poems()),
            }
        )

    @app.get("/api/poems/random")
    def random_poem():
        exclude_raw = request.args.get("exclude")
        exclude_id: Optional[int] = None
        if exclude_raw is not None:
            try:
                exclude_id = int(exclude_raw)
            except ValueError:
                return jsonify({"error": "Invalid 'exclude' parameter; must be an integer."}), 400

        poem = service.pick_random_poem(exclude_id=exclude_id)
        round_id = uuid.uuid4().hex
        active_rounds[round_id] = {
            "poem_id": poem.id,
            "hint_used": False,
            "submitted": False,
        }
        while len(active_rounds) > max_tracked_rounds:
            active_rounds.popitem(last=False)

        data = poem.to_prompt_dict()
        data["round_id"] = round_id
        data["char_count"] = len(extract_poem_chars(poem.text))
        data["poem_stats"] = get_store().get_poem_stats(poem.header)
        return jsonify(data)

    @app.post("/api/poems/<int:poem_id>/hint")
    def poem_hint(poem_id: int):
        payload = request.get_json(silent=True)
        if payload is not None and not isinstance(payload, dict):
            return jsonify({"error": "Request body must be a JSON object."}), 400

        round_id = payload.get("round_id") if isinstance(payload, dict) else None
        if round_id is not None:
            if not isinstance(round_id, str) or round_id not in active_rounds:
                return jsonify({"error": "Invalid or expired 'round_id'."}), 400
            round_state = active_rounds[round_id]
            if round_state["poem_id"] != poem_id:
                return jsonify({"error": "'round_id' does not match the requested poem."}), 400
            if round_state["submitted"]:
                return jsonify({"error": "当前诗词已提交核对，无法再使用提示。"}), 409
            if round_state["hint_used"]:
                return jsonify({"error": "每首诗最多只能使用一次提示。"}), 409

        try:
            hint = service.generate_hint(poem_id)
        except KeyError:
            return jsonify({"error": f"Poem {poem_id} not found."}), 404

        if round_id is not None:
            active_rounds[round_id]["hint_used"] = True

        return jsonify(hint.to_dict())

    @app.post("/api/poems/<int:poem_id>/check")
    def check_poem(poem_id: int):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or "answer" not in payload:
            return jsonify({"error": "Request JSON must include an 'answer' field."}), 400

        raw_answer = payload.get("answer", "")
        if not isinstance(raw_answer, str):
            return jsonify({"error": "'answer' must be a string."}), 400

        round_id = payload.get("round_id")
        if round_id is not None:
            if not isinstance(round_id, str) or round_id not in active_rounds:
                return jsonify({"error": "Invalid or expired 'round_id'."}), 400
            round_state = active_rounds[round_id]
            if round_state["poem_id"] != poem_id:
                return jsonify({"error": "'round_id' does not match the requested poem."}), 400
            if round_state["submitted"]:
                return jsonify({"error": "每首诗只能提交核对一次，请点击下一首继续。"}), 409

        try:
            result = service.evaluate(poem_id, raw_answer)
        except KeyError:
            return jsonify({"error": f"Poem {poem_id} not found."}), 404

        if round_id is not None:
            active_rounds[round_id]["submitted"] = True

        response_data = result.to_dict()
        poem_stats = last_recorded_stats.get(poem_id) or get_store().get_poem_stats(result.header)
        if poem_stats is not None:
            response_data["poem_stats"] = poem_stats
        return jsonify(response_data)

    @app.post("/api/poems/<int:poem_id>/analysis")
    def analyze_poem(poem_id: int):
        payload = request.get_json(silent=True)
        if payload is not None and not isinstance(payload, dict):
            return jsonify({"error": "Request body must be a JSON object."}), 400

        body = payload or {}
        round_id = body.get("round_id")
        if round_id is not None:
            if not isinstance(round_id, str) or round_id not in active_rounds:
                return jsonify({"error": "Invalid or expired 'round_id'."}), 400
            round_state = active_rounds[round_id]
            if round_state["poem_id"] != poem_id:
                return jsonify({"error": "'round_id' does not match the requested poem."}), 400
            if not round_state["submitted"]:
                return jsonify({"error": "请先提交本轮背诵核对后再查看逐句剖析解读。"}), 403

        active_round_id = body.get("active_round_id")
        if isinstance(active_round_id, str) and active_round_id in active_rounds:
            active_state = active_rounds[active_round_id]
            if active_state["poem_id"] == poem_id and not active_state["submitted"]:
                return jsonify({"error": "当前正在背诵此诗，请先提交本轮核对后再查看逐句剖析解读。"}), 403

        poem = service.get_poem(poem_id)
        if poem is None:
            return jsonify({"error": f"Poem {poem_id} not found."}), 404

        force_refresh = bool(body.get("force_refresh", False))
        source = "round" if round_id is not None else "stats"
        store = get_store()
        started_at = time.perf_counter()

        if not force_refresh:
            cached_analysis = store.get_poem_analysis(poem.header)
            if cached_analysis is not None:
                elapsed = time.perf_counter() - started_at
                app.logger.info(
                    "[analysis] poem_id=%s header=%r source=%s cache_hit=True elapsed=%.3fs",
                    poem_id,
                    poem.header,
                    source,
                    elapsed,
                )
                return jsonify(cached_analysis.to_dict())

        app.logger.info(
            "[analysis] poem_id=%s header=%r source=%s force_refresh=%s requesting Kimi...",
            poem_id,
            poem.header,
            source,
            force_refresh,
        )
        try:
            overall_arc, line_analyses, model_name = poem_analyzer.analyze(poem)
        except AnalysisConfigError as exc:
            elapsed = time.perf_counter() - started_at
            app.logger.warning(
                "[analysis] poem_id=%s header=%r source=%s config_error elapsed=%.2fs err=%s",
                poem_id,
                poem.header,
                source,
                elapsed,
                exc,
            )
            return jsonify({"error": str(exc)}), 503
        except AnalysisUpstreamError as exc:
            elapsed = time.perf_counter() - started_at
            app.logger.warning(
                "[analysis] poem_id=%s header=%r source=%s upstream_error elapsed=%.2fs err=%s",
                poem_id,
                poem.header,
                source,
                elapsed,
                exc,
            )
            return jsonify({"error": str(exc)}), 502

        saved_analysis = store.save_poem_analysis(
            header=poem.header,
            poem_text=poem.text,
            overall_arc=overall_arc,
            lines=line_analyses,
            model_name=model_name,
        )
        elapsed = time.perf_counter() - started_at
        app.logger.info(
            "[analysis] poem_id=%s header=%r source=%s model=%s saved elapsed=%.2fs",
            poem_id,
            poem.header,
            source,
            model_name,
            elapsed,
        )
        return jsonify(saved_analysis.to_dict())

    @app.get("/api/stats")
    def get_stats():
        group_by = request.args.get("group_by", "poem").strip().lower()
        if group_by not in ("poem", "author", "dynasty"):
            return (
                jsonify({"error": "Invalid 'group_by' parameter; must be 'poem', 'author', or 'dynasty'."}),
                400,
            )

        recited_only_raw = request.args.get("recited_only", "false").strip().lower()
        recited_only = recited_only_raw in ("1", "true", "yes")

        stats = get_store().get_aggregated_stats(group_by=group_by, recited_only=recited_only)
        return jsonify(stats)

    return app

