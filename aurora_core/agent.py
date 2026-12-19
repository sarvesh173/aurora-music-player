"""Multi-modality agent interface — honest provider interfaces.

Accepts any combination of:
  text        - command / query / voice transcript (already transcribed)
  image_path  - album art / screenshot. The filename is used as a search
                hint offline. Real vision/OCR only runs if a provider is
                injected (see below); otherwise the structured result
                says ``status="not_configured"`` — never a fake caption.
  audio_path  - a local audio file: played via IPC by default, or
                transcribed when ``want_transcription=True`` and an STT
                provider is injected.

Provider interfaces (inject via ``MultimodalProviders``; no bundled
cloud/local model is configured by default, and no network call is
made by this module):

    class VisionProvider(Protocol):  describe_image(image_path) -> dict
    class OCRProvider(Protocol):     extract_text(image_path) -> dict
    class SpeechToTextProvider(Protocol): transcribe(audio_path) -> dict

A provider result must be a dict, e.g. ``{"ok": True, "text": "..."}``
(STT/OCR) or ``{"ok": True, "description": "..."}`` (vision). Provider
exceptions / non-dict returns become ``status="provider_error"``.
Explicitly requesting a capability with no provider configured makes
the top-level ``ok`` False (any search results are still included).

Input validation is structured, not exception-based: wrong types,
over-long text, unsupported image/audio extensions, missing audio
files and completely empty input return ``{"ok": False, "error": ...,
"error_code": ...}``. A *missing* image file is still accepted as a
filename hint (existing behaviour), flagged ``image.exists=False``;
vision/OCR on it report ``status="input_missing"`` instead of running.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Protocol, runtime_checkable

from .ipc import read_status, send_command
from .library import SUPPORTED, enrich_metadata, scan_library, search_tracks, Track
from .paths import app_paths, default_music_dir

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".heic", ".heif"}
MAX_TEXT_CHARS = 4000

_INTENTS = [
    (r"\b(pause|rok|band karo)\b", "pause"),
    (r"\b(next|agla|skip)\b", "next"),
    (r"\b(prev|previous|pichla)\b", "prev"),
    (r"\b(stop)\b", "stop"),
    (r"\b(play|chalao|bajao|resume)\b", "play"),
    (r"\b(status|kya baj|now playing)\b", "status"),
]


# ---------------------------------------------------------------- providers
@runtime_checkable
class VisionProvider(Protocol):
    def describe_image(self, image_path: str) -> dict: ...


@runtime_checkable
class OCRProvider(Protocol):
    def extract_text(self, image_path: str) -> dict: ...


@runtime_checkable
class SpeechToTextProvider(Protocol):
    def transcribe(self, audio_path: str) -> dict: ...


def _not_configured(capability: str) -> dict:
    return {"ok": False, "configured": False, "status": "not_configured",
            "capability": capability, "provider": None, "result": None,
            "error": f"no {capability} provider configured",
            "hint": f"inject one via MultimodalProviders({capability}=...) "
                    f"to handle_multimodal(); Aurora bundles no {capability} model"}


class NotConfiguredVision:
    configured = False
    def describe_image(self, image_path: str) -> dict:
        return _not_configured("vision")


class NotConfiguredOCR:
    configured = False
    def extract_text(self, image_path: str) -> dict:
        return _not_configured("ocr")


class NotConfiguredSTT:
    configured = False
    def transcribe(self, audio_path: str) -> dict:
        return _not_configured("stt")


@dataclass
class MultimodalProviders:
    """Inject real providers here; defaults are honest not-configured."""
    vision: object = None
    ocr: object = None
    stt: object = None

    def __post_init__(self):
        if self.vision is None:
            self.vision = NotConfiguredVision()
        if self.ocr is None:
            self.ocr = NotConfiguredOCR()
        if self.stt is None:
            self.stt = NotConfiguredSTT()


def provider_status(providers: Optional[MultimodalProviders] = None) -> dict:
    p = providers or MultimodalProviders()
    status = {}
    for name, provider, method in (("vision", p.vision, "describe_image"),
                                   ("ocr", p.ocr, "extract_text"),
                                   ("stt", p.stt, "transcribe")):
        configured = bool(getattr(provider, "configured", True)) \
            and callable(getattr(provider, method, None)) \
            and not isinstance(provider, (NotConfiguredVision,
                                          NotConfiguredOCR, NotConfiguredSTT))
        status[name] = {"configured": configured,
                        "provider": type(provider).__name__ if configured else None}
    return status


def _run_provider(capability, provider, method, path, *, input_exists=True) -> dict:
    """Call a provider, normalizing every failure into a structured dict."""
    if not input_exists:
        return {"ok": False, "configured": provider_status(
                    MultimodalProviders(**{capability: provider}))[capability]["configured"],
                "status": "input_missing", "capability": capability,
                "provider": None, "result": None,
                "error": f"{capability} input file does not exist: {path}"}
    fn = getattr(provider, method, None)
    if not callable(fn) or isinstance(
            provider, (NotConfiguredVision, NotConfiguredOCR, NotConfiguredSTT)) \
            or getattr(provider, "configured", True) is False:
        return _not_configured(capability)
    try:
        result = fn(str(path))
    except Exception as exc:  # provider failure is data, not a crash/fake result
        return {"ok": False, "configured": True, "status": "provider_error",
                "capability": capability, "provider": type(provider).__name__,
                "result": None, "error": f"{type(exc).__name__}: {exc}"}
    if not isinstance(result, dict):
        return {"ok": False, "configured": True, "status": "provider_error",
                "capability": capability, "provider": type(provider).__name__,
                "result": None,
                "error": f"provider returned {type(result).__name__}, expected dict"}
    return {"ok": bool(result.get("ok", True)), "configured": True,
            "status": "ok" if result.get("ok", True) else "provider_error",
            "capability": capability, "provider": type(provider).__name__,
            "result": result,
            "error": result.get("error") if not result.get("ok", True) else None}


# ---------------------------------------------------------------- validation
def validate_inputs(text="", image_path="", audio_path="") -> list:
    """Return a list of {field, error_code, error}; empty list = valid."""
    errors = []
    for field, value in (("text", text), ("image_path", image_path),
                         ("audio_path", audio_path)):
        if value is None:
            continue
        if not isinstance(value, str):
            errors.append({"field": field, "error_code": "invalid_type",
                           "error": f"{field} must be a string, got {type(value).__name__}"})
    if errors:
        return errors
    text, image_path, audio_path = text or "", image_path or "", audio_path or ""
    if len(text) > MAX_TEXT_CHARS:
        errors.append({"field": "text", "error_code": "text_too_long",
                       "error": f"text exceeds {MAX_TEXT_CHARS} characters"})
    if image_path and Path(image_path).suffix.lower() not in IMAGE_EXTENSIONS:
        errors.append({"field": "image_path", "error_code": "unsupported_image_type",
                       "error": f"unsupported image type: {image_path} "
                                f"(supported: {sorted(IMAGE_EXTENSIONS)})"})
    if audio_path:
        p = Path(audio_path).expanduser()
        if p.suffix.lower() not in SUPPORTED:
            errors.append({"field": "audio_path", "error_code": "unsupported_audio_type",
                           "error": f"unsupported audio type: {audio_path}"})
        elif not p.exists():
            errors.append({"field": "audio_path", "error_code": "audio_not_found",
                           "error": f"audio file not found: {audio_path}"})
    if not (text.strip() or image_path or audio_path):
        errors.append({"field": "input", "error_code": "empty_input",
                       "error": "provide at least one of text, image_path, audio_path"})
    return errors


def _hint_from_image(image_path: str) -> str:
    return re.sub(r"[_-]+", " ", Path(image_path).stem).strip()


# ---------------------------------------------------------------- entry point
def handle_multimodal(*, text: str = "", image_path: str = "",
                      audio_path: str = "", music_dir=None, paths=None,
                      providers: Optional[MultimodalProviders] = None,
                      want_vision: bool = False, want_ocr: bool = False,
                      want_transcription: bool = False) -> dict:
    paths = paths or app_paths()
    providers = providers or MultimodalProviders()
    text, image_path, audio_path = text or "", image_path or "", audio_path or ""
    modalities = [m for m, v in (("text", text), ("image", image_path),
                                 ("audio", audio_path)) if v]
    errors = validate_inputs(text, image_path, audio_path)
    if errors:
        return {"ok": False, "modalities": modalities,
                "error_code": errors[0]["error_code"],
                "error": errors[0]["error"], "errors": errors,
                "providers": provider_status(providers)}

    capability_results = {}
    capability_failed = False

    # Speech-to-text: explicit request only; default audio = play the file.
    if audio_path and want_transcription:
        stt = _run_provider("stt", providers.stt, "transcribe",
                            Path(audio_path).expanduser())
        capability_results["stt"] = stt
        transcript = ((stt.get("result") or {}).get("text") or "").strip() \
            if stt["ok"] else ""
        if not stt["ok"]:
            return {"ok": False, "modalities": modalities,
                    "intent": "transcribe", **capability_results,
                    "providers": provider_status(providers)}
        if transcript and not text.strip():
            text = transcript  # fall through: transcript drives intent/search
            if "text" not in modalities:
                modalities.append("text")
        else:
            return {"ok": True, "modalities": modalities,
                    "intent": "transcribe", "transcript": transcript,
                    **capability_results,
                    "providers": provider_status(providers)}

    if audio_path and not want_transcription:
        p = Path(audio_path).expanduser()
        track = enrich_metadata(Track(str(p), p.stem))
        result = send_command(["--play-file", str(p)], paths)
        return {"ok": result["ok"], "modalities": modalities,
                "intent": "play_file", "track": track.to_dict(), "ipc": result,
                "providers": provider_status(providers)}

    # Image: filename hint always; vision/OCR only when requested.
    query = text.strip()
    image_info = None
    if image_path:
        p = Path(image_path).expanduser()
        hint = _hint_from_image(image_path)
        query = f"{query} {hint}".strip()
        image_info = {"path": image_path, "exists": p.exists(), "hint": hint}
        if want_vision:
            capability_results["vision"] = _run_provider(
                "vision", providers.vision, "describe_image", p,
                input_exists=p.exists())
        if want_ocr:
            capability_results["ocr"] = _run_provider(
                "ocr", providers.ocr, "extract_text", p,
                input_exists=p.exists())
        capability_failed = any(not r["ok"] for r in capability_results.values())
    elif want_vision or want_ocr:
        for cap, provider, method, wanted in (
                ("vision", providers.vision, "describe_image", want_vision),
                ("ocr", providers.ocr, "extract_text", want_ocr)):
            if wanted:
                capability_results[cap] = {
                    "ok": False, "configured": False, "status": "input_missing",
                    "capability": cap, "provider": None, "result": None,
                    "error": f"{cap} requested but no image_path provided"}
        capability_failed = True

    extra = {**capability_results, "providers": provider_status(providers)}
    if image_info is not None:
        extra["image"] = image_info

    lowered = query.lower()
    for pattern, intent in _INTENTS:
        if re.search(pattern, lowered) and len(lowered.split()) <= 6:
            if intent == "status":
                return {"ok": not capability_failed, "modalities": modalities,
                        "intent": intent, "status": read_status(paths), **extra}
            cmd = {"play": "--play", "pause": "--pause", "next": "--next",
                   "prev": "--prev", "stop": "--stop"}[intent]
            result = send_command([cmd], paths)
            return {"ok": result["ok"] and not capability_failed,
                    "modalities": modalities, "intent": intent,
                    "ipc": result, **extra}
    # Otherwise treat it as a library search (text and/or image hint).
    folder = Path(music_dir).expanduser() if music_dir else default_music_dir()
    matches = search_tracks(scan_library(folder), query)
    return {"ok": not capability_failed, "modalities": modalities,
            "intent": "search", "query": query, "music_dir": str(folder),
            "results": [t.to_dict() for t in matches],
            "next_step": "Call play_file with a result path to play it.",
            **extra}
