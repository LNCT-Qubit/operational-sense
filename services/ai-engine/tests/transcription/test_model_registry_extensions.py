"""Unit tests for extended Whisper model registry, backends, caching, and B3 benchmarking.

All tests are mocked/offline so they never download large model weights.
"""
from __future__ import annotations

import builtins
import json
import os
import sys
import types
from pathlib import Path
from typing import Any

import pytest

import app.transcription.whisper_provider as wp
from app.transcription.config import (
    HINGLISH_DEFAULT_QUALITY,
    HINGLISH_MODELS,
    TRANSCRIPTION_MODELS,
    TranscriptionConfig,
)
from app.transcription.exceptions import ModelInitializationError
from app.transcription.interface import get_service, reset_service
from app.transcription.models import TranscriptionError, TranscriptionRequest, TranscriptionStatus
from app.transcription.transcription_service import TranscriptionService
from app.transcription.whisper_provider import (
    WhisperProvider,
    clear_model_cache,
    get_model_cache_status,
    release_unused_models,
)

_AI_ENGINE_ROOT = Path(__file__).resolve().parents[2]


def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("TRANSCRIPTION_"):
            monkeypatch.delenv(key, raising=False)


class _FakeRecorder:
    def __init__(self) -> None:
        self.init_calls: list[tuple[tuple, dict]] = []
        self.transcribe_calls: list[tuple[tuple, dict]] = []
        self.fail_models: set[str] = set()


@pytest.fixture
def fake_fw(monkeypatch: pytest.MonkeyPatch) -> _FakeRecorder:
    rec = _FakeRecorder()

    class FakeWhisperModel:
        def __init__(self, target: str, **kwargs: Any) -> None:
            if target in rec.fail_models:
                raise RuntimeError(f"missing weights at /private/{target}")
            rec.init_calls.append(((target,), kwargs))

        def transcribe(self, audio: Any, **kwargs: Any):
            rec.transcribe_calls.append(((audio,), kwargs))
            seg = types.SimpleNamespace(
                start=0.0,
                end=1.5,
                text=" Pump ka mechanical seal leak ho raha hai",
                avg_logprob=-0.12,
                no_speech_prob=0.01,
            )
            info = types.SimpleNamespace(language="en", language_probability=0.95, duration=1.5)
            return iter([seg]), info

    module = types.ModuleType("faster_whisper")
    module.WhisperModel = FakeWhisperModel  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    clear_model_cache()
    yield rec
    clear_model_cache()


class TestExistingModelsPreserved:
    def test_fast_and_accurate_and_default_remain_unchanged(self) -> None:
        assert HINGLISH_MODELS["fast"] == "MSpider3/whisper-hindi2hinglish-swift-ct2"
        assert HINGLISH_MODELS["accurate"] == "Hub84/faster-whisper-hinglish-prime"
        assert HINGLISH_DEFAULT_QUALITY == "accurate"

        default_cfg = TranscriptionConfig()
        assert default_cfg.model_name == "tiny"
        assert default_cfg.profile == "default"
        assert default_cfg.language is None

    def test_env_example_keeps_hinglish_fast_default(self) -> None:
        env_text = (_AI_ENGINE_ROOT / ".env.example").read_text(encoding="utf-8")
        assert "TRANSCRIPTION_PROFILE=hinglish" in env_text
        assert "TRANSCRIPTION_HINGLISH_QUALITY=fast" in env_text


class TestExtendedModelRegistry:
    @pytest.mark.parametrize(
        ("quality", "expected_id", "expected_backend", "expected_sub", "expected_lang", "expected_exp"),
        [
            ("fast", "MSpider3/whisper-hindi2hinglish-swift-ct2", "faster_whisper", None, "en", False),
            ("accurate", "Hub84/faster-whisper-hinglish-prime", "faster_whisper", None, "en", False),
            ("base_hinglish", "abhishekgautamm/whisper-base-hinglish", "faster_whisper", "ct2/int8", "en", False),
            ("small", "small", "faster_whisper", None, "en", False),
            ("medium", "medium", "faster_whisper", None, "en", True),
            ("large_v3_turbo", "deepdml/faster-whisper-large-v3-turbo-ct2", "faster_whisper", None, "en", True),
            ("large_v3_turbo_hinglish", "Deepro713/whisper-large-v3-turbo-hinglish", "transformers", None, None, True),
        ],
    )
    def test_each_quality_resolves_intended_spec_and_env(
        self,
        monkeypatch: pytest.MonkeyPatch,
        quality: str,
        expected_id: str,
        expected_backend: str,
        expected_sub: str | None,
        expected_lang: str | None,
        expected_exp: bool,
    ) -> None:
        _clean_env(monkeypatch)
        monkeypatch.setenv("TRANSCRIPTION_PROFILE", "hinglish")
        monkeypatch.setenv("TRANSCRIPTION_HINGLISH_QUALITY", quality)
        cfg = TranscriptionConfig.from_env()
        assert cfg.model_name == expected_id
        assert cfg.backend == expected_backend
        assert cfg.model_subdirectory == expected_sub
        assert cfg.language == expected_lang
        assert cfg.experimental is expected_exp
        assert TRANSCRIPTION_MODELS[quality].model_id == expected_id

    def test_base_hinglish_sets_without_timestamps_and_roman_settings(self) -> None:
        cfg = TranscriptionConfig.hinglish("base_hinglish")
        assert cfg.without_timestamps is True
        assert cfg.task == "transcribe"
        assert cfg.language == "en"
        assert cfg.compute_type == "int8"

    def test_invalid_profile_and_quality_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clean_env(monkeypatch)
        monkeypatch.setenv("TRANSCRIPTION_PROFILE", "invalid_prof")
        with pytest.raises(ValueError, match="Unsupported profile"):
            TranscriptionConfig.from_env()

        _clean_env(monkeypatch)
        monkeypatch.setenv("TRANSCRIPTION_PROFILE", "hinglish")
        monkeypatch.setenv("TRANSCRIPTION_HINGLISH_QUALITY", "nonexistent_q")
        with pytest.raises(ValueError, match="Unknown Hinglish quality"):
            TranscriptionConfig.from_env()

    def test_manual_model_override_drops_previous_subdirectory(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clean_env(monkeypatch)
        monkeypatch.setenv("TRANSCRIPTION_PROFILE", "hinglish")
        monkeypatch.setenv("TRANSCRIPTION_HINGLISH_QUALITY", "base_hinglish")
        monkeypatch.setenv("TRANSCRIPTION_MODEL_NAME", "base")
        cfg = TranscriptionConfig.from_env()
        assert cfg.model_name == "base"
        assert cfg.model_subdirectory is None
        assert cfg.backend == "faster_whisper"


class TestLazyLoadingSwitchingAndFailures:
    def test_lazy_loading_and_model_switching_release(self, fake_fw: _FakeRecorder, monkeypatch: pytest.MonkeyPatch) -> None:
        _clean_env(monkeypatch)
        monkeypatch.setenv("TRANSCRIPTION_SINGLE_MODEL_CACHE", "true")
        p1 = WhisperProvider(TranscriptionConfig.hinglish("fast"))
        assert not p1.is_model_loaded()
        p1._load_model()
        assert p1.is_model_loaded()

        p2 = WhisperProvider(TranscriptionConfig.hinglish("small"))
        p2._load_model()
        assert not p1.is_model_loaded()
        assert p2.is_model_loaded()
        assert len(fake_fw.init_calls) == 2

        assert release_unused_models(keep_key=p2._cache_key) == 0
        assert clear_model_cache() == 1
        assert not p2.is_model_loaded()

    def test_subdirectory_resolution_and_missing_files_fail_closed(
        self, fake_fw: _FakeRecorder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        snap = tmp_path / "snap"
        ct2 = snap / "ct2" / "int8"
        ct2.mkdir(parents=True)
        (ct2 / "model.bin").write_bytes(b"fake")
        (ct2 / "config.json").write_text("{}", encoding="utf-8")
        (ct2 / "vocabulary.txt").write_text("a\n", encoding="utf-8")

        fake_hf = types.ModuleType("huggingface_hub")
        fake_hf.snapshot_download = lambda **kw: str(snap)  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hf)

        cfg = TranscriptionConfig.hinglish("base_hinglish", local_files_only=True)
        status = get_model_cache_status(cfg)
        assert status["status"] == "CACHED"

        prov = WhisperProvider(cfg)
        prov._load_model()
        args, kwargs = fake_fw.init_calls[0]
        assert Path(args[0]) == ct2
        assert kwargs["compute_type"] == "int8"

        # Now test missing model.bin fails closed without fallback
        clear_model_cache()
        (ct2 / "model.bin").unlink()
        assert get_model_cache_status(cfg)["status"] == "NOT_CACHED"
        with pytest.raises(ModelInitializationError, match="incomplete or not cached"):
            WhisperProvider(cfg)._load_model()

    def test_no_silent_fallback_when_accurate_fails(self, fake_fw: _FakeRecorder, tmp_path: Path) -> None:
        wav = tmp_path / "clip.wav"
        import wave

        with wave.open(str(wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x00" * 16000)

        cfg = TranscriptionConfig.hinglish("accurate", local_files_only=True)
        fake_fw.fail_models.add(cfg.model_name)
        svc = TranscriptionService(config=cfg)
        res = svc.transcribe(TranscriptionRequest(audio_path=str(wav)))
        assert res.status == TranscriptionStatus.FAILED
        assert res.error_code == TranscriptionError.MODEL_INIT_FAILURE
        assert res.model_name == "Hub84/faster-whisper-hinglish-prime"

    def test_transformers_backend_unavailable_fails_cleanly(self, monkeypatch: pytest.MonkeyPatch) -> None:
        real_import = builtins.__import__

        def fake_import(name: str, *args: Any, **kwargs: Any):
            if name in ("transformers", "torch"):
                raise ImportError(f"No module named {name}")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        cfg = TranscriptionConfig.hinglish("large_v3_turbo_hinglish", local_files_only=True)
        status = get_model_cache_status(cfg)
        assert status["status"] == "BACKEND_UNAVAILABLE"

        with pytest.raises(ModelInitializationError, match="transformers"):
            WhisperProvider(cfg)._load_model()

    def test_cpu_threads_hotwords_and_repetition_kwargs_forwarded(
        self, fake_fw: _FakeRecorder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        snap = tmp_path / "snap"
        ct2 = snap / "ct2" / "int8"
        ct2.mkdir(parents=True)
        (ct2 / "model.bin").write_bytes(b"fake")
        (ct2 / "config.json").write_text("{}", encoding="utf-8")
        (ct2 / "vocabulary.txt").write_text("a\n", encoding="utf-8")
        fake_hf = types.ModuleType("huggingface_hub")
        fake_hf.snapshot_download = lambda **kw: str(snap)  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hf)

        cfg = TranscriptionConfig.hinglish(
            "base_hinglish",
            cpu_threads=6,
            num_workers=1,
            hotwords="pump mechanical seal",
            repetition_penalty=1.1,
            no_repeat_ngram_size=3,
        )
        prov = WhisperProvider(cfg)
        prov.transcribe("clip.wav")
        _, init_kw = fake_fw.init_calls[0]
        _, trans_kw = fake_fw.transcribe_calls[0]
        assert init_kw["cpu_threads"] == 6
        assert "num_workers" not in init_kw
        assert trans_kw["without_timestamps"] is True
        assert trans_kw["hotwords"] == "pump mechanical seal"
        assert trans_kw["repetition_penalty"] == 1.1
        assert trans_kw["no_repeat_ngram_size"] == 3
        assert trans_kw["language"] == "en"

    def test_http_interface_contract_preserved(self, fake_fw: _FakeRecorder, tmp_path: Path) -> None:
        reset_service()
        try:
            cfg = TranscriptionConfig.hinglish("fast")
            svc = get_service(cfg)
            assert not svc.is_ready()
            assert svc._config.model_name == "MSpider3/whisper-hindi2hinglish-swift-ct2"
        finally:
            reset_service()


class TestB3BenchmarkHelpers:
    def test_benchmark_metrics_and_uncached_status(self) -> None:
        scripts_dir = _AI_ENGINE_ROOT / "scripts"
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        import benchmark_b3_models as bm

        assert bm.classify_output_script("Pump ka seal leak hai") == ("roman", 1.0)
        lbl, score = bm.classify_output_script("पंप का सील leak hai")
        assert lbl in ("mixed", "devanagari") and score < 1.0
        assert bm.detect_hallucination_or_loop("pump ok", "paintis paintis paintis paintis paintis")
        assert not bm.detect_hallucination_or_loop("pump bearing garam hai", "pump bearing garam hai")

        matched, total, missed = bm.technical_term_metrics(
            "Centrifugal pump mechanical seal leakage",
            "Centrifugal bump mechanical seal leakage",
        )
        assert total == 3 and matched == 2 and missed == ["pump"]

        summary, rows = bm.evaluate_candidate(
            {
                "label": "accurate",
                "quality": "accurate",
                "config": TranscriptionConfig.hinglish("accurate", local_files_only=True),
            },
            [],
        )
        assert summary["evaluation_status"] in ("DOWNLOAD_REQUIRED", "MODEL_INIT_FAILURE", "EVALUATED")
        assert isinstance(rows, list)

    def test_human_review_csv_distinguishes_empty_from_missing_and_preserves_ref(
        self, tmp_path: Path
    ) -> None:
        scripts_dir = _AI_ENGINE_ROOT / "scripts"
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        import benchmark_b3_models as bm
        import csv

        items = [
            {
                "sample_id": "CLIP-1",
                "source_sample_id": "CLIP-1",
                "audio_file": "data/b3_noisy_eval/audio/high/CLIP-1.wav",
                "equipment_category": "Pump",
                "noise_condition": "high",
                "snr_db": 1.0,
                "duration_seconds": 5.0,
                "reference_status": "PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED",
                "reference_transcript": "Pump seal garam hai",
                "uncertain_words": ["file"],
                "review_status": "PENDING_ASHI_REVIEW",
            }
        ]
        summaries = [
            {"label": "fast", "evaluation_status": "EVALUATED"},
            {"label": "fast_prompted", "evaluation_status": "EVALUATED"},
            {"label": "tiny", "evaluation_status": "EVALUATED"},
        ]
        all_rows = [
            {
                "audio_clip_id": "CLIP-1",
                "model_profile": "fast",
                "predicted_transcript": "Pump seal garam hai",
                "status": "COMPLETED",
                "wer": 0.0,
                "hallucination_or_loop": False,
                "technical_terminology_errors": "",
            },
            {
                "audio_clip_id": "CLIP-1",
                "model_profile": "fast_prompted",
                "predicted_transcript": "",
                "status": "EMPTY",
                "wer": 1.0,
                "hallucination_or_loop": False,
                "technical_terminology_errors": "pump,seal",
            },
        ]
        out_csv = tmp_path / "review.csv"
        bm.write_human_review_csv(items, all_rows, summaries, out_csv)
        with out_csv.open(encoding="utf-8", newline="") as fh:
            written = list(csv.DictReader(fh))
        assert len(written) == 1
        row = written[0]
        assert row["current_reference_transcript"] == "Pump seal garam hai"
        assert row["reference_verification_status"] == "UNVERIFIED"
        assert row["pred_fast_prompted"] == "[EMPTY_OUTPUT]"
        assert row["pred_tiny"] == "[MISSING_PREDICTION]"
        assert "fast_prompted" in row["empty_output_models"]
        assert "tiny" in row["missing_prediction_models"]
        assert row["expected_ref_industrial_terms"] == "pump; seal"
        assert row["approved_human_transcript"] == ""
        assert row["reviewer_decision"] == ""
