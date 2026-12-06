import api from "./api";

export async function transcribeAudio(audioBlob) {
  const formData = new FormData();
  formData.append("audio", audioBlob, "recording.webm");
  const response = await api.post("/voice/transcribe", formData, {
    headers: {
      "Content-Type": "multipart/form-data",
    },
  });
  return response.data.text || "";
}

export async function speakText(text) {
  const response = await api.post(
    "/voice/speak",
    { text },
    { responseType: "blob" }
  );
  return response.data;
}
