import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { fmtLocalTime } from "../utils/format";
import { toTraditional } from "./zhToTw";

export type Locale = "zh-CN" | "zh-TW" | "en";

const STORAGE_KEY = "cryptome_lang";

function normalizeLocaleTag(raw: string | null | undefined): Locale | null {
  if (!raw) return null;
  const tag = raw.trim().toLowerCase();
  if (!tag) return null;
  if (
    tag === "zh-tw" ||
    tag === "zh-hk" ||
    tag === "zh-mo" ||
    tag.includes("hant") ||
    tag.startsWith("zh-tw") ||
    tag.startsWith("zh-hk") ||
    tag.startsWith("zh-mo")
  ) {
    return "zh-TW";
  }
  if (tag === "zh" || tag === "zh-cn" || tag === "zh-sg" || tag.startsWith("zh-")) {
    return "zh-CN";
  }
  if (tag === "en" || tag.startsWith("en-")) {
    return "en";
  }
  return null;
}

export function detectInitialLocale(): Locale {
  try {
    const searchParams = new URLSearchParams(window.location.search);
    const urlLang = normalizeLocaleTag(searchParams.get("lang"));
    if (urlLang) return urlLang;

    const hashQuery = window.location.hash.split("?")[1] || "";
    const hashLang = normalizeLocaleTag(new URLSearchParams(hashQuery).get("lang"));
    if (hashLang) return hashLang;

    const stored = normalizeLocaleTag(window.localStorage.getItem(STORAGE_KEY));
    if (stored) return stored;

    const langs =
      navigator.languages && navigator.languages.length > 0
        ? navigator.languages
        : [navigator.language];
    for (const candidate of langs) {
      const matched = normalizeLocaleTag(candidate);
      if (matched) return matched;
      // Non-Chinese, non-English browser locale defaults to English per product spec
      if (candidate && !candidate.toLowerCase().startsWith("zh")) {
        return "en";
      }
    }
  } catch {
    // ignore storage/navigator errors
  }
  return "zh-CN";
}

interface I18nContextValue {
  locale: Locale;
  setLocale: (next: Locale) => void;
  isEn: boolean;
  isZh: boolean;
  t: (zh: string, en: string) => string;
  tZh: (zh: string) => string;
  fmtTime: (iso: string | null | undefined) => string;
}

const I18nContext = createContext<I18nContextValue>({
  locale: "zh-CN",
  setLocale: () => {},
  isEn: false,
  isZh: true,
  t: (zh) => zh,
  tZh: (zh) => zh,
  fmtTime: (iso) => fmtLocalTime(iso, "zh-CN"),
});

export function I18nProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(() => detectInitialLocale());

  const setLocale = useCallback((next: Locale) => {
    setLocaleState(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // ignore storage errors
    }
  }, []);

  useEffect(() => {
    document.documentElement.lang = locale;
    if (locale === "en") {
      document.title = "CryptoMe Quant · Crypto, Decoded for You";
    } else if (locale === "zh-TW") {
      document.title = "CryptoMe Quant · 個人加密量化工作臺";
    } else {
      document.title = "CryptoMe Quant · 个人加密量化工作台";
    }
  }, [locale]);

  const t = useCallback(
    (zh: string, en: string): string => {
      if (locale === "en") return en;
      if (locale === "zh-TW") return toTraditional(zh);
      return zh;
    },
    [locale],
  );

  const tZh = useCallback(
    (zh: string): string => {
      if (locale === "zh-TW") return toTraditional(zh);
      return zh;
    },
    [locale],
  );

  const fmtTime = useCallback(
    (iso: string | null | undefined) => fmtLocalTime(iso, locale),
    [locale],
  );

  const value = useMemo<I18nContextValue>(
    () => ({
      locale,
      setLocale,
      isEn: locale === "en",
      isZh: locale !== "en",
      t,
      tZh,
      fmtTime,
    }),
    [locale, setLocale, t, tZh, fmtTime],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nContextValue {
  return useContext(I18nContext);
}
