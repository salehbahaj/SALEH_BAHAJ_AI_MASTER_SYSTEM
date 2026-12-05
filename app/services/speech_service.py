"""Lazy-loaded Whisper and gTTS adapters."""

import logging
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from flask import current_app

_whisper_model = None
logger = logging.getLogger(__name__)


class SpeechServiceError(RuntimeError):
    pass


def _get_whisper_model():
    global _whisper_model
    if _whisper_model is None:
        try:
            import torch
            import whisper
        except ImportError as exc:
            raise SpeechServiceError("Whisper غير مثبت. ثبّت متطلبات الصوت الاختيارية كما في README.md.") from exc
        device = "cuda" if torch.cuda.is_available() else "cpu"
        logger.info("Loading Whisper model=%s device=%s", current_app.config["WHISPER_MODEL"], device)
        try:
            _whisper_model = whisper.load_model(
                current_app.config["WHISPER_MODEL"],
                device=device,
                download_root=current_app.config["WHISPER_MODEL_DIR"],
            )
        except Exception as exc:
            logger.error("Whisper model load failed model=%s type=%s reason=%s",
                         current_app.config["WHISPER_MODEL"], type(exc).__name__, str(exc)[:500])
            raise SpeechServiceError("تعذر تحميل نموذج Whisper. تحقق من اسم النموذج ومساحة القرص والإنترنت لأول تشغيل.") from exc
    return _whisper_model


def find_ffmpeg():
    configured = current_app.config.get("FFMPEG_PATH", "")
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_dir():
            candidate = candidate / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        if candidate.is_file():
            return str(candidate)
    executable = shutil.which("ffmpeg")
    if executable:
        return executable
    if os.name == "nt":
        default_windows_path = Path("C:/ffmpeg/bin/ffmpeg.exe")
        if default_windows_path.is_file():
            return str(default_windows_path)
    try:
        import imageio_ffmpeg
        bundled = Path(imageio_ffmpeg.get_ffmpeg_exe())
        if bundled.is_file():
            return str(bundled)
    except (ImportError, OSError, RuntimeError) as exc:
        logger.debug("Bundled FFmpeg lookup unavailable: %s", str(exc)[:250])
    return None


def transcribe(raw, extension):
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise SpeechServiceError("لم يُعثر على FFmpeg. أضف مساره إلى PATH أو اضبط FFMPEG_PATH في .env ثم أعد تشغيل التطبيق.")
    input_suffix = extension if extension else ".audio"
    with tempfile.TemporaryDirectory(prefix="saleh_ai_audio_") as temp_dir:
        input_path = Path(temp_dir, "input" + input_suffix)
        wav_path = Path(temp_dir, "prepared.wav")
        input_path.write_bytes(raw)
        command = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(input_path),
                   "-vn", "-ac", "1", "-ar", "16000", "-af", "highpass=f=100,lowpass=f=7000,loudnorm", str(wav_path)]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=180, check=False)
        except subprocess.TimeoutExpired as exc:
            raise SpeechServiceError("انتهت مهلة تجهيز الصوت. جرّب تسجيلاً أقصر.") from exc
        if result.returncode or not wav_path.exists():
            stderr = (result.stderr or "").replace(str(temp_dir), "[temporary audio folder]")[:500]
            logger.error("FFmpeg audio preparation failed exit_code=%s stderr=%s", result.returncode, stderr)
            raise SpeechServiceError("تعذر تجهيز الصوت. تحقق من سلامة الملف والصيغة.")
        model = _get_whisper_model()
        import torch
        import numpy as np
        try:
            with wave.open(str(wav_path), "rb") as wav_file:
                if wav_file.getnchannels() != 1 or wav_file.getframerate() != 16000 or wav_file.getsampwidth() != 2:
                    raise SpeechServiceError("صيغة WAV الناتجة غير مطابقة لمتطلبات Whisper.")
                audio_data = np.frombuffer(wav_file.readframes(wav_file.getnframes()), dtype="<i2")
            audio_data = audio_data.astype(np.float32) / 32768.0
        except (OSError, wave.Error) as exc:
            logger.error("Prepared WAV could not be read type=%s reason=%s", type(exc).__name__, str(exc)[:400])
            raise SpeechServiceError("تعذر قراءة الصوت المُجهّز بصيغة WAV.") from exc
        try:
            prediction = model.transcribe(
                audio_data, language="ar", task="transcribe", fp16=torch.cuda.is_available(),
                temperature=0, condition_on_previous_text=False, verbose=False,
            )
        except Exception as exc:
            logger.error("Whisper transcription failed model=%s type=%s reason=%s",
                         current_app.config["WHISPER_MODEL"], type(exc).__name__, str(exc)[:500])
            raise SpeechServiceError("تعذر التعرف على الكلام. تحقق من موارد الجهاز وملف الصوت.") from exc
        return (prediction.get("text") or "").strip()


def make_mp3(text, language="ar"):
    try:
        from gtts import gTTS
    except ImportError as exc:
        raise SpeechServiceError("gTTS غير مثبت. ثبّت متطلبات المشروع من requirements.txt.") from exc
    import io
    try:
        buffer = io.BytesIO()
        gTTS(text=text, lang=language, slow=False).write_to_fp(buffer)
        buffer.seek(0)
        return buffer
    except Exception as exc:
        raise SpeechServiceError("تعذر إنشاء الصوت. تحقق من اتصال الإنترنت واللغة المحددة.") from exc
