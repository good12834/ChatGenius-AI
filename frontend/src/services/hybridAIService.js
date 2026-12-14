import api from "./api";

// The Axios base URL already ends in /api.
export const sendHybridMessage = async ({
  prompt,
  provider = "auto",
}) => {
  const response = await api.post(
    "/ai/hybrid/chat",
    {
      prompt,
      provider,
    },
    { timeout: 180000 }
  );

  return response.data;
};
