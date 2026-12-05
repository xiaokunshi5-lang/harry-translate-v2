import { MoonStar, Sun } from "lucide-react";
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
  const Icon = dark ? Sun : MoonStar;
  return (
    <button
      type="button"
      id={id}
      className="settings-appearance"
      aria-pressed={dark}
      aria-label="夜间模式"
      title={dark ? "切换到浅色外观" : "切换到夜间外观"}
      onClick={onToggle}
    >
      <Icon size={18} aria-hidden="true" />
      <span aria-hidden="true">{dark ? "浅色外观" : "夜间模式"}</span>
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
