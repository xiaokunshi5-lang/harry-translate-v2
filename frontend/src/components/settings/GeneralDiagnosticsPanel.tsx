import { useLocale } from "../../i18n/Locale";
import type { ReactNode } from "react";
import {
  Download,
  Gauge,
  LockKeyhole,
  Server,
  TerminalSquare,
} from "lucide-react";
import type { HealthResponse } from "../../shared/types";
import { SettingsSection } from "./Controls";

export function GeneralDiagnosticsPanel({
  headerAction,
  health,
  needsSetup,
}: {
  headerAction?: ReactNode;
  health: HealthResponse | null;
  needsSetup: boolean;
}) {
  const { t } = useLocale();
  return (
    <div className="settings-panel-stack">
      <SettingsSection
        headerAction={headerAction}
        title={t("运行诊断")}
        description={t("本地 Sidecar 的运行状态。")}
      >
        <div className="settings-diagnostic-overview">
          <dl className="settings-diagnostic-metrics" aria-label={t("运行环境")}>
            <div className="settings-diagnostic-metric">
              <dt><Server size={15} aria-hidden="true" />{t("本地端口")}</dt>
              <dd>{health?.port || "—"}</dd>
            </div>
            <div className="settings-diagnostic-metric">
              <dt><TerminalSquare size={15} aria-hidden="true" />Python</dt>
              <dd>{health?.python_version || "—"}</dd>
            </div>
            <div className="settings-diagnostic-metric">
              <dt><LockKeyhole size={15} aria-hidden="true" />TLS</dt>
              <dd>{t("certifi 校验")}</dd>
            </div>
            <div className="settings-diagnostic-metric">
              <dt><Gauge size={15} aria-hidden="true" />{t("云端状态")}</dt>
              <dd>{needsSetup ? t("未配置") : t("由 WS 驱动")}</dd>
            </div>
          </dl>
          <dl className="settings-diagnostic-environment" aria-label={t("本地配置")}>
            <div>
              <dt>{t("音频后端")}</dt>
              <dd>{health?.audio_backend || "unavailable"}</dd>
            </div>
            <div>
              <dt>{t("环境文件")}</dt>
              <dd>{health?.env_exists ? ".env · 0600" : t("缺失")}</dd>
            </div>
            <div>
              <dt>API Key</dt>
              <dd>{health?.key_mask || t("未配置")}</dd>
            </div>
          </dl>
        </div>
      </SettingsSection>

      <SettingsSection title={t("会话与导出")}>
        <div className="settings-feature-card">
          <Download size={21} />
          <span>
            <strong>{t("MD / SRT / JSON 导出")}</strong>
            <small>{t("按窗口与时间顺序原子写盘，尚未开放。")}</small>
          </span>
          <em>{t("后续")}</em>
        </div>
      </SettingsSection>
    </div>
  );
}
