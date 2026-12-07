/**
 * NovaMart API Client, Auth State, Session Management, and Shared Utilities
 */

(function (global) {
  "use strict";

  const TOKEN_KEY = "novamart_token";
  const USER_KEY = "novamart_user";
  const SESSION_KEY = "novamart_session_id";
  const API_OVERRIDE_KEY = "novamart_api_base";

  function resolveApiBase() {
    if (global.NOVAMART_API_URL) return global.NOVAMART_API_URL.replace(/\/+$/, "");
    const saved = localStorage.getItem(API_OVERRIDE_KEY);
    if (saved) return saved.replace(/\/+$/, "");
    const { hostname, port } = window.location;
    if (port === "8000") return "";
    // Behind Nginx reverse proxy on standard ports (80/443) or a production domain, use same-origin
    if (!["localhost", "127.0.0.1"].includes(hostname) || port === "" || port === "80" || port === "443") {
      return "";
    }
    return "http://127.0.0.1:8000";
  }

  const API_BASE = resolveApiBase();

  function getSessionId() {
    let sid = localStorage.getItem(SESSION_KEY);
    if (!sid) {
      sid = "sess_" + Math.random().toString(36).slice(2) + Date.now().toString(36);
      localStorage.setItem(SESSION_KEY, sid);
    }
    return sid;
  }

  function getToken() {
    return localStorage.getItem(TOKEN_KEY);
  }

  function getCurrentUser() {
    try {
      const raw = localStorage.getItem(USER_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function setAuthSession(token, user) {
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(USER_KEY, JSON.stringify(user));
  }

  function clearAuthSession() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  }

  function resolveImageUrl(url) {
    if (!url) {
      return "https://images.unsplash.com/photo-1523275335684-37898b6baf30?auto=format&fit=crop&w=600&q=70";
    }
    if (url.startsWith("http://") || url.startsWith("https://") || url.startsWith("data:")) {
      return url;
    }
    return API_BASE + (url.startsWith("/") ? url : "/" + url);
  }

  function formatCurrency(value) {
    const num = Number(value || 0);
    return "$" + num.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function escapeHtml(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function renderStars(rating) {
    const val = Math.max(0, Math.min(5, Number(rating || 0)));
    const full = Math.round(val);
    let html = '<span class="inline-flex items-center gap-0.5 text-amber-400" aria-label="Rating ' + val.toFixed(1) + ' out of 5">';
    for (let i = 1; i <= 5; i++) {
      html += i <= full
        ? '<svg class="w-4 h-4 fill-current" viewBox="0 0 20 20"><path d="M9.049 2.927c.3-.921 1.603-.921 1.902 0l1.07 3.292a1 1 0 00.95.69h3.462c.969 0 1.371 1.24.588 1.81l-2.8 2.034a1 1 0 00-.364 1.118l1.07 3.292c.3.921-.755 1.688-1.54 1.118l-2.8-2.034a1 1 0 00-1.175 0l-2.8 2.034c-.784.57-1.838-.197-1.539-1.118l1.07-3.292a1 1 0 00-.364-1.118L2.98 8.72c-.783-.57-.38-1.81.588-1.81h3.461a1 1 0 00.951-.69l1.07-3.292z"/></svg>'
        : '<svg class="w-4 h-4 text-slate-200 fill-current" viewBox="0 0 20 20"><path d="M9.049 2.927c.3-.921 1.603-.921 1.902 0l1.07 3.292a1 1 0 00.95.69h3.462c.969 0 1.371 1.24.588 1.81l-2.8 2.034a1 1 0 00-.364 1.118l1.07 3.292c.3.921-.755 1.688-1.54 1.118l-2.8-2.034a1 1 0 00-1.175 0l-2.8 2.034c-.784.57-1.838-.197-1.539-1.118l1.07-3.292a1 1 0 00-.364-1.118L2.98 8.72c-.783-.57-.38-1.81.588-1.81h3.461a1 1 0 00.951-.69l1.07-3.292z"/></svg>';
    }
    html += "</span>";
    return html;
  }

  const toastDurations = { success: 4200, error: 6500, warning: 5200, info: 4200, loading: 0 };
  const toastLimit = 4;
  const activeToasts = new Map();
  const retryDelays = [3000, 8000, 15000, 30000];
  const requestTimeoutMs = 12000;
  let toastSequence = 0;
  let connectionState = "unknown";
  let connectionWasLost = false;
  let healthMonitorStarted = false;
  let healthCheckInFlight = null;
  let healthController = null;
  let healthTimer = null;
  let healthFailures = 0;
  let connectionStatusHost = null;

  const toastIcons = {
    success: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/><circle cx="12" cy="12" r="9"/></svg>',
    error: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m15 9-6 6m0-6 6 6"/></svg>',
    warning: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10.3 4.3 2.8 17.2A2 2 0 0 0 4.5 20h15a2 2 0 0 0 1.7-2.8L13.7 4.3a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4m0 3h.01"/></svg>',
    info: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/></svg>',
    loading: '<svg class="nm-toast-spinner" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/></svg>',
  };

  function getSafeErrorMessage(error) {
    if (error && typeof error === "object") {
      if (error.code === "TIMEOUT") return "This request is taking longer than expected. Please try again.";
      if (error.code === "NETWORK_ERROR") {
        return global.navigator.onLine
          ? "Unable to connect. Please check your internet connection or try again in a moment."
          : "You're currently offline. Please check your internet connection and try again.";
      }

      switch (Number(error.status)) {
        case 400:
          return "Please check your information and try again.";
        case 401:
          return error.path && error.path.includes("/auth/login")
            ? "The email or password is incorrect."
            : "Your session has expired. Please sign in again.";
        case 403:
          return "You don't have permission to do that.";
        case 404:
          return "We couldn't find what you were looking for.";
        case 409:
          return "That item is no longer available in the requested quantity. Please review your cart.";
        case 422:
          return "Please check the required fields and try again.";
        case 429:
          return "You're trying that too often. Please wait a moment and try again.";
        case 500:
          return "Something went wrong on our end. Please try again.";
        case 502:
        case 503:
        case 504:
          return "Some services are temporarily unavailable. Please try again in a moment.";
      }
    }

    const text = typeof error === "string" ? error : error?.message;
    if (!text || /^(TypeError|ReferenceError|SyntaxError|AbortError):|failed to fetch|networkerror|stack trace|traceback|sqlalchemy|psycopg|internal server error|request failed \(\d+\)/i.test(text)) {
      return "Something went wrong. Please try again.";
    }
    return String(text).slice(0, 240);
  }

  function getToastContainer() {
    let container = document.getElementById("nm-toast-container");
    if (!container) {
      container = document.createElement("div");
      container.id = "nm-toast-container";
      container.className = "nm-toast-container";
      container.setAttribute("role", "region");
      container.setAttribute("aria-label", "Notifications");
      container.setAttribute("aria-live", "polite");
      container.setAttribute("aria-relevant", "additions");
      document.body.appendChild(container);
    }
    return container;
  }

  function showToast(message, type = "info", options = {}) {
    const normalizedType = type === "information" ? "info" : (toastIcons[type] ? type : "info");
    const text = normalizedType === "error" ? getSafeErrorMessage(message) : String(message || "");
    const key = options.key || `${normalizedType}:${text}`;
    const existing = activeToasts.get(key);
    if (existing) return existing.handle;

    while (activeToasts.size >= toastLimit) {
      const oldest = activeToasts.values().next().value;
      if (!oldest) break;
      oldest.dismiss();
    }

    const duration = Number.isFinite(options.duration) ? Math.max(0, options.duration) : toastDurations[normalizedType];
    const container = getToastContainer();
    const toast = document.createElement("article");
    const toastId = `nm-toast-${++toastSequence}`;
    toast.className = `nm-toast nm-toast-${normalizedType}`;
    toast.id = toastId;
    toast.setAttribute("role", normalizedType === "error" ? "alert" : "status");
    toast.setAttribute("aria-live", normalizedType === "error" ? "assertive" : "polite");
    toast.innerHTML = `
      <span class="nm-toast-icon">${toastIcons[normalizedType]}</span>
      <span class="nm-toast-message">${escapeHtml(text)}</span>
      <button type="button" class="nm-toast-close" aria-label="Dismiss notification">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>
      </button>
      <span class="nm-toast-progress${normalizedType === "loading" ? " nm-toast-progress-indeterminate" : ""}"${duration ? ` style="--toast-duration:${duration}ms"` : ""}></span>`;

    let timer = null;
    let startedAt = 0;
    let remaining = duration;
    let dismissed = false;
    let timerActive = false;

    const dismiss = () => {
      if (dismissed) return;
      dismissed = true;
      if (timer) global.clearTimeout(timer);
      activeToasts.delete(key);
      toast.classList.add("nm-toast-leave");
      global.setTimeout(() => toast.remove(), 220);
    };

    const resumeTimer = () => {
      if (dismissed || timerActive || remaining <= 0) return;
      timerActive = true;
      startedAt = Date.now();
      timer = global.setTimeout(dismiss, remaining);
      toast.classList.remove("nm-toast-paused");
    };

    const pauseTimer = () => {
      if (dismissed || !timerActive) return;
      timerActive = false;
      global.clearTimeout(timer);
      remaining = Math.max(0, remaining - (Date.now() - startedAt));
      toast.classList.add("nm-toast-paused");
    };

    const handle = { id: toastId, dismiss };
    activeToasts.set(key, { toast, dismiss, handle });
    toast.querySelector(".nm-toast-close").addEventListener("click", dismiss);
    toast.addEventListener("mouseenter", pauseTimer);
    toast.addEventListener("mouseleave", resumeTimer);
    toast.addEventListener("focusin", pauseTimer);
    toast.addEventListener("focusout", (event) => {
      if (!toast.contains(event.relatedTarget)) resumeTimer();
    });
    container.appendChild(toast);
    resumeTimer();
    return handle;
  }

  function createApiError(message, { statusCode = 0, code = "API_ERROR", path = "" } = {}) {
    const error = new Error(message);
    error.status = statusCode;
    error.code = code;
    error.path = path;
    return error;
  }

  function renderConnectionStatus() {
    if (!connectionStatusHost) return;
    const title = connectionStatusHost.querySelector("[data-connection-title]");
    const message = connectionStatusHost.querySelector("[data-connection-message]");
    const retry = connectionStatusHost.querySelector("[data-connection-retry]");
    const spinner = connectionStatusHost.querySelector("[data-connection-spinner]");
    const copy = {
      reconnecting: ["Reconnecting to Nova Mart services...", "We'll restore your shopping session as soon as the connection is back."],
      unavailable: ["Some services are temporarily unavailable.", "Please try again in a moment. Your shopping experience will resume when the connection is restored."],
      offline: ["You're currently offline.", "Please check your internet connection and try again."],
    };

    if (!copy[connectionState]) {
      connectionStatusHost.hidden = true;
      return;
    }
    connectionStatusHost.hidden = false;
    connectionStatusHost.dataset.state = connectionState;
    title.textContent = copy[connectionState][0];
    message.textContent = copy[connectionState][1];
    spinner.hidden = connectionState !== "reconnecting";
    retry.disabled = connectionState === "reconnecting" || connectionState === "offline";
    retry.textContent = connectionState === "reconnecting" ? "Checking..." : "Retry";
  }

  function setConnectionState(nextState) {
    if (connectionState === nextState) return;
    const previousState = connectionState;
    connectionState = nextState;
    if (nextState !== "connected" && nextState !== "unknown") connectionWasLost = true;
    renderConnectionStatus();
    global.dispatchEvent(new CustomEvent("novamart:connection-state", { detail: { state: nextState, previousState } }));
    if (nextState === "connected" && connectionWasLost) {
      connectionWasLost = false;
      showToast("Connection restored. You're back online.", "success", { key: "connection-restored" });
    }
  }

  function mountConnectionStatus() {
    if (connectionStatusHost || !document.body) return;
    connectionStatusHost = document.createElement("aside");
    connectionStatusHost.id = "nm-connection-status";
    connectionStatusHost.className = "nm-connection-status";
    connectionStatusHost.hidden = true;
    connectionStatusHost.setAttribute("role", "status");
    connectionStatusHost.setAttribute("aria-live", "polite");
    connectionStatusHost.innerHTML = `
      <span class="nm-connection-indicator" data-connection-spinner aria-hidden="true" hidden></span>
      <div class="nm-connection-copy">
        <p class="nm-connection-title" data-connection-title></p>
        <p class="nm-connection-message" data-connection-message></p>
      </div>
      <button type="button" class="nm-connection-retry" data-connection-retry>Retry</button>`;
    connectionStatusHost.querySelector("[data-connection-retry]").addEventListener("click", () => checkBackendHealth(true));
    document.body.appendChild(connectionStatusHost);
    renderConnectionStatus();
  }

  function scheduleHealthCheck() {
    if (healthTimer) global.clearTimeout(healthTimer);
    if (!healthMonitorStarted || !global.navigator.onLine) return;
    const delay = connectionState === "connected"
      ? 30000
      : retryDelays[Math.min(Math.max(healthFailures - 1, 0), retryDelays.length - 1)];
    healthTimer = global.setTimeout(() => {
      if (document.visibilityState !== "hidden") checkBackendHealth(false);
      else scheduleHealthCheck();
    }, delay);
  }

  async function checkBackendHealth(force = false) {
    if (healthCheckInFlight) return healthCheckInFlight;
    if (!global.navigator.onLine) {
      if (healthTimer) global.clearTimeout(healthTimer);
      setConnectionState("offline");
      return false;
    }
    if (force && connectionState !== "connected") setConnectionState("reconnecting");

    healthCheckInFlight = (async () => {
      healthController = new AbortController();
      const timeout = global.setTimeout(() => healthController?.abort(), 5000);
      try {
        const response = await fetch(API_BASE + "/health", {
          method: "GET",
          cache: "no-store",
          headers: { Accept: "application/json" },
          signal: healthController.signal,
        });
        const health = response.headers.get("content-type")?.includes("application/json")
          ? await response.json()
          : null;
        if (!response.ok || health?.status !== "healthy" || health?.database !== "connected") {
          throw new Error("Health check failed");
        }
        healthFailures = 0;
        setConnectionState("connected");
        return true;
      } catch {
        healthFailures += 1;
        setConnectionState(global.navigator.onLine ? "unavailable" : "offline");
        return false;
      } finally {
        global.clearTimeout(timeout);
        healthController = null;
        healthCheckInFlight = null;
        scheduleHealthCheck();
      }
    })();
    return healthCheckInFlight;
  }

  function reportConnectionFailure() {
    if (!global.navigator.onLine) {
      setConnectionState("offline");
      return;
    }
    setConnectionState("reconnecting");
    checkBackendHealth(false);
  }

  function confirmConnection() {
    healthFailures = 0;
    setConnectionState("connected");
    scheduleHealthCheck();
  }

  function onBrowserOnline() {
    setConnectionState("reconnecting");
    checkBackendHealth(true);
  }

  function onBrowserOffline() {
    if (healthTimer) global.clearTimeout(healthTimer);
    setConnectionState("offline");
  }

  function onVisibilityChange() {
    if (document.visibilityState === "visible") checkBackendHealth(false);
  }

  function startHealthMonitor() {
    if (healthMonitorStarted) return;
    healthMonitorStarted = true;
    mountConnectionStatus();
    global.addEventListener("online", onBrowserOnline);
    global.addEventListener("offline", onBrowserOffline);
    document.addEventListener("visibilitychange", onVisibilityChange);
    if (!global.navigator.onLine) onBrowserOffline();
    else checkBackendHealth(false);
  }

  function stopHealthMonitor() {
    healthMonitorStarted = false;
    if (healthTimer) global.clearTimeout(healthTimer);
    healthTimer = null;
    healthController?.abort();
    global.removeEventListener("online", onBrowserOnline);
    global.removeEventListener("offline", onBrowserOffline);
    document.removeEventListener("visibilitychange", onVisibilityChange);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", startHealthMonitor, { once: true });
  } else {
    startHealthMonitor();
  }
  global.addEventListener("pagehide", stopHealthMonitor);
  global.addEventListener("pageshow", startHealthMonitor);

  function getConnectionState() {
    return connectionState;
  }

  function onConnectionChange(listener) {
    const handler = (event) => listener(event.detail.state, event.detail.previousState);
    global.addEventListener("novamart:connection-state", handler);
    return () => global.removeEventListener("novamart:connection-state", handler);
  }

  // Keep auth/session headers, timeouts, connection state, and safe HTTP errors consistent for every page.
  async function apiFetch(path, options = {}) {
    const headers = new Headers(options.headers || {});
    headers.set("X-Session-ID", getSessionId());

    const token = getToken();
    if (token && !headers.has("Authorization")) {
      headers.set("Authorization", "Bearer " + token);
    }

    const isFormData = options.body instanceof FormData;
    if (!isFormData && options.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }

    const url = path.startsWith("http") ? path : API_BASE + path;
    if (!global.navigator.onLine) {
      setConnectionState("offline");
      throw createApiError(getSafeErrorMessage({ code: "NETWORK_ERROR" }), { code: "NETWORK_ERROR", path });
    }

    const controller = new AbortController();
    let timedOut = false;
    const timeoutMs = Number.isFinite(options.timeoutMs) ? options.timeoutMs : requestTimeoutMs;
    const timeout = global.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);
    const externalSignal = options.signal;
    const abortFromCaller = () => controller.abort(externalSignal.reason);
    if (externalSignal?.aborted) abortFromCaller();
    else externalSignal?.addEventListener("abort", abortFromCaller, { once: true });

    let response;
    let data = null;
    try {
      const { timeoutMs: _timeoutMs, ...fetchOptions } = options;
      response = await fetch(url, { ...fetchOptions, headers, signal: controller.signal });
      const contentType = response.headers.get("content-type") || "";
      if (contentType.includes("application/json")) {
        try {
          data = await response.json();
        } catch {
          data = null;
        }
      } else {
        await response.body?.cancel();
      }
    } catch (cause) {
      if (timedOut) {
        reportConnectionFailure();
        throw createApiError(getSafeErrorMessage({ code: "TIMEOUT" }), { code: "TIMEOUT", path });
      }
      if (externalSignal?.aborted) {
        throw createApiError("Request cancelled.", { code: "REQUEST_ABORTED", path });
      }
      reportConnectionFailure();
      throw createApiError(getSafeErrorMessage({ code: "NETWORK_ERROR" }), { code: "NETWORK_ERROR", path });
    } finally {
      global.clearTimeout(timeout);
      externalSignal?.removeEventListener("abort", abortFromCaller);
    }

    if (response.status < 500) confirmConnection();
    else if ([502, 503, 504].includes(response.status)) reportConnectionFailure();

    if (!response.ok) {
      if (response.status === 401 && token && !options.skipAuthClear && !path.includes("/auth/login")) clearAuthSession();
      const error = createApiError("", { statusCode: response.status, path });
      error.message = getSafeErrorMessage(error);
      throw error;
    }

    return data;
  }

  global.NovaAPI = {
    API_BASE,
    apiFetch,
    getToken,
    getCurrentUser,
    setAuthSession,
    clearAuthSession,
    getSessionId,
    getUserErrorMessage: getSafeErrorMessage,
    getConnectionState,
    onConnectionChange,
    retryConnection: () => checkBackendHealth(true),
    resolveImageUrl,
    formatCurrency,
    escapeHtml,
    renderStars,
    showToast,
  };
})(window);
