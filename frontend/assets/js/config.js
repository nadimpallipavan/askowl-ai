/*
 * Frontend configuration.
 * - Served by the backend (http://localhost:8000): API is on the same origin -> "".
 * - Served by the frontend dev server (http://localhost:5173): API is on port 8000.
 * - Production: set API_BASE to your deployed API, e.g. "https://api.askowl.ai".
 */
window.APP_CONFIG = {
  API_BASE: location.port === "5173" ? "http://localhost:8000" : "",
};
