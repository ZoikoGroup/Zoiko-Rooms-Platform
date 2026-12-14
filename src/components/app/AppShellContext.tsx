"use client";

import { createContext, useContext } from "react";

/** What app-view screens can ask of the signed-in shell (account layout). */
export interface AppShellApi {
  /** Open the full navigation drawer (the website's sidebar), e.g. from Home's menu icon. */
  openMenu: () => void;
  /** Open the "Ask Zoiko" chat assistant. */
  openChat: () => void;
}

const AppShellContext = createContext<AppShellApi>({ openMenu: () => undefined, openChat: () => undefined });

export const AppShellProvider = AppShellContext.Provider;

export function useAppShell(): AppShellApi {
  return useContext(AppShellContext);
}
