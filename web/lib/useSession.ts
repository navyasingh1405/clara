"use client";

import { useCallback, useEffect, useState } from "react";
import { API } from "./format";

export interface Workspace {
  id: number;
  name: string;
  slug: string;
}

export interface SessionUser {
  id: number;
  email: string;
  full_name: string;
  role: string;
  workspace: Workspace;
}

/** Credentials must be included on every call — the session lives in an
 *  httpOnly cookie, which is precisely why JavaScript cannot read it. */
export async function apiFetch(path: string, init: RequestInit = {}) {
  return fetch(`${API}${path}`, { ...init, credentials: "include" });
}

export function useSession() {
  const [user, setUser] = useState<SessionUser | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const response = await apiFetch("/api/auth/me");
      const body = await response.json();
      setUser(body.user ?? null);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const signOut = useCallback(async () => {
    await apiFetch("/api/auth/signout", { method: "POST" });
    setUser(null);
    window.location.href = "/";
  }, []);

  return { user, loading, refresh, signOut };
}
