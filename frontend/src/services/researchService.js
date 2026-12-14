import api from "./api";

// The Axios base URL already ends in /api.
export const performResearch = async (prompt) => {
  const response = await api.post(
    "/ai/research",
    { prompt },
    { timeout: 300000 }
  );

  return response.data;
};
