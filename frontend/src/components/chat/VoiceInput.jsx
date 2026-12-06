import { Mic, MicOff } from "lucide-react";
import useVoice from "../../hooks/useVoice";

export default function VoiceInput({ onTranscript, disabled = false }) {
  const { listening, voiceError, startListening, stopListening } = useVoice();

  const handleToggle = () => {
    if (listening) {
      stopListening();
    } else {
      startListening(onTranscript);
    }
  };

  return (
    <div className="relative flex items-center">
      <button
        type="button"
        disabled={disabled}
        onClick={handleToggle}
        title={listening ? "Stop voice input" : "Start voice input"}
        aria-label={listening ? "Stop voice input" : "Start voice input"}
        className={`rounded-xl p-2.5 transition disabled:opacity-40 ${
          listening
            ? "animate-pulse bg-red-500/15 text-red-500"
            : "text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:hover:bg-slate-800 dark:hover:text-white"
        }`}
      >
        {listening ? <MicOff size={18} /> : <Mic size={18} />}
      </button>

      {voiceError && (
        <span className="sr-only" role="alert">
          {voiceError}
        </span>
      )}
    </div>
  );
}
