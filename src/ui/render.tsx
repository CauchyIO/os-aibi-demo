/** Mounts a bank's app: the bank's folder calls this from its `main.tsx` with its declaration. */

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./app";
import type { BankApp } from "./bank";
import { AskPanelProvider } from "./hooks/use-ask-panel";
import { BankProvider } from "./hooks/use-bank";
import "./index.css";

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 60_000, retry: 1, refetchOnWindowFocus: false } },
});

export function renderBankApp(app: BankApp): void {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <BankProvider app={app}>
            {/* above the routes, so the Ask panel's conversation stays while the user navigates (CAU-2213) */}
            <AskPanelProvider>
              <App />
            </AskPanelProvider>
          </BankProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </StrictMode>,
  );
}
