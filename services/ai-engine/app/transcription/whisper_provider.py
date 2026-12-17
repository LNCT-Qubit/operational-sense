"""
US-05 – Whisper Speech-to-Text Integration
faster-whisper model provider for the transcription subsystem.

:class:`WhisperProvider` owns the lifecycle of the underlying
``faster_whisper.WhisperModel`` instance.  A module-level cache ensures that
the same model is not loaded more than once per process, regardless of how
many :class:`WhisperProvider` instances are created with the same
configuration.

Thread safety
-------------
Model loading is guarded by a per-model ``threading.Lock`` so that
concurrent callers do not each trigger a redundant (and expensive) load.
Inference itself is *not* serialised; the WhisperModel transcribe method is
re-entrant for read-only use.
"""
from __future__ import annotations

import gc
import logging
import os
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional, Tuple

from app.transcription.config import TranscriptionConfig
from app.transcription.exceptions import InferenceError, ModelInitializationError

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Module-level model cache
# ---------------------------------------------------------------------------

# Maps a cache key (model_name + device + compute_type) to a loaded model.
_model_cache: dict[str, object] = {}

# Per-key lock prevents simultaneous load attempts for the same model.
_cache_locks: dict[str, threading.Lock] = {}
_registry_lock = threading.Lock()


def _get_lock(key: str) -> threading.Lock:
    """Return (or create) the per-model threading.Lock for *key*."""
    with _registry_lock:
        if key not in _cache_locks:
            _cache_locks[key] = threading.Lock()
        return _cache_locks[key]


def _build_cache_key(config: TranscriptionConfig) -> str:
    return (
        f"{config.backend}::{config.model_name}::{config.model_subdirectory or ''}"
        f"::{config.device}::{config.compute_type}::{config.cpu_threads}::{config.num_workers}"
        f"::{config.model_dir or ''}::{int(config.local_files_only)}"
    )


def release_unused_models(keep_key: Optional[str] = None) -> int:
    """Release cached model instances except *keep_key* (or all when ``None``)."""
    evicted = 0
    with _registry_lock:
        keys = [k for k in _model_cache if k != keep_key]
        for k in keys:
            _model_cache.pop(k, None)
            evicted += 1
    if evicted:
        gc.collect()
        logger.info("Released %d unused Whisper model(s) from cache.", evicted)
    return evicted


def clear_model_cache() -> int:
    """Unload all cached models and trigger garbage collection."""
    return release_unused_models(keep_key=None)


def _hf_repo_for_model_name(model_name: str) -> Optional[str]:
    if "/" in model_name:
        return model_name
    try:
        from faster_whisper.utils import _MODELS  # type: ignore[import]

        if model_name in _MODELS:
            return str(_MODELS[model_name])
    except Exception:  # noqa: BLE001
        pass
    if model_name in ("tiny", "base", "small", "medium", "large-v2", "large-v3"):
        return f"Systran/faster-whisper-{model_name}"
    return None


def _has_complete_ct2_files(directory: Path) -> bool:
    if not directory.is_dir():
        return False
    has_weights = (directory / "model.bin").is_file()
    has_config = (directory / "config.json").is_file()
    has_vocab = (directory / "vocabulary.txt").is_file() or (directory / "vocabulary.json").is_file()
    return has_weights and has_config and has_vocab


def get_model_cache_status(config: TranscriptionConfig) -> dict[str, Any]:
    """Inspect cache/backend availability for *config* without downloading weights."""
    cache_key = _build_cache_key(config)
    loaded = cache_key in _model_cache

    if config.backend == "transformers":
        try:
            import torch  # type: ignore[import]  # noqa: F401
            import transformers  # type: ignore[import]  # noqa: F401
        except ImportError:
            return {
                "status": "BACKEND_UNAVAILABLE",
                "loaded_in_memory": loaded,
                "backend": config.backend,
                "model_id": config.model_name,
                "subdirectory": config.model_subdirectory,
                "detail": "Optional 'transformers' and 'torch' packages are not installed.",
            }

    local_path = Path(config.model_name)
    if local_path.is_dir():
        target = local_path / config.model_subdirectory if config.model_subdirectory else local_path
        ok = _has_complete_ct2_files(target) if config.backend == "faster_whisper" else any(target.glob("*.safetensors"))
        return {
            "status": "CACHED" if ok else "NOT_CACHED",
            "loaded_in_memory": loaded,
            "backend": config.backend,
            "model_id": config.model_name,
            "subdirectory": config.model_subdirectory,
        }

    repo_id = _hf_repo_for_model_name(config.model_name)
    if repo_id is None:
        return {
            "status": "UNKNOWN",
            "loaded_in_memory": loaded,
            "backend": config.backend,
            "model_id": config.model_name,
            "subdirectory": config.model_subdirectory,
        }

    try:
        if config.backend == "faster_whisper" and not config.model_subdirectory:
            try:
                from faster_whisper.utils import download_model  # type: ignore[import]

                dl_kwargs: dict[str, Any] = {"local_files_only": True}
                if config.model_dir:
                    dl_kwargs["cache_dir"] = config.model_dir
                snap_dir = Path(download_model(config.model_name, **dl_kwargs))
                ok = _has_complete_ct2_files(snap_dir)
                return {
                    "status": "CACHED" if ok else "NOT_CACHED",
                    "loaded_in_memory": loaded,
                    "backend": config.backend,
                    "model_id": config.model_name,
                    "subdirectory": config.model_subdirectory,
                }
            except ImportError:
                pass

        from huggingface_hub import snapshot_download  # type: ignore[import]

        kwargs: dict[str, Any] = {
            "repo_id": repo_id,
            "local_files_only": True,
        }
        if config.model_dir:
            kwargs["cache_dir"] = config.model_dir
        if config.model_subdirectory:
            kwargs["allow_patterns"] = [f"{config.model_subdirectory}/*"]
        snap_dir = Path(snapshot_download(**kwargs))
        target = snap_dir / config.model_subdirectory if config.model_subdirectory else snap_dir
        if config.backend == "faster_whisper":
            ok = _has_complete_ct2_files(target)
        else:
            ok = (target / "config.json").is_file() and (
                any(target.glob("*.safetensors")) or any(target.glob("*.bin"))
            )
        return {
            "status": "CACHED" if ok else "NOT_CACHED",
            "loaded_in_memory": loaded,
            "backend": config.backend,
            "model_id": config.model_name,
            "subdirectory": config.model_subdirectory,
        }
    except Exception:  # noqa: BLE001
        return {
            "status": "NOT_CACHED",
            "loaded_in_memory": loaded,
            "backend": config.backend,
            "model_id": config.model_name,
            "subdirectory": config.model_subdirectory,
        }


class _TransformersWhisperAdapter:
    """Lazy CPU-only Hugging Face Transformers wrapper for experimental Whisper models."""

    def __init__(self, config: TranscriptionConfig) -> None:
        self._config = config
        try:
            import torch  # type: ignore[import]
            from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor  # type: ignore[import]
        except ImportError:
            raise ModelInitializationError(
                model_name=config.model_name,
                detail=(
                    "The 'transformers' and 'torch' packages are required for backend='transformers'. "
                    "Install optional dependencies before enabling this experimental model."
                ),
            )

        if config.cpu_threads > 0:
            try:
                torch.set_num_threads(config.cpu_threads)
            except Exception:  # noqa: BLE001
                pass

        load_kwargs: dict[str, Any] = {
            "local_files_only": config.local_files_only,
            "low_cpu_mem_usage": True,
        }
        if config.model_dir:
            load_kwargs["cache_dir"] = config.model_dir

        try:
            self._torch = torch
            self._processor = AutoProcessor.from_pretrained(config.model_name, **load_kwargs)
            self._model = AutoModelForSpeechSeq2Seq.from_pretrained(config.model_name, **load_kwargs)
            self._model.to("cpu")
            self._model.eval()
        except Exception:  # noqa: BLE001
            raise ModelInitializationError(
                model_name=config.model_name,
                detail=(
                    "Transformers Whisper model weights could not be loaded. "
                    "Ensure weights are cached locally when offline mode is active."
                ),
            )

    def transcribe(self, audio_input: Any, **kwargs: Any) -> tuple[list[Any], Any]:
        import numpy as np  # type: ignore[import]
        import soundfile as sf  # type: ignore[import]

        if isinstance(audio_input, (str, os.PathLike)):
            waveform, sr = sf.read(str(audio_input), dtype="float32")
            if getattr(waveform, "ndim", 1) > 1:
                waveform = waveform.mean(axis=1)
        else:
            waveform = np.asarray(audio_input, dtype=np.float32)
            sr = 16000

        duration = float(len(waveform)) / float(sr) if sr else 0.0
        inputs = self._processor(waveform, sampling_rate=sr, return_tensors="pt")
        gen_kwargs: dict[str, Any] = {
            "max_new_tokens": 256,
            "task": kwargs.get("task", "transcribe"),
        }
        lang = kwargs.get("language")
        if lang:
            gen_kwargs["language"] = lang

        with self._torch.no_grad():
            predicted_ids = self._model.generate(inputs["input_features"], **gen_kwargs)
        text = self._processor.batch_decode(predicted_ids, skip_special_tokens=True)[0].strip()
        segments = [SimpleNamespace(start=0.0, end=duration, text=text, avg_logprob=None, no_speech_prob=None)] if text else []
        info = SimpleNamespace(language=lang or "unknown", language_probability=None, duration=duration)
        return segments, info


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------


class WhisperProvider:
    """Wraps a ``faster_whisper.WhisperModel`` with caching and error handling.

    Parameters
    ----------
    config:
        :class:`~app.transcription.config.TranscriptionConfig` that specifies
        which model to load and how to run inference.
    """

    def __init__(self, config: TranscriptionConfig) -> None:
        self._config = config
        self._cache_key = _build_cache_key(config)

    # ------------------------------------------------------------------
    # Model management
    # ------------------------------------------------------------------

    def _resolve_faster_whisper_target(self) -> str:
        """Resolve local CTranslate2 subdirectory when configured (e.g. 'ct2/int8')."""
        sub = self._config.model_subdirectory
        if not sub:
            return self._config.model_name

        local_dir = Path(self._config.model_name)
        if local_dir.is_dir():
            target = local_dir / sub
            if not _has_complete_ct2_files(target):
                raise ModelInitializationError(
                    model_name=self._config.model_name,
                    detail="Configured CTranslate2 subdirectory is missing required model files.",
                )
            return str(target)

        try:
            from huggingface_hub import snapshot_download  # type: ignore[import]

            dl_kwargs: dict[str, Any] = {
                "repo_id": self._config.model_name,
                "allow_patterns": [f"{sub}/*"],
                "local_files_only": self._config.local_files_only,
            }
            if self._config.model_dir:
                dl_kwargs["cache_dir"] = self._config.model_dir
            snap_dir = Path(snapshot_download(**dl_kwargs))
        except ImportError:
            raise ModelInitializationError(
                model_name=self._config.model_name,
                detail="The 'huggingface_hub' package is required to resolve model subdirectories.",
            )
        except Exception:  # noqa: BLE001
            raise ModelInitializationError(
                model_name=self._config.model_name,
                detail=(
                    "Model weights could not be resolved from local cache. "
                    "Download the model first or disable offline mode."
                ),
            )

        target = snap_dir / sub
        if not _has_complete_ct2_files(target):
            raise ModelInitializationError(
                model_name=self._config.model_name,
                detail=(
                    "Model subdirectory weights are incomplete or not cached locally. "
                    "Download the CTranslate2 subdirectory before running offline."
                ),
            )
        return str(target)

    def _load_model(self) -> object:
        """Return a cached backend model instance, loading it lazily if necessary.

        Returns
        -------
        object
            Loaded ``WhisperModel`` or ``_TransformersWhisperAdapter`` ready for inference.

        Raises
        ------
        ModelInitializationError
            If the model cannot be loaded for any reason.
        """
        lock = _get_lock(self._cache_key)
        with lock:
            if self._cache_key in _model_cache:
                logger.debug(
                    "Using cached Whisper model: %s", self._config.model_name
                )
                return _model_cache[self._cache_key]

            single_cache = os.environ.get("TRANSCRIPTION_SINGLE_MODEL_CACHE", "").strip().lower() in (
                "1", "true", "yes", "on"
            )
            if single_cache and _model_cache:
                for k in list(_model_cache):
                    if k != self._cache_key:
                        _model_cache.pop(k, None)
                gc.collect()

            logger.info(
                "Loading Whisper model '%s' (backend=%s) on %s (%s)…",
                self._config.model_name,
                self._config.backend,
                self._config.device,
                self._config.compute_type,
            )

            if self._config.backend == "transformers":
                model: object = _TransformersWhisperAdapter(self._config)
                _model_cache[self._cache_key] = model
                logger.info(
                    "Transformers Whisper model '%s' loaded and cached.", self._config.model_name
                )
                return model

            try:
                from faster_whisper import WhisperModel  # type: ignore[import]

                model_target = self._resolve_faster_whisper_target()
                model_kwargs: dict[str, Any] = dict(
                    device=self._config.device,
                    compute_type=self._config.compute_type,
                )
                if self._config.cpu_threads > 0:
                    model_kwargs["cpu_threads"] = self._config.cpu_threads
                if self._config.num_workers > 1:
                    model_kwargs["num_workers"] = self._config.num_workers
                if self._config.model_dir:
                    model_kwargs["download_root"] = self._config.model_dir
                if self._config.local_files_only:
                    model_kwargs["local_files_only"] = True

                model = WhisperModel(model_target, **model_kwargs)
            except ModelInitializationError:
                raise
            except ImportError:
                raise ModelInitializationError(
                    model_name=self._config.model_name,
                    detail=(
                        "The 'faster-whisper' package is not installed. "
                        "Run: pip install faster-whisper==1.1.0"
                    ),
                )
            except Exception:  # noqa: BLE001
                # Intentionally do not forward the original exception message
                # (it may contain local path information).
                raise ModelInitializationError(
                    model_name=self._config.model_name,
                    detail="Model weights could not be loaded. "
                           "Ensure the model has been downloaded (first run "
                           "needs internet) and that the model name/path is correct.",
                )

            _model_cache[self._cache_key] = model
            logger.info(
                "Whisper model '%s' loaded and cached.", self._config.model_name
            )
            return model

    def is_model_loaded(self) -> bool:
        """Return ``True`` if the model for the current config is in cache.

        Does **not** attempt to load the model.
        """
        return self._cache_key in _model_cache

    # ------------------------------------------------------------------
    # Inference
    # ------------------------------------------------------------------

    def transcribe(
        self,
        audio_path: str,
        language: Optional[str] = None,
    ) -> Tuple[list, object]:
        """Run Whisper inference on *audio_path*.

        Parameters
        ----------
        audio_path:
            Path to a 16 kHz mono PCM WAV file (as prepared by
            :class:`~app.transcription.audio_decoder.AudioDecoder`).
        language:
            BCP-47 language code hint, or ``None`` for auto-detection.
            When ``None`` the value from ``config.language`` is used.

        Returns
        -------
        tuple[list[Segment], TranscriptionInfo]
            Raw faster-whisper return values.  The ``Segment`` objects are
            consumed by :class:`~app.transcription.transcription_service.TranscriptionService`.

        Raises
        ------
        ModelInitializationError
            If the model could not be loaded.
        InferenceError
            If inference raises for any reason.
        """
        model = self._load_model()

        effective_language = language if language is not None else self._config.language

        # Ingest prepared audio. Passing the audio waveform as a float32 numpy
        # array avoids faster-whisper's internal PyAV-based decode_audio(),
        # which fails on Python 3.14 / PyAV 19+ due to the removed
        # 'metadata_errors' parameter in av.open().
        audio_input: object = audio_path
        try:
            import math
            import numpy as np  # type: ignore[import]
            import soundfile as sf  # type: ignore[import]

            audio_data, _ = sf.read(audio_path, dtype="float32")
            if hasattr(audio_data, "ndim") and audio_data.ndim > 1:
                audio_data = (
                    audio_data.mean(axis=1)
                    if audio_data.shape[1] > 1
                    else audio_data[:, 0]
                )
            # Gently lift quiet speech (e.g. -30 dBFS recordings) toward -20 dBFS without amplifying silence or clipping.
            if len(audio_data) > 0:
                rms = float(np.sqrt(np.mean(np.square(audio_data, dtype=np.float64))))
                if rms > 0.0:
                    cur_db = 20.0 * math.log10(rms)
                    if -55.0 < cur_db < -20.0:
                        gain = 10.0 ** (min(12.0, -20.0 - cur_db) / 20.0)
                        peak = float(np.max(np.abs(audio_data)))
                        if peak > 0.0 and peak * gain > 0.95:
                            gain = 0.95 / peak
                        audio_data = (audio_data * gain).astype(np.float32)
            audio_input = audio_data
        except Exception:  # noqa: BLE001
            audio_input = audio_path

        try:
            transcribe_kwargs: dict[str, Any] = dict(
                beam_size=self._config.beam_size,
                language=effective_language,
                vad_filter=self._config.vad_filter,
                vad_parameters=self._config.vad_parameters,
            )
            if self._config.task != "transcribe":
                transcribe_kwargs["task"] = self._config.task
            if self._config.without_timestamps:
                transcribe_kwargs["without_timestamps"] = True
            if self._config.repetition_penalty is not None:
                transcribe_kwargs["repetition_penalty"] = self._config.repetition_penalty
            if self._config.no_repeat_ngram_size is not None:
                transcribe_kwargs["no_repeat_ngram_size"] = self._config.no_repeat_ngram_size
            if self._config.hotwords:
                transcribe_kwargs["hotwords"] = self._config.hotwords
            if self._config.initial_prompt:
                transcribe_kwargs["initial_prompt"] = self._config.initial_prompt
            if self._config.temperature is not None:
                transcribe_kwargs["temperature"] = self._config.temperature

            segments_generator, info = model.transcribe(  # type: ignore[union-attr]
                audio_input,
                **transcribe_kwargs,
            )
            # Materialise the generator so that any lazy errors are caught here.
            segments = list(segments_generator)
        except (ModelInitializationError,):
            raise
        except Exception:  # noqa: BLE001
            raise InferenceError(
                model_name=self._config.model_name,
                detail="An error occurred during audio inference.",
            )

        logger.debug(
            "Inference complete: %d segment(s) detected, language='%s' (p=%.2f).",
            len(segments),
            getattr(info, "language", "unknown"),
            getattr(info, "language_probability", 0.0),
        )
        return segments, info

