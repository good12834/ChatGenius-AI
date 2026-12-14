import api from "./api";

// Uses the existing Axios instance and JWT interceptor.
// The base URL already ends in /api.
export const testGemini = async (prompt) => {
  const response = await api.post(
    "/ai/gemini/test",
    { prompt },
    { timeout: 60000 }
  );

  return response.data;
};
