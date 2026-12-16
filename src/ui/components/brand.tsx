/**
 * The bank's official logo, the file its folder ships under `public/brand/` and shows as is
 * (`src/apps/<bank>/ui/brand.tsx`), never recoloured, cropped or redrawn (CAU-2216). This file places it:
 * the sidebar header, with the desk's name beneath. The logo already sets the bank's name, so the name
 * is not set again beside it.
 */

import { useBank } from "@/hooks/use-bank";

/** The logo and the app's name in the sidebar's ink, apart from the muted group labels below. `onDark` switches the name, never the logo. */
export function BrandLogo({ onDark = false, className = "" }: { onDark?: boolean; className?: string }) {
  const { bank, app } = useBank();
  return (
    <span className={`flex flex-col items-start gap-1.5 ${className}`}>
      <app.Logo />
      <span className={`text-xs font-medium ${onDark ? "text-[var(--sidebar-foreground)]" : "text-[var(--foreground)]"}`}>{bank.brand.appName}</span>
    </span>
  );
}
