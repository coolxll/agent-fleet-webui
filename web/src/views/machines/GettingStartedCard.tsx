import type { TranslationKey } from '../../i18n'

type GettingStartedCardProps = {
  isBanner?: boolean
  onDismiss?: () => void
  onOpenInventory: () => void
  onScanFleet: () => void
  scanningFleet: boolean
  t: (k: TranslationKey) => string
  language: string
}

export default function GettingStartedCard({
  isBanner = false,
  onDismiss,
  onOpenInventory,
  onScanFleet,
  scanningFleet,
  t,
  language,
}: GettingStartedCardProps) {
  const isZh = language === 'zh'
  return (
    <div
      style={{
        backgroundColor: 'var(--panel, #161b22)',
        border: '1px solid var(--border, #2a3140)',
        borderRadius: 10,
        padding: isBanner ? '16px 20px' : '36px 32px',
        marginBottom: isBanner ? 16 : 0,
        boxShadow: isBanner ? 'none' : '0 4px 20px rgba(0, 0, 0, 0.25)',
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div
            style={{
              width: isBanner ? 32 : 40,
              height: isBanner ? 32 : 40,
              borderRadius: 8,
              backgroundColor: 'rgba(76, 154, 255, 0.15)',
              border: '1px solid rgba(76, 154, 255, 0.3)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: isBanner ? 16 : 20,
            }}
          >
            🚀
          </div>
          <div>
            <h3 style={{ margin: 0, fontSize: isBanner ? 15 : 18, fontWeight: 700, color: '#f0f6fc' }}>
              {t('onboarding.title')}
            </h3>
            <p style={{ margin: '3px 0 0', fontSize: 13, color: 'var(--muted, #8b95a6)', maxWidth: 700 }}>
              {isBanner ? t('onboarding.banner.tip') : t('onboarding.subtitle')}
            </p>
          </div>
        </div>

        {isBanner && onDismiss && (
          <button
            type="button"
            className="btn small"
            onClick={onDismiss}
            style={{ fontSize: 12, padding: '2px 8px', color: 'var(--muted)' }}
            title={t('onboarding.banner.dismiss')}
          >
            ✕ {t('onboarding.banner.dismiss')}
          </button>
        )}
      </div>

      {/* 3 Steps Grid */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
          gap: 14,
          margin: '18px 0',
        }}
      >
        <div
          style={{
            background: 'var(--panel-2, #1c2230)',
            border: '1px solid var(--border, #2a3140)',
            borderRadius: 8,
            padding: 14,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
            <span
              style={{
                width: 22,
                height: 22,
                borderRadius: '50%',
                backgroundColor: 'var(--accent, #4c9aff)',
                color: '#fff',
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                fontSize: 12,
                fontWeight: 700,
              }}
            >
              1
            </span>
            <strong style={{ fontSize: 13, color: '#f0f6fc' }}>{t('onboarding.step1.title')}</strong>
          </div>
          <div style={{ fontSize: 12, color: 'var(--muted, #8b95a6)', lineHeight: 1.45 }}>
            {t('onboarding.step1.desc')}
          </div>
        </div>

        <div
          style={{
            background: 'var(--panel-2, #1c2230)',
            border: '1px solid var(--border, #2a3140)',
            borderRadius: 8,
            padding: 14,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
            <span
              style={{
                width: 22,
                height: 22,
                borderRadius: '50%',
                backgroundColor: 'var(--accent, #4c9aff)',
                color: '#fff',
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                fontSize: 12,
                fontWeight: 700,
              }}
            >
              2
            </span>
            <strong style={{ fontSize: 13, color: '#f0f6fc' }}>{t('onboarding.step2.title')}</strong>
          </div>
          <div style={{ fontSize: 12, color: 'var(--muted, #8b95a6)', lineHeight: 1.45 }}>
            {t('onboarding.step2.desc')}
          </div>
        </div>

        <div
          style={{
            background: 'var(--panel-2, #1c2230)',
            border: '1px solid var(--border, #2a3140)',
            borderRadius: 8,
            padding: 14,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
            <span
              style={{
                width: 22,
                height: 22,
                borderRadius: '50%',
                backgroundColor: 'var(--accent, #4c9aff)',
                color: '#fff',
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                fontSize: 12,
                fontWeight: 700,
              }}
            >
              3
            </span>
            <strong style={{ fontSize: 13, color: '#f0f6fc' }}>{t('onboarding.step3.title')}</strong>
          </div>
          <div style={{ fontSize: 12, color: 'var(--muted, #8b95a6)', lineHeight: 1.45 }}>
            {t('onboarding.step3.desc')}
          </div>
        </div>
      </div>

      {/* Action CTAs */}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center', marginTop: 12 }}>
        <button
          type="button"
          className="btn primary"
          onClick={onOpenInventory}
          style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
        >
          <span>➕</span>
          <span>{t('onboarding.cta.addHost')}</span>
        </button>

        <button
          type="button"
          className="btn"
          onClick={onOpenInventory}
          style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
        >
          <span>📄</span>
          <span>{t('onboarding.cta.viewInventory')}</span>
        </button>

        <button
          type="button"
          className="btn"
          onClick={onScanFleet}
          disabled={scanningFleet}
          style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
        >
          <span>{scanningFleet ? '⏳' : '🔄'}</span>
          <span>{scanningFleet ? (isZh ? '正在扫描...' : 'Scanning...') : t('onboarding.cta.runScan')}</span>
        </button>
      </div>
    </div>
  )
}
