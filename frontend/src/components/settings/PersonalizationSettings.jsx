import { useEffect, useState } from "react";
import { toast } from "react-hot-toast";
import { getSettings, updateSettings } from "../../services/settingsService";
import ResponseStyleSelector from "./ResponseStyleSelector";
import LanguageSelector from "./LanguageSelector";

export default function PersonalizationSettings() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [language, setLanguage] = useState("en");
  const [responseStyle, setResponseStyle] = useState("balanced");

  useEffect(() => {
    let active = true;

    getSettings()
      .then((data) => {
        if (active) {
          setLanguage(data.language || "en");
          setResponseStyle(data.response_style || "balanced");
        }
      })
      .catch((err) => {
        if (active)
          toast.error(
            err.response?.data?.message || "Could not load preferences."
          );
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const handleSave = async () => {
    setSaving(true);
    try {
      await updateSettings({ language, response_style: responseStyle });
      toast.success("Preferences saved.");
    } catch (err) {
      toast.error(err.response?.data?.message || "Could not save preferences.");
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center py-10 text-sm text-slate-500 dark:text-slate-400">
        Loading preferences…
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-slate-200 p-5 dark:border-slate-700 dark:bg-slate-800/40">
        <h2 className="flex items-center gap-2 text-lg font-semibold mb-4">
          <save size={19} className="text-blue-500" />
          Personalization
        </h2>
        <ResponseStyleSelector value={responseStyle} onChange={setResponseStyle} />
        <LanguageSelector value={language} onChange={setLanguage} />
      </div>

      <button
        onClick={handleSave}
        disabled={saving}
        className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
      >
        {saving ? "Saving…" : "Save preferences"}
      </button>
      <p className="text-xs text-slate-500 dark:text-slate-400">
        Your style and language are saved to your account and applied to future
        AI responses. Changes persist across browser refreshes.
      </p>
    </div>
  );
}
