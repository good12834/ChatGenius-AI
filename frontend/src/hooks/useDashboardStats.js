import { useCallback, useEffect, useRef, useState } from "react";
import {
  getAgentExecutionCount,
  getCompletedWorkflowCount,
  getConversationCount,
  getDocumentCount,
  getFailedWorkflowCount,
  getKnowledgeBaseCount,
} from "../services/dashboardApi";
import { getErrorMessage } from "../utils/dashboardFormat";

const LOADERS = {
  conversations: getConversationCount,
  agentExecutions: getAgentExecutionCount,
  documents: getDocumentCount,
  knowledgeBases: getKnowledgeBaseCount,
  completedWorkflows: getCompletedWorkflowCount,
  failedWorkflows: getFailedWorkflowCount,
};

const STAT_KEYS = Object.keys(LOADERS);

const STAT_LABELS = {
  conversations: "conversations",
  agentExecutions: "agent executions",
  documents: "documents",
  knowledgeBases: "knowledge bases",
  completedWorkflows: "completed workflows",
  failedWorkflows: "failed workflows",
};

function createInitialStats() {
  return STAT_KEYS.reduce((result, key) => {
    result[key] = { status: "loading", value: null, error: null };
    return result;
  }, {});
}

export function useDashboardStats() {
  const [stats, setStats] = useState(createInitialStats);
  const sequencesRef = useRef({});
  const lifecycleRef = useRef(0);

  const runLoader = useCallback(
    async (key, { showLoading = true, lifecycle = lifecycleRef.current } = {}) => {
      const loader = LOADERS[key];
      if (!loader) return;

      const sequence = (sequencesRef.current[key] || 0) + 1;
      sequencesRef.current[key] = sequence;

      if (showLoading) {
        setStats((previous) => ({
          ...previous,
          [key]: { status: "loading", value: null, error: null },
        }));
      }

      try {
        const value = await loader();

        if (
          lifecycleRef.current !== lifecycle ||
          sequencesRef.current[key] !== sequence
        ) {
          return;
        }

        setStats((previous) => ({
          ...previous,
          [key]: { status: "ready", value, error: null },
        }));
      } catch (error) {
        if (
          lifecycleRef.current !== lifecycle ||
          sequencesRef.current[key] !== sequence
        ) {
          return;
        }

        setStats((previous) => ({
          ...previous,
          [key]: {
            status: "error",
            value: null,
            error: getErrorMessage(
              error,
              `Could not load ${STAT_LABELS[key]}.`
            ),
          },
        }));
      }
    },
    []
  );

  useEffect(() => {
    lifecycleRef.current += 1;
    const lifecycle = lifecycleRef.current;

    STAT_KEYS.forEach((key) => {
      void runLoader(key, { showLoading: false, lifecycle });
    });

    return () => {
      lifecycleRef.current += 1;
    };
  }, [runLoader]);

  const retry = useCallback(
    (key) => {
      if (!LOADERS[key]) return Promise.resolve();
      return runLoader(key, { showLoading: true });
    },
    [runLoader]
  );

  const refreshAll = useCallback(() => {
    return Promise.all(
      STAT_KEYS.map((key) => runLoader(key, { showLoading: true }))
    );
  }, [runLoader]);

  return { stats, retry, refreshAll };
}
