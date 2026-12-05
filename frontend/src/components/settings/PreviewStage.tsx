import { useLocale, type Message } from "../../i18n/Locale";
import { ArrowRight, Signal } from "lucide-react";
import {
  IMMERSIVE_TEXT_SHADOW,
  subtitleBackgroundColor,
} from "../../lib/subtitles/subtitleAppearance";
import type {
  LanguageCode,
  SubtitleEmphasis,
  UserSettings,
} from "../../shared/types";

const LANGUAGE_LABELS: Record<LanguageCode, Message> = {
  auto: "自动识别",
  zh: "中文",
  en: "英语",
  fr: "法语",
  es: "西班牙语",
  it: "意大利语",
  ja: "日语",
  ko: "韩语",
  de: "德语",
};

const CAPTION_SAMPLES: Record<Exclude<LanguageCode, "auto">, string> = {
  zh: "欢迎参加今天的会议，我们现在开始。",
  en: "Welcome to today's meeting. We will begin now.",
  fr: "Bienvenue à la réunion. Nous allons commencer.",
  es: "Les damos la bienvenida a la reunión. Vamos a empezar.",
  it: "Benvenuti alla riunione. Stiamo per iniziare.",
  ja: "本日の会議にご参加いただきありがとうございます。それでは始めます。",
  ko: "오늘 회의에 참석해 주셔서 감사합니다. 지금 시작하겠습니다.",
  de: "Willkommen zur heutigen Besprechung. Wir fangen jetzt an.",
};

function emphasisWeight(
  role: "source" | "target",
  emphasis: SubtitleEmphasis,
): { fontWeight: number; opacity: number } {
  if (emphasis === "balanced") return { fontWeight: 500, opacity: 0.9 };
  const primary =
    (emphasis === "translation_primary" && role === "target") ||
    (emphasis === "source_primary" && role === "source");
  return primary
    ? { fontWeight: 600, opacity: 1 }
    : { fontWeight: 400, opacity: 0.72 };
}

export function PreviewStage({
  draft,
  needsSetup,
}: {
  draft: UserSettings;
  needsSetup: boolean;
}) {
  const { t } = useLocale();
  const sourceLanguage = draft.source_lang === "auto"
    ? (draft.target_lang === "zh" ? "en" : "zh")
    : draft.source_lang;
  const showSource = draft.subtitle_display_mode !== "translation";
  const showTarget = draft.subtitle_display_mode !== "original";
  const sourceStyle = emphasisWeight("source", draft.subtitle_emphasis);
  const targetStyle = emphasisWeight("target", draft.subtitle_emphasis);
  const textShadow = draft.overlay_immersive
    ? IMMERSIVE_TEXT_SHADOW
    : undefined;
  const rows = [
    showSource
      ? {
          role: "source" as const,
          style: {
            ...sourceStyle,
            color: draft.mic_subtitle_color,
            fontSize: draft.source_font_size,
            textShadow,
          },
          content: CAPTION_SAMPLES[sourceLanguage],
          lang: sourceLanguage,
        }
      : null,
    showTarget
      ? {
          role: "target" as const,
          style: {
            ...targetStyle,
            color: draft.subtitle_color,
            fontSize: draft.target_font_size,
            textShadow,
          },
          content: CAPTION_SAMPLES[draft.target_lang],
          lang: draft.target_lang,
        }
      : null,
  ].filter((row) => row !== null);
  if (draft.bilingual_layout_order === "target_top") rows.reverse();
  return (
    <section
      className="preview-stage"
      data-needs-setup={needsSetup}
      data-presentation={
        draft.overlay_immersive ? "background-blend" : "standard"
      }
      aria-label={t("实时字幕预览")}
    >
      <div className="preview-stage__meta">
        <span className="preview-stage__route">
          {t(LANGUAGE_LABELS[draft.source_lang])}
          <ArrowRight size={14} role="img" aria-label={t("翻译为")} />
          {t(LANGUAGE_LABELS[draft.target_lang])}
        </span>
        <span className="preview-stage__status">
          <Signal size={15} />
          {needsSetup ? t("等待密钥") : t("等待实时会话")}
        </span>
      </div>

      <div
        className="preview-stage__subtitle"
        style={{
          background: draft.overlay_immersive
            ? "transparent"
            : subtitleBackgroundColor(draft.background_opacity),
          textAlign: draft.subtitle_alignment,
          lineHeight: draft.line_height_multiplier,
        }}
      >
        <div>
          {rows.map((row, index) =>
            row.role === "source" ? (
              <p
                key={row.role}
                lang={row.lang}
                className={
                  draft.show_subtitle_dividers && index < rows.length - 1
                    ? "has-divider"
                    : ""
                }
                style={row.style}
              >
                {row.content}
              </p>
            ) : (
              <strong key={row.role} lang={row.lang} style={row.style}>
                {row.content}
              </strong>
            ),
          )}
        </div>
      </div>

      <div className="preview-stage__footer">
        <span>{draft.active_model}</span>
        <span>{t("原文 {0}px · 译文 {1}px", draft.source_font_size, draft.target_font_size)}</span>
        <span>{draft.line_height_multiplier.toFixed(2)}× · {t("{0}% 背景", draft.background_opacity)}</span>
      </div>
    </section>
  );
}
