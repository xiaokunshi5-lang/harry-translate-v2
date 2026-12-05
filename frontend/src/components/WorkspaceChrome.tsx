import { useLocale } from "../i18n/Locale";
import { Languages, MoonStar, Sun } from "lucide-react";
import { useEffect, useState } from "react";

const DARK_SCHEME = "(prefers-color-scheme: dark)";

function isSystemDark() {
  return typeof window.matchMedia === "function" && window.matchMedia(DARK_SCHEME).matches;
}

function readAppearanceOverride() {
  const appearance = new URLSearchParams(window.location.search).get("appearance");
  return appearance === "dark" ? true : appearance === "light" ? false : null;
}

export function useWorkspaceAppearance() {
  const [override, setOverride] = useState(readAppearanceOverride);
  const [systemDark, setSystemDark] = useState(isSystemDark);
  const dark = override ?? systemDark;

  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const media = window.matchMedia(DARK_SCHEME);
    const update = (event: MediaQueryListEvent) => setSystemDark(event.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  return {
    dark,
    appearance: dark ? "dark" : "light",
    workspaceHref: (path: string) => override === null
      ? path
      : `${path}?appearance=${override ? "dark" : "light"}`,
    toggleAppearance: () => {
      const nextDark = !dark;
      const url = new URL(window.location.href);
      url.searchParams.set("appearance", nextDark ? "dark" : "light");
      window.history.replaceState(window.history.state, "", url);
      setOverride(nextDark);
    },
  };
}

export function AppearanceButton({ id, dark, onToggle }: {
  id: string;
  dark: boolean;
  onToggle: () => void;
}) {
  const { t } = useLocale();
  const Icon = dark ? Sun : MoonStar;
  return (
    <button
      type="button"
      id={id}
      className="settings-appearance"
      aria-pressed={dark}
      aria-label={t("夜间模式")}
      title={dark ? t("切换到浅色外观") : t("切换到夜间外观")}
      onClick={onToggle}
    >
      <Icon size={18} aria-hidden="true" />
      <span aria-hidden="true">{dark ? t("浅色外观") : t("夜间模式")}</span>
    </button>
  );
}

export function BrandMark() {
  return (
    <span className="settings-brand__mark" aria-hidden="true">
      <svg viewBox="0 0 32 32" fill="none" width="28" height="28">
        <path d="M5 9h13M5 14h9M5 20h17M5 25h13" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
        <path d="m22 9 5 5-5 5" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </span>
  );
}

export function InterfaceLanguageButton() {
  const { locale, setLocale, t } = useLocale();
  const next = locale === "en" ? "zh-CN" : "en";
  const label = t(next === "en" ? "切换到英文界面" : "切换到简体中文界面");
  return (
    <button
      type="button"
      className="settings-appearance interface-language"
      aria-label={label}
      title={label}
      onClick={() => setLocale(next)}
    >
      <Languages size={18} aria-hidden="true" />
      <span lang={next}>{next === "en" ? "English" : "简体中文"}</span>
    </button>
  );
}
