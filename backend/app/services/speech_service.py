import os
import subprocess
import sys
import tempfile


def speak_text(text):
    """Convert text into WAV audio bytes using the host OS speech synthesizer."""
    cleaned = (text or "").strip()
    if not cleaned:
        raise ValueError("Text is required for speech synthesis.")

    if len(cleaned) > 3000:
        cleaned = cleaned[:3000]

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        wav_path = tmp.name

    try:
        if sys.platform == "win32":
            ps_script = (
                "Add-Type -AssemblyName System.Speech; "
                "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "$synth.SetOutputToWaveFile($env:CHATGENIUS_WAV_PATH); "
                "$synth.Speak($env:CHATGENIUS_TTS_TEXT); "
                "$synth.Dispose()"
            )
            env = os.environ.copy()
            env["CHATGENIUS_WAV_PATH"] = wav_path
            env["CHATGENIUS_TTS_TEXT"] = cleaned

            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode != 0:
                raise RuntimeError(result.stderr or "Windows speech synthesis failed.")
        else:
            import pyttsx3

            engine = pyttsx3.init()
            engine.save_to_file(cleaned, wav_path)
            engine.runAndWait()

        with open(wav_path, "rb") as audio_file:
            audio_bytes = audio_file.read()

        if not audio_bytes:
            raise RuntimeError("Generated audio output was empty.")

        return audio_bytes, "audio/wav"
    finally:
        if os.path.isfile(wav_path):
            try:
                os.remove(wav_path)
            except OSError:
                pass


def transcribe_audio(file_storage):
    """Transcribe an uploaded audio file when a local STT package is installed."""
    if not file_storage or not file_storage.filename:
        raise ValueError("Audio file is required.")

    with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as tmp:
        tmp_path = tmp.name
        file_storage.save(tmp_path)

    try:
        try:
            from faster_whisper import WhisperModel

            model = WhisperModel("base", device="cpu", compute_type="int8")
            segments, _ = model.transcribe(tmp_path)
            text = " ".join(segment.text.strip() for segment in segments).strip()
            return text
        except ImportError:
            pass

        try:
            import whisper

            model = whisper.load_model("base")
            result = model.transcribe(tmp_path)
            return (result.get("text") or "").strip()
        except ImportError:
            pass

        raise NotImplementedError(
            "Server-side audio transcription requires faster-whisper or openai-whisper. "
            "Browser speech recognition is available directly in the UI."
        )
    finally:
        if os.path.isfile(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
