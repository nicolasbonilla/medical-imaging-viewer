import axios, { type AxiosError } from 'axios';
import i18n from '@/i18n/config';
import { installAuthInterceptors } from './session';
import { DEFAULT_TIMEOUT_MS } from './requestTimeouts';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

/**
 * Axios instance configured for API requests with authentication.
 *
 * CAPA-015 (RC-069): the bearer token and the 401 handling come from the session service —
 * one silent refresh through the app's own origin (HttpOnly cookie), and if the session cannot be
 * continued the request waits for the user to sign in again in the re-login dialog, then is
 * retried. Unsaved work is never discarded and the browser is never sent to /login from here.
 * (Before: it posted a `refresh_token` from localStorage that never existed, to a route that did
 * not exist.)
 *
 * RC-167 (REQ-SAFE-086, PRB-038): every request is bounded (limits in requestTimeouts.ts). Before, the instance had
 * no timeout: a request the server never answered left a spinner (or a "saving…") on screen for ever. A request that
 * runs out of time carries a clear message (errors.requestTimeout), not "timeout of 60000ms exceeded".
 */
export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: DEFAULT_TIMEOUT_MS,
  headers: {
    'Content-Type': 'application/json',
  },
});

installAuthInterceptors(apiClient);

/** True for an axios error raised because the request ran out of time. */
export function isRequestTimeout(error: unknown): boolean {
  const e = error as AxiosError | null;
  return !!e && (e.code === 'ECONNABORTED' || e.code === 'ETIMEDOUT') && !e.response;
}

apiClient.interceptors.response.use(
  (response) => response,
  (error: AxiosError) => {
    if (isRequestTimeout(error)) {
      const ms = error.config?.timeout || DEFAULT_TIMEOUT_MS;
      error.message = i18n.t('errors.requestTimeout',
        'The server did not answer within {{seconds}} s. Check the connection and try again; if you were saving, '
        + 'check whether the change was stored before repeating it.', { seconds: Math.round(ms / 1000) });
    }
    return Promise.reject(error);
  },
);

export default apiClient;
