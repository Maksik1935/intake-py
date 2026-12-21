import { createContext, useContext } from "react";
import type { User } from "./api";

export interface Session {
  user: User | null;
  notice: string;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
}

export const SessionContext = createContext<Session | null>(null);

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("SessionContext is missing");
  return session;
}

/** Только внутри приватных маршрутов. */
export function useUser(): User {
  return useSession().user!;
}
