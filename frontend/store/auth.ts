import { create } from "zustand";

import type { MeOut, Role, UUID } from "@/lib/types";

/** The signed-in user. Comes from GET /api/auth/me, never from decoding the JWT. */
export interface SessionUser {
  id: UUID;
  email: string;
  role: Role;
  firmId: UUID;
  firmName: string;
}

export type AuthStatus = "unknown" | "authenticated" | "anonymous";

interface AuthState {
  /** Access token lives in memory only. Never localStorage/sessionStorage. */
  accessToken: string | null;
  /** Null until /api/auth/me has answered. */
  user: SessionUser | null;
  status: AuthStatus;
  setAccessToken: (token: string) => void;
  setMe: (me: MeOut) => void;
  clear: () => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  accessToken: null,
  user: null,
  status: "unknown",
  setAccessToken: (token) => set({ accessToken: token, status: "authenticated" }),
  setMe: (me) =>
    set({ user: { id: me.id, email: me.email, role: me.role, firmId: me.firm_id, firmName: me.firm_name } }),
  clear: () => set({ accessToken: null, user: null, status: "anonymous" }),
}));
