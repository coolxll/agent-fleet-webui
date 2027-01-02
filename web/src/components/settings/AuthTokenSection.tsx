import { getApiToken } from '../../api'
import { useI18n } from '../../i18n'
import type { StatusBanner } from './helpers'

export function AuthTokenSection({
  tokenInput,
  showToken,
  tokenTesting,
  tokenStatusMsg,
  onTokenInputChange,
  onToggleShowToken,
  onSaveToken,
  onTestToken,
  onClearToken,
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
}) {
  const { t } = useI18n()
  const hasStoredToken = Boolean(getApiToken())

  return (
    <div className="settings-sub-panel">
      <div
        className="settings-sub-title"
        style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}
      >
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <span>🔒</span>
          <span>{t('auth.title')}</span>
        </span>
        <span
          className={'tag ' + (hasStoredToken ? 'ok' : 'unknown')}
          style={{ fontSize: 11, fontWeight: 500 }}
        >
          {hasStoredToken ? t('auth.statusConfigured') : t('auth.statusNone')}
        </span>
      </div>
      <p className="muted small" style={{ margin: '6px 0 12px', lineHeight: 1.5 }}>
        {t('auth.desc')}
      </p>

      <div
        style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 8 }}
      >
        <div style={{ position: 'relative', flex: 1, minWidth: 240 }}>
          <input
            type={showToken ? 'text' : 'password'}
            value={tokenInput}
            onChange={(e) => onTokenInputChange(e.target.value)}
            placeholder={t('auth.placeholder')}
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
            onClick={onToggleShowToken}
            style={{
              position: 'absolute',
              right: 4,
              top: '50%',
              transform: 'translateY(-50%)',
              padding: '2px 8px',
              fontSize: 11,
              height: 24,
            }}
            title={showToken ? t('auth.hide') : t('auth.show')}
          >
            {showToken ? t('auth.hide') : t('auth.show')}
          </button>
        </div>

        <button className="btn primary small" onClick={onSaveToken} title={t('auth.save')}>
          💾 {t('auth.save')}
        </button>

        <button
          className="btn small"
          onClick={onTestToken}
          disabled={tokenTesting}
          title={t('auth.test')}
        >
          {tokenTesting ? t('auth.testing') : `🔍 ${t('auth.test')}`}
        </button>

        {hasStoredToken && (
          <button
            className="btn small"
            onClick={onClearToken}
            title={t('auth.clear')}
            style={{ color: 'var(--err, #f85149)' }}
          >
            ✕ {t('auth.clear')}
          </button>
        )}
      </div>

      {tokenStatusMsg && (
        <div
          className={tokenStatusMsg.type === 'ok' ? 'tag ok' : 'err'}
          style={{ display: 'block', padding: '6px 10px', marginTop: 8 }}
        >
          {tokenStatusMsg.text}
        </div>
      )}
    </div>
  )
}
