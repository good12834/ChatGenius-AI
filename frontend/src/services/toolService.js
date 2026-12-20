import api from "./api";

export const toolService = {
  /** List the read-only tools available to the logged-in user. */
  async getTools() {
    const response = await api.get("/tools");
    return response.data;
  },

  /** Execute an approved tool and return its result. */
  async executeTool(toolName, argumentsData, conversationId = null) {
    const response = await api.post("/tools/execute", {
      tool_name: toolName,
      arguments: argumentsData,
      ...(conversationId ? { conversation_id: conversationId } : {}),
    });
    return response.data;
  },
};
