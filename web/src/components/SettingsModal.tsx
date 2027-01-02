import { useI18n } from '../i18n'
import { useSettingsModalState } from './settings/useSettingsModalState'
import { InventoryTab } from './settings/InventoryTab'
import { ScheduleTab } from './settings/ScheduleTab'
import { DataPreferencesTab } from './settings/DataPreferencesTab'

type Props = {
  isOpen: boolean
  onClose: () => void
  onDataChanged?: () => void
}

export default function SettingsModal({ isOpen, onClose, onDataChanged }: Props) {
  const { t, language } = useI18n()
  const state = useSettingsModalState({ isOpen, onDataChanged, t })

  if (!isOpen) return null

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card settings-modal-card"
        onClick={(e) => e.stopPropagation()}
        style={{
          maxWidth: state.activeTab === 'inventory' ? 980 : 680,
          width: '95vw',
          maxHeight: '88vh',
          display: 'flex',
          flexDirection: 'column',
          transition: 'max-width 0.2s ease',
        }}
      >
        <div className="modal-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ fontSize: 18 }}>⚙️</span>
            <span style={{ fontWeight: 600, fontSize: 16 }}>
              {language === 'zh' ? '管理设置' : 'Fleet Settings'}
            </span>
          </div>
          <button className="btn small" onClick={onClose} style={{ padding: '3px 9px' }}>
            ✕
          </button>
        </div>

        <div className="settings-nav-tabs">
          <button
            className={state.activeTab === 'inventory' ? 'active' : ''}
            onClick={() => state.setActiveTab('inventory')}
          >
            {language === 'zh' ? '主机资产纳管' : 'Inventory & Hosts'}
          </button>
          <button
            className={state.activeTab === 'schedule' ? 'active' : ''}
            onClick={() => state.setActiveTab('schedule')}
          >
            {t('schedule.title')}
          </button>
          <button
            className={state.activeTab === 'data' ? 'active' : ''}
            onClick={() => state.setActiveTab('data')}
          >
            {language === 'zh' ? '数据与偏好' : 'Data & Preferences'}
          </button>
        </div>

        <div className="modal-body" style={{ flex: 1, overflowY: 'auto' }}>
          {state.authRequired && (
            <div
              className="err"
              style={{
                marginBottom: 12,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 8,
                flexWrap: 'wrap',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <span>🔒</span>
                <span>{t('auth.requiredNotice')}</span>
              </div>
              {state.activeTab !== 'data' && (
                <button
                  className="btn small primary"
                  onClick={() => state.setActiveTab('data')}
                  style={{ fontSize: 11, padding: '2px 8px' }}
                >
                  {t('auth.switchTabHint')} →
                </button>
              )}
            </div>
          )}
          {state.msg && (
            <div
              className="tag ok"
              style={{ display: 'block', padding: '6px 10px', marginBottom: 12 }}
            >
              {state.msg}
            </div>
          )}
          {state.error && !state.authRequired && (
            <div className="err" style={{ marginBottom: 12 }}>
              {state.error}
            </div>
          )}

          {state.activeTab === 'inventory' && (
            <InventoryTab
              runtimes={state.runtimes}
              onDataChanged={onDataChanged}
              onToggleRuntime={state.handleToggleRuntime}
              onDeleteRuntime={state.handleDeleteRuntime}
            />
          )}

          {state.activeTab === 'schedule' && (
            <ScheduleTab
              schedule={state.schedule}
              overview={state.overview}
              onSaveSchedule={state.handleSaveSchedule}
            />
          )}

          {state.activeTab === 'data' && (
            <DataPreferencesTab
              tokenInput={state.tokenInput}
              showToken={state.showToken}
              tokenTesting={state.tokenTesting}
              tokenStatusMsg={state.tokenStatusMsg}
              onTokenInputChange={state.setTokenInput}
              onToggleShowToken={() => state.setShowToken(!state.showToken)}
              onSaveToken={state.handleSaveToken}
              onTestToken={state.handleTestToken}
              onClearToken={state.handleClearToken}
              webhookEnabled={state.webhookEnabled}
              webhookUrl={state.webhookUrl}
              webhookSecret={state.webhookSecret}
              webhookBaseUrl={state.webhookBaseUrl}
              hasWebhookSecret={state.hasWebhookSecret}
              showWebhookSecret={state.showWebhookSecret}
              webhookTesting={state.webhookTesting}
              webhookSaving={state.webhookSaving}
              webhookStatusMsg={state.webhookStatusMsg}
              onWebhookEnabledChange={state.setWebhookEnabled}
              onWebhookUrlChange={state.setWebhookUrl}
              onWebhookSecretChange={state.setWebhookSecret}
              onWebhookBaseUrlChange={state.setWebhookBaseUrl}
              onToggleShowWebhookSecret={() =>
                state.setShowWebhookSecret(!state.showWebhookSecret)
              }
              onSaveWebhookConfig={state.handleSaveWebhookConfig}
              onTestWebhook={state.handleTestWebhook}
              exporting={state.exporting}
              onExportJson={state.handleExportJson}
              sysVersion={state.sysVersion}
              copiedCommit={state.copiedCommit}
              onCopyCommit={state.handleCopyCommit}
            />
          )}
        </div>

        <div
          className="modal-foot"
          style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}
        >
          <div className="small muted" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            {state.sysVersion && (
              <>
                <span>Agent Fleet v{state.sysVersion.version}</span>
                <span>•</span>
                <span style={{ fontFamily: 'monospace' }}>{state.sysVersion.commit_short}</span>
              </>
            )}
          </div>
          <button className="btn" onClick={onClose}>
            {t('common.close')}
          </button>
        </div>
      </div>
    </div>
  )
}
