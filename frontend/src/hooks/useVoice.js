import { useRef, useState } from "react";
import { speakText, transcribeAudio } from "../services/voiceApi";

export default function useVoice() {
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [voiceError, setVoiceError] = useState("");
  const recognitionRef = useRef(null);
  const mediaRecorderRef = useRef(null);
  const audioRef = useRef(null);

  const stopListening = () => {
    recognitionRef.current?.stop();
    if (
      mediaRecorderRef.current &&
      mediaRecorderRef.current.state !== "inactive"
    ) {
      mediaRecorderRef.current.stop();
    }
    setListening(false);
  };

  const startListening = async (onTranscript) => {
    setVoiceError("");
    const SpeechRecognition =
      window.SpeechRecognition || window.webkitSpeechRecognition;

    if (SpeechRecognition) {
      const recognition = new SpeechRecognition();
      recognition.lang = "en-US";
      recognition.interimResults = false;
      recognition.maxAlternatives = 1;

      recognition.onresult = (event) => {
        const transcript = event.results?.[0]?.[0]?.transcript || "";
        if (transcript) {
          onTranscript?.(transcript);
        }
      };

      recognition.onerror = (event) => {
        if (event.error !== "aborted") {
          setVoiceError(`Voice input error: ${event.error}`);
        }
        setListening(false);
      };

      recognition.onend = () => {
        setListening(false);
      };

      recognitionRef.current = recognition;
      setListening(true);
      recognition.start();
      return;
    }

    // Fallback: record audio and send to /api/voice/transcribe.
    if (!navigator.mediaDevices?.getUserMedia) {
      setVoiceError("Voice input is not supported in this browser.");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const chunks = [];
      const recorder = new MediaRecorder(stream);

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunks.push(e.data);
      };

      recorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        const blob = new Blob(chunks, { type: "audio/webm" });
        try {
          const text = await transcribeAudio(blob);
          if (text) onTranscript?.(text);
        } catch (err) {
          setVoiceError(
            err.response?.data?.message || "Audio transcription unavailable."
          );
        } finally {
          setListening(false);
        }
      };

      mediaRecorderRef.current = recorder;
      setListening(true);
      recorder.start();
    } catch {
      setVoiceError("Microphone permission denied or unavailable.");
      setListening(false);
    }
  };

  const stopSpeaking = () => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
    }
    window.speechSynthesis?.cancel();
    setSpeaking(false);
  };

  const playText = async (text) => {
    if (!text?.trim()) return;
    stopSpeaking();
    setVoiceError("");
    setSpeaking(true);

    try {
      const blob = await speakText(text);
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audioRef.current = audio;

      audio.onended = () => {
        URL.revokeObjectURL(url);
        audioRef.current = null;
        setSpeaking(false);
      };
      audio.onerror = () => {
        URL.revokeObjectURL(url);
        audioRef.current = null;
        setSpeaking(false);
      };

      await audio.play();
    } catch {
      // Fallback to browser SpeechSynthesis if backend TTS fails.
      if (window.speechSynthesis) {
        const utterance = new SpeechSynthesisUtterance(text);
        utterance.onend = () => setSpeaking(false);
        utterance.onerror = () => setSpeaking(false);
        window.speechSynthesis.speak(utterance);
      } else {
        setVoiceError("Audio playback is unavailable.");
        setSpeaking(false);
      }
    }
  };

  return {
    listening,
    speaking,
    voiceError,
    startListening,
    stopListening,
    playText,
    stopSpeaking,
  };
}
