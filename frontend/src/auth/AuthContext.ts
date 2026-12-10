import { createContext } from "react";
import type { AccountCredentials, AuthUser, RegistrationStatus } from "./types";

export type AuthState = Readonly<{
  phase: "loading" | "authenticated" | "anonymous" | "error";
  user: AuthUser | null;
  registration: RegistrationStatus | null;
  error: string;
}>;

export type AuthContextValue = AuthState & Readonly<{
  refresh: () => Promise<void>;
  revalidate: () => Promise<void>;
  login: (credentials: AccountCredentials) => Promise<void>;
  register: (credentials: AccountCredentials) => Promise<void>;
  logout: () => Promise<void>;
}>;

export const AuthContext = createContext<AuthContextValue | null>(null);
