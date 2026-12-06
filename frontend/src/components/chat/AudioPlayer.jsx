import { Volume2, VolumeX } from "lucide-react";
import useVoice from "../../hooks/useVoice";

export default function AudioPlayer({ text }) {
  const { speaking, playText, stopSpeaking } = useVoice();

  return (
    <button
      type="button"
      onClick={() => (speaking ? stopSpeaking() : playText(text))}
      title={speaking ? "Stop reading aloud" : "Read response aloud"}
      className="flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
    >
      {speaking ? <VolumeX size={14} className="text-blue-500" /> : <Volume2 size={14} />}
      {speaking ? "Stop audio" : "Listen"}
    </button>
  );
}
