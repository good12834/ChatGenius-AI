import { useCallback, useEffect, useRef, useState } from "react";
import { getRecentActivity } from "../services/dashboardApi";
import { getErrorMessage } from "../utils/dashboardFormat";

const INITIAL_STATE = {
  status: "loading",
  items: [],
  failedSources: [],
  error: null,
};

function successState(result) {
  return {
    status: "ready",
    items: Array.isArray(result?.items) ? result.items : [],
    failedSources: Array.isArray(result?.failedSources)
      ? result.failedSources
      : [],
    error: null,
  };
}

function errorState(error) {
  return {
    status: "error",
    items: [],
    failedSources: [],
    error: getErrorMessage(error, "Recent activity could not be loaded."),
  };
}

export function useRecentActivity() {
  const [state, setState] = useState(INITIAL_STATE);
  const requestRef = useRef(0);

  useEffect(() => {
    const requestId = requestRef.current + 1;
    requestRef.current = requestId;

    getRecentActivity()
      .then((result) => {
        if (requestRef.current !== requestId) return;
        setState(successState(result));
      })
      .catch((error) => {
        if (requestRef.current !== requestId) return;
        setState(errorState(error));
      });

    return () => {
      requestRef.current += 1;
    };
  }, []);

  const retry = useCallback(() => {
    const requestId = requestRef.current + 1;
    requestRef.current = requestId;

    setState((previous) => ({
      ...previous,
      status: "loading",
      error: null,
    }));

    return getRecentActivity()
      .then((result) => {
        if (requestRef.current !== requestId) return;
        setState(successState(result));
      })
      .catch((error) => {
        if (requestRef.current !== requestId) return;
        setState(errorState(error));
      });
  }, []);

  return {
    status: state.status,
    items: state.items,
    failedSources: state.failedSources,
    error: state.error,
    retry,
  };
}
