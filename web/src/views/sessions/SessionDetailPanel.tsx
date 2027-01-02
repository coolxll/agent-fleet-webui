import type { SessionSummary, SessionTranscriptResponse } from '../../api'
import AgentIcon from '../../components/AgentIcon'
import { TranscriptTurnRow } from '../../components/TranscriptFormatter'
import { useI18n } from '../../i18n'
import { formatSessionTime, type ViewMode } from './helpers'

export function SessionDetailPanel({
  selectedSession,
  transcript,
  loadingTranscript,
  copied,
  onSwitchViewAndFilter,
  onTogglePin,
  onExportMarkdown,
  onCopyCommand,
}: {
  selectedSession: SessionSummary | null
  transcript: SessionTranscriptResponse | null
  loadingTranscript: boolean
  copied: boolean
  onSwitchViewAndFilter: (mode: ViewMode, filterVal?: string) => void
  onTogglePin: (sid: string) => void
  onExportMarkdown: () => void
  onCopyCommand: (cmd: string) => void
}) {
  const { t } = useI18n()

  return (
    <div className="sessions-detail-panel">
      {!selectedSession ? (
        <div className="sessions-empty-detail">
          <span style={{ fontSize: 36, opacity: 0.6 }}>💬</span>
          <p style={{ marginTop: 12, color: 'var(--muted)', fontSize: 14 }}>
            {t('sessions.selectPrompt')}
          </p>
        </div>
      ) : (
        <div className="session-viewer-wrapper">
          {/* Header Bar */}
          <div className="session-viewer-header">
            <div>
              {/* Interactive Breadcrumb Bar */}
              <div className="session-breadcrumb-bar">
                <button
                  className="session-breadcrumb-btn"
                  onClick={() => onSwitchViewAndFilter('machine', selectedSession.host_name)}
                  title={`Filter by machine: ${selectedSession.host_name}`}
                >
                  🖥️ {selectedSession.host_name}
                </button>
                <span className="session-breadcrumb-sep">/</span>
                <button
                  className="session-breadcrumb-btn"
                  onClick={() =>
                    onSwitchViewAndFilter(
                      'project',
                      selectedSession.project_name || selectedSession.project_path || ''
                    )
                  }
                  title={`Filter by project: ${selectedSession.project_name}`}
                >
                  📁 {selectedSession.project_name || 'workspace'}
                </button>
                <span className="session-breadcrumb-sep">/</span>
                <button
                  className="session-breadcrumb-btn"
                  onClick={() => onSwitchViewAndFilter('agent', selectedSession.agent_id)}
                  title={`Filter by agent: ${selectedSession.agent_id}`}
                >
                  <AgentIcon agent={selectedSession.agent_id} size={14} />
                  <span>{selectedSession.agent_id}</span>
                </button>
              </div>

              <h2 className="session-viewer-title">{selectedSession.title}</h2>
            </div>

            <div style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}>
              <button
                className="btn"
                onClick={() => onTogglePin(selectedSession.id)}
                title={selectedSession.is_pinned ? t('sessions.unpin') : t('sessions.pin')}
              >
                {selectedSession.is_pinned
                  ? '⭐ ' + t('sessions.pinnedOnly')
                  : '☆ ' + t('sessions.pin')}
              </button>

              <button
                className="btn"
                onClick={onExportMarkdown}
                disabled={!transcript || transcript.turns.length === 0}
                title={t('sessions.exportMarkdown')}
              >
                📥 {t('sessions.exportMarkdown')}
              </button>
            </div>
          </div>

          {/* Terminal Resume Box */}
          <div className="session-resume-banner">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
              <span style={{ fontSize: 14 }}>💻</span>
              <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--accent)' }}>
                {t('sessions.resumeCmd')}
              </span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <code className="session-resume-code">{selectedSession.resume_command}</code>
              <button
                className="btn"
                onClick={() => onCopyCommand(selectedSession.resume_command)}
                style={{ flexShrink: 0 }}
              >
                {copied ? `✓ ${t('sessions.copied')}` : `📋 ${t('sessions.copyCmd')}`}
              </button>
            </div>
          </div>

          {/* Privacy Shield Banner */}
          {transcript && transcript.has_secrets_masked && (
            <div className="session-privacy-banner">
              <span>🔒</span>
              <span>{t('sessions.maskedCount', { count: transcript.masked_count })}</span>
            </div>
          )}

          {/* Transcript Chat Flow */}
          <div className="session-transcript-flow">
            {loadingTranscript ? (
              <div style={{ padding: 40, textAlign: 'center', color: 'var(--muted)' }}>
                {t('common.loading')}
              </div>
            ) : !transcript || transcript.turns.length === 0 ? (
              <div style={{ padding: 40, textAlign: 'center', color: 'var(--muted)' }}>
                {t('sessions.empty')}
              </div>
            ) : (
              transcript.turns.map((turn, idx) => (
                <TranscriptTurnRow
                  key={idx}
                  turn={turn}
                  agentId={selectedSession.agent_id}
                  formatTime={formatSessionTime}
                />
              ))
            )}
          </div>
        </div>
      )}
    </div>
  )
}
