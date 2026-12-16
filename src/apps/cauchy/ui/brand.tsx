/**
 * Cauchy Bank's logo: the file from the Cauchy media pack (`public/brand/cauchy-logo.svg`, its source and
 * sha256 in `public/brand/SOURCE.md`), shown as is on the white sidebar.
 */

import type { LogoProps } from "@/bank";

export function CauchyLogo({ className = "" }: LogoProps) {
  return <img src="/brand/cauchy-logo.svg" alt="Cauchy Bank" width={144} height={36} className={`block h-auto w-36 ${className}`} />;
}
