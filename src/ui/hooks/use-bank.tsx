/**
 * Which bank this build is. Each bank is its own app: its folder's `main.tsx` passes its declaration
 * (`src/apps/<bank>/ui/bank.tsx`) to `renderBankApp`, the server pins BANK_PROFILE, and the choice
 * travels as the x-bank-profile header.
 */

import { createContext, useContext, useLayoutEffect, useMemo, type ReactNode } from "react";
import type { BankApp } from "@/bank";
import type { BankProfile, ProfileKey } from "@/types/profile";

interface BankContextValue {
  bank: BankProfile;
  key: ProfileKey;
  app: BankApp;
}

const BankContext = createContext<BankContextValue | null>(null);

export function BankProvider({ app, children }: { app: BankApp; children: ReactNode }) {
  const { profile } = app;
  // layout effect: the chart tokens are read from computed styles during render, so the bank
  // attribute must be on <html> before the first paint
  useLayoutEffect(() => {
    document.documentElement.dataset["bank"] = profile.key;
    document.documentElement.lang = "en"; // the desk is written in English; only digits follow the bank
    document.documentElement.classList.add("light"); // AppKit keys its dark theme on :root:not(.light)
    document.title = `${profile.bankName} ${profile.brand.appName}`;
    const icon = document.querySelector<HTMLLinkElement>("link[rel='icon']");
    if (icon) icon.href = `/brand/${profile.key}-favicon.svg`;
  }, [profile]);
  const value = useMemo<BankContextValue>(() => ({ bank: profile, key: profile.key, app }), [profile, app]);
  return <BankContext.Provider value={value}>{children}</BankContext.Provider>;
}

export function useBank(): BankContextValue {
  const ctx = useContext(BankContext);
  if (!ctx) throw new Error("useBank must be used inside BankProvider");
  return ctx;
}
