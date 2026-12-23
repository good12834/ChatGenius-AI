import api from "./api";

const VALID_RESPONSE_STYLES = [
  "concise",
  "detailed",
  "friendly",
  "balanced",
  "professional",
];

export async function getSettings() {
  const response = await api.get("/settings");
  return response.data.settings || {};
}

export async function updateSettings(updates) {
  const {
    language,
    response_style,
    theme,
    temperature,
    max_tokens,
    stream_responses,
  } = updates;

  const payload = {};

  if (language !== undefined) {
    payload.language = String(language).trim();
  }

  if (response_style !== undefined) {
    if (!VALID_RESPONSE_STYLES.includes(response_style)) {
      throw new Error(
        `Invalid response style. Choose from: ${VALID_RESPONSE_STYLES.join(", ")}`
      );
    }
    payload.response_style = response_style;
  }

  if (theme !== undefined) {
    payload.theme = String(theme).trim();
  }

  if (temperature !== undefined) {
    payload.temperature = Number(temperature);
  }

  if (max_tokens !== undefined) {
    payload.max_tokens = Number(max_tokens);
  }

  if (stream_responses !== undefined) {
    payload.stream_responses = Boolean(stream_responses);
  }

  const response = await api.patch("/settings", payload);
  return response.data.settings || {};
}

export async function getProviderReliability() {
  const response = await api.get("/health/providers");
  return response.data || {};
}
