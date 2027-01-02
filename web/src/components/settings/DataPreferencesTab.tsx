import type { SystemVersion } from '../../api'
import { useI18n } from '../../i18n'
import type { StatusBanner } from './helpers'
import { AuthTokenSection } from './AuthTokenSection'
import { NotificationsSection } from './NotificationsSection'

export function DataPreferencesTab({
  tokenInput,
  showToken,
  tokenTesting,
  tokenStatusMsg,
  onTokenInputChange,
  onToggleShowToken,
  onSaveToken,
  onTestToken,
  onClearToken,
  webhookEnabled,
  webhookUrl,
  webhookSecret,
  webhookBaseUrl,
  hasWebhookSecret,
  showWebhookSecret,
  webhookTesting,
  webhookSaving,
  webhookStatusMsg,
  onWebhookEnabledChange,
  onWebhookUrlChange,
  onWebhookSecretChange,
  onWebhookBaseUrlChange,
  onToggleShowWebhookSecret,
  onSaveWebhookConfig,
  onTestWebhook,
  exporting,
  onExportJson,
  sysVersion,
  copiedCommit,
  onCopyCommit,
}: {
  tokenInput: string
  showToken: boolean
  tokenTesting: boolean
  tokenStatusMsg: StatusBanner | null
  onTokenInputChange: (val: string) => void
  onToggleShowToken: () => void
  onSaveToken: () => void
  onTestToken: () => void
  onClearToken: () => void
  webhookEnabled: boolean
  webhookUrl: string
  webhookSecret: string
  webhookBaseUrl: string
  hasWebhookSecret: boolean
  showWebhookSecret: boolean
  webhookTesting: boolean
  webhookSaving: boolean
  webhookStatusMsg: StatusBanner | null
  onWebhookEnabledChange: (val: boolean) => void
  onWebhookUrlChange: (val: string) => void
  onWebhookSecretChange: (val: string) => void
  onWebhookBaseUrlChange: (val: string) => void
  onToggleShowWebhookSecret: () => void
  onSaveWebhookConfig: () => void
  onTestWebhook: () => void
  exporting: boolean
  onExportJson: () => void
  sysVersion: SystemVersion | null
  copiedCommit: boolean
  onCopyCommit: (sha: string) => void
}) {
  const { t, language, toggleLanguage } = useI18n()

  return (
    <div>
      <AuthTokenSection
        tokenInput={tokenInput}
        showToken={showToken}
        tokenTesting={tokenTesting}
        tokenStatusMsg={tokenStatusMsg}
        onTokenInputChange={onTokenInputChange}
        onToggleShowToken={onToggleShowToken}
        onSaveToken={onSaveToken}
        onTestToken={onTestToken}
        onClearToken={onClearToken}
      />

      <NotificationsSection
        webhookEnabled={webhookEnabled}
        webhookUrl={webhookUrl}
        webhookSecret={webhookSecret}
        webhookBaseUrl={webhookBaseUrl}
        hasWebhookSecret={hasWebhookSecret}
        showWebhookSecret={showWebhookSecret}
        webhookTesting={webhookTesting}
        webhookSaving={webhookSaving}
        webhookStatusMsg={webhookStatusMsg}
        onWebhookEnabledChange={onWebhookEnabledChange}
        onWebhookUrlChange={onWebhookUrlChange}
        onWebhookSecretChange={onWebhookSecretChange}
        onWebhookBaseUrlChange={onWebhookBaseUrlChange}
        onToggleShowWebhookSecret={onToggleShowWebhookSecret}
        onSaveWebhookConfig={onSaveWebhookConfig}
        onTestWebhook={onTestWebhook}
      />

      <div className="settings-sub-panel" style={{ marginTop: 14 }}>
        <div className="settings-sub-title">
          {language === 'zh' ? '数据导出' : 'Data Export'}
        </div>
        <p className="muted small" style={{ margin: '4px 0 10px' }}>
          {language === 'zh'
            ? '导出经过严格安全脱敏（不包含任何 Token、密钥或私有凭证）的 JSON 全机队数据快照。'
            : 'Download a sanitized JSON export of the entire fleet.'}
        </p>
        <button className="btn primary small" onClick={onExportJson} disabled={exporting}>
          ⬇️{' '}
          {exporting
            ? language === 'zh'
              ? '正在导出...'
              : 'Exporting...'
            : t('nav.exportJson')}
        </button>
      </div>

      <div className="settings-sub-panel" style={{ marginTop: 14 }}>
        <div className="settings-sub-title">{language === 'zh' ? '语言偏好' : 'Language'}</div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginTop: 8 }}>
          <span className="small">
            {language === 'zh' ? '当前语言: 简体中文' : 'Current: English'}
          </span>
          <button className="btn small" onClick={toggleLanguage}>
            🌐 {t('nav.langSwitch')}
          </button>
        </div>
      </div>

      {/* Application Version & Build Metadata Section */}
      <div className="settings-sub-panel" style={{ marginTop: 14 }}>
        <div
          className="settings-sub-title"
          style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}
        >
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <span>🏷️</span>
            <span>{t('version.title')}</span>
          </span>
          {sysVersion && (
            <span
              className={'tag ' + (sysVersion.is_release ? 'ok' : 'unknown')}
              style={{ fontSize: 11, fontWeight: 500 }}
            >
              {sysVersion.is_release ? t('version.release') : t('version.development')}
            </span>
          )}
        </div>
        {sysVersion ? (
          <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span className="muted small">{t('version.systemVersion')}</span>
              <span style={{ fontFamily: 'monospace', fontWeight: 600, fontSize: 13 }}>
                v{sysVersion.version}
              </span>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span className="muted small">{t('version.commit')}</span>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <code
                  style={{
                    fontSize: 12,
                    padding: '2px 6px',
                    background: 'var(--bg-subtle, rgba(255,255,255,0.06))',
                    borderRadius: 4,
                  }}
                  title={sysVersion.commit}
                >
                  {sysVersion.commit_short}
                </code>
                {sysVersion.commit && sysVersion.commit !== 'dev' && (
                  <button
                    type="button"
                    className="btn small"
                    onClick={() => onCopyCommit(sysVersion.commit)}
                    style={{ padding: '2px 8px', fontSize: 11, height: 22 }}
                    title={t('version.copyCommit')}
                  >
                    {copiedCommit
                      ? `✓ ${t('version.commitCopied')}`
                      : `📋 ${t('version.copyCommit')}`}
                  </button>
                )}
              </div>
            </div>

            {sysVersion.build_time && (
              <div
                style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}
              >
                <span className="muted small">{t('version.buildTime')}</span>
                <span className="small muted" style={{ fontFamily: 'monospace' }}>
                  {sysVersion.build_time}
                </span>
              </div>
            )}
          </div>
        ) : (
          <p className="muted small" style={{ margin: '6px 0 0' }}>
            {t('common.loading')}
          </p>
        )}
      </div>
    </div>
  )
}
