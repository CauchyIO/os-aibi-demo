/**
 * A bank's profile: the shape of `src/apps/<bank>/profile.json`, which the bank's client imports and the
 * engine reads (`bookdesk/profiles.py`, GET /api/profiles). The shared UI names no bank; each build
 * carries the one profile its app folder declares.
 */

/** A bank's key, the `key` of its profile. */
export type ProfileKey = string;

export interface BankBrand {
  /** What the sidebar and the landing page call the desk. */
  appName: string;
  /** One line under the name on the landing page, in the bank's own voice. */
  tagline: string;
  /** Typeface roles, for the record; the files live in the bank's ui/public/fonts. */
  display: string;
  text: string;
  /** Hex of the brand's primary and the one secondary used on the desk. */
  primary: string;
  secondary: string;
}

export interface BankProfile {
  key: ProfileKey;
  bankName: string;
  shortName: string;
  /** ISO country code. */
  country: string;
  /** ISO currency code, the one every amount is shown in. */
  currency: string;
  locale: string;
  /** The question the whole app answers for this bank. */
  headline: string;
  /** Window of the dataset, inclusive month labels. */
  window: { from: string; to: string };
  /** Example the customer search shows, a surname common in the bank's data. */
  searchExample: string;
  /** Local dev port of this bank's client; the API is shared on 8000. */
  devPort: number;
  brand: BankBrand;
}
