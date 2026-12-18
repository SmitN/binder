import { create } from "zustand";

import type { Role, UUID } from "@/lib/types";

/** Claims read from the access token (display only; the server is the authority). */
export interface SessionUser {
  id: UUID;
  firmId: UUID;
  role: Role;
}

export type AuthStatus = "unknown" | "authenticated" | "anonymous";

interface AuthState {
  /** Access token lives in memory only. Never localStorage/sessionStorage. */
  accessToken: string | null;
  user: SessionUser | null;
  status: AuthStatus;
  /**
   * Firm name, when this tab knows it (set at registration). There's no
   * "who am I / my firm" endpoint yet, so after a plain login it's unknown.
   */
  firmName: string | null;
  setFirmName: (name: string) => void;
  setAccessToken: (token: string) => void;
  clear: () => void;
}

function decodeClaims(token: string): SessionUser | null {
  try {
    const payload = token.split(".")[1];
    const json = atob(payload.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(payload.length / 4) * 4, "="));
    const claims = JSON.parse(json) as { sub?: string; firm_id?: string; role?: string };
    if (!claims.sub || !claims.firm_id) return null;
    return { id: claims.sub, firmId: claims.firm_id, role: claims.role === "admin" ? "admin" : "preparer" };
  } catch {
    return null;
  }
}

export const useAuthStore = create<AuthState>((set) => ({
  accessToken: null,
  user: null,
  status: "unknown",
  firmName: null,
  setFirmName: (name) => set({ firmName: name }),
  setAccessToken: (token) => set({ accessToken: token, user: decodeClaims(token), status: "authenticated" }),
  clear: () => set({ accessToken: null, user: null, status: "anonymous", firmName: null }),
}));
