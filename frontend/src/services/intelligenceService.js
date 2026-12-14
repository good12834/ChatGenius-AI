import api from "./api";

// The Axios base URL already ends in /api.
export const sendIntelligentMessage = async ({
  prompt,
  mode = "auto",
}) => {
  const response = await api.post(
    "/ai/intelligent-chat",
    { prompt, mode },
    { timeout: 300000 }
  );

  return response.data;
};
