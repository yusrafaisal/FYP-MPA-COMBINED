"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import type { Role, User } from "./types";
import { api } from "./api";

interface AuthState {
  user: User | null;
  ready: boolean; // false until we know whether someone is logged in
  login: (username: string, password: string) => Promise<User>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    api.me().then(setUser).catch(() => setUser(null)).finally(() => setReady(true));
  }, []);

  const login = useCallback(async (u: string, p: string) => {
    const me = await api.login(u, p);
    setUser(me);
    return me;
  }, []);

  const logout = useCallback(async () => {
    // Even if the server call fails, forget the user here so the next person can sign in.
    try { await api.logout(); } catch { /* ignore */ } finally { setUser(null); }
  }, []);

  return <AuthContext.Provider value={{ user, ready, login, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be inside AuthProvider");
  return ctx;
}

export const ROLE_LABEL: Record<Role, string> = {
  clinic_staff: "Clinic staff",
  kb_reviewer: "KB reviewer",
  admin: "Admin",
};

/** Which pages each role can open. From the SDS: section 4.5 role table and section 8 navigation.
 *  Audit log goes to admin (the SDS names no role for it; agreed with Yusra).
 *  Dec 2026: admin also gets Patients, only to generate PA requests; clinic staff work from the dashboard's requests. */
export const ROLE_PAGES: Record<Role, string[]> = {
  clinic_staff: ["/home", "/evaluations", "/rule-records"],
  kb_reviewer: ["/review", "/rule-records", "/upload"],
  admin: ["/users", "/audit", "/patients"],
};

/** Where each role lands after login (SDS section 8). */
export const LANDING: Record<Role, string> = {
  clinic_staff: "/home",
  kb_reviewer: "/review",
  admin: "/users",
};
