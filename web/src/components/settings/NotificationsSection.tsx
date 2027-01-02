import { useI18n } from '../../i18n'
import type { StatusBanner } from './helpers'

export function NotificationsSection({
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
}: {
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
}) {
  const { t, language } = useI18n()

  return (
    <div className="settings-sub-panel" style={{ marginTop: 14 }}>
      <div
        className="settings-sub-title"
        style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}
      >
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <span>🔔</span>
          <span>{t('notifications.title')}</span>
        </span>
        <span
          className={'tag ' + (webhookEnabled && webhookUrl ? 'ok' : 'unknown')}
          style={{ fontSize: 11, fontWeight: 500 }}
        >
          {webhookEnabled && webhookUrl
            ? t('notifications.statusConfigured')
            : t('notifications.statusNone')}
        </span>
      </div>
      <p className="muted small" style={{ margin: '6px 0 12px', lineHeight: 1.5 }}>
        {t('notifications.desc')}
      </p>

      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, cursor: 'pointer' }}>
          <input
            type="checkbox"
            checked={webhookEnabled}
            onChange={(e) => onWebhookEnabledChange(e.target.checked)}
          />
          <span style={{ fontSize: 13, fontWeight: 500 }}>{t('notifications.enabled')}</span>
        </label>

        <div>
          <label className="muted small" style={{ display: 'block', marginBottom: 4 }}>
            {t('notifications.url')}
          </label>
          <input
            type="text"
            value={webhookUrl}
            onChange={(e) => onWebhookUrlChange(e.target.value)}
            placeholder={t('notifications.urlPlaceholder')}
            style={{
              width: '100%',
              fontFamily: 'monospace',
              fontSize: 13,
              boxSizing: 'border-box',
            }}
          />
        </div>

        <div>
          <label className="muted small" style={{ display: 'block', marginBottom: 4 }}>
            {t('notifications.secret')}
          </label>
          <div style={{ position: 'relative' }}>
            <input
              type={showWebhookSecret ? 'text' : 'password'}
              value={webhookSecret}
              onChange={(e) => onWebhookSecretChange(e.target.value)}
              placeholder={
                hasWebhookSecret && !webhookSecret
                  ? language === 'zh'
                    ? '已配置密钥 (留空保持不变)'
                    : 'Configured (leave blank to keep)'
                  : t('notifications.secretPlaceholder')
              }
              style={{
                width: '100%',
                paddingRight: 64,
                fontFamily: 'monospace',
                fontSize: 13,
                boxSizing: 'border-box',
              }}
            />
            <button
              type="button"
              className="btn small"
              onClick={onToggleShowWebhookSecret}
              style={{
                position: 'absolute',
                right: 4,
                top: '50%',
                transform: 'translateY(-50%)',
                padding: '2px 8px',
                fontSize: 11,
                height: 24,
              }}
              title={showWebhookSecret ? t('auth.hide') : t('auth.show')}
            >
              {showWebhookSecret ? t('auth.hide') : t('auth.show')}
            </button>
          </div>
        </div>

        <div>
          <label className="muted small" style={{ display: 'block', marginBottom: 4 }}>
            {t('notifications.baseUrl')}
          </label>
          <input
            type="text"
            value={webhookBaseUrl}
            onChange={(e) => onWebhookBaseUrlChange(e.target.value)}
            placeholder={t('notifications.baseUrlPlaceholder')}
            style={{
              width: '100%',
              fontFamily: 'monospace',
              fontSize: 13,
              boxSizing: 'border-box',
            }}
          />
        </div>

        <div style={{ display: 'flex', gap: 8, marginTop: 4 }}>
          <button
            className="btn primary small"
            onClick={onSaveWebhookConfig}
            disabled={webhookSaving}
          >
            💾 {webhookSaving ? t('common.loading') : t('notifications.save')}
          </button>
          <button
            className="btn small"
            onClick={onTestWebhook}
            disabled={webhookTesting || (!webhookUrl && !webhookEnabled)}
          >
            {webhookTesting ? t('notifications.testing') : `⚡ ${t('notifications.test')}`}
          </button>
        </div>

        {webhookStatusMsg && (
          <div
            className={webhookStatusMsg.type === 'ok' ? 'tag ok' : 'err'}
            style={{ display: 'block', padding: '6px 10px', marginTop: 4 }}
          >
            {webhookStatusMsg.text}
          </div>
        )}
      </div>
    </div>
  )
}
