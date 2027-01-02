import type React from 'react'
import type { GitHubIssue, GitHubPullRequest } from '../../taskApi'

export function NewGitHubIssueModal({
  title,
  labels,
  body,
  submitting,
  onTitleChange,
  onLabelsChange,
  onBodyChange,
  onSubmit,
  onClose,
}: {
  title: string
  labels: string
  body: string
  submitting: boolean
  onTitleChange: (val: string) => void
  onLabelsChange: (val: string) => void
  onBodyChange: (val: string) => void
  onSubmit: (e: React.FormEvent) => void
  onClose: () => void
}) {
  return (
    <div className="task-modal-backdrop" onClick={onClose}>
      <section
        className="task-modal"
        style={{ maxWidth: 680 }}
        role="dialog"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="task-board-heading">
          <h2>➕ 提出新 GitHub Issue (规范模板)</h2>
          <button className="btn small" onClick={onClose}>
            ✕
          </button>
        </div>
        <form onSubmit={onSubmit}>
          <label>
            Issue 标题 *
            <input
              required
              placeholder="feat(scope): 详细描述交付物"
              value={title}
              onChange={(e) => onTitleChange(e.target.value)}
            />
          </label>
          <label>
            标签 (Labels，逗号分隔)
            <input
              placeholder="feat, enhancement"
              value={labels}
              onChange={(e) => onLabelsChange(e.target.value)}
            />
          </label>
          <label>
            Issue 描述模板 (遵循 AGENTS.md 规范)
            <textarea
              rows={12}
              className="mono"
              style={{ fontSize: 12 }}
              value={body}
              onChange={(e) => onBodyChange(e.target.value)}
            />
          </label>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 12 }}>
            <button type="button" className="btn" onClick={onClose}>
              取消
            </button>
            <button
              type="submit"
              className="btn primary"
              disabled={submitting || !title.trim()}
            >
              {submitting ? '提交中...' : '提交 Issue 到 GitHub'}
            </button>
          </div>
        </form>
      </section>
    </div>
  )
}

export function GitHubIssueDetailModal({
  issue,
  onClose,
}: {
  issue: GitHubIssue
  onClose: () => void
}) {
  return (
    <div className="task-modal-backdrop" onClick={onClose}>
      <section
        className="task-modal"
        style={{ maxWidth: 720 }}
        role="dialog"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="task-board-heading">
          <div>
            <span className="mono bold" style={{ color: '#58a6ff' }}>
              Issue #{issue.number}
            </span>
            <h2 style={{ marginTop: 4 }}>{issue.title}</h2>
          </div>
          <button className="btn small" onClick={onClose}>
            ✕
          </button>
        </div>

        <div style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
          <span className={`tag ${issue.state === 'OPEN' ? 'ok' : 'unknown'}`}>
            {issue.state}
          </span>
          {issue.labels.map((l, i) => (
            <span key={i} className="tag">
              {l.name}
            </span>
          ))}
          <a
            href={issue.url}
            target="_blank"
            rel="noreferrer"
            className="btn small"
            style={{ marginLeft: 'auto' }}
          >
            在 GitHub 打开 ↗
          </a>
        </div>

        {issue.linked_prs && issue.linked_prs.length > 0 && (
          <div
            style={{
              background: 'rgba(56, 189, 248, 0.08)',
              border: '1px solid rgba(56, 189, 248, 0.2)',
              borderRadius: 8,
              padding: 10,
              marginBottom: 14,
            }}
          >
            <strong>🔗 关联 Pull Request:</strong>
            {issue.linked_prs.map((p) => (
              <div key={p.number} style={{ marginTop: 4, display: 'flex', alignItems: 'center', gap: 8 }}>
                <span className="mono bold">PR #{p.number}</span>
                <span>{p.title}</span>
                <span className="mono small muted">({p.headRefName})</span>
              </div>
            ))}
          </div>
        )}

        <div style={{ background: 'var(--bg, #0e1522)', padding: 14, borderRadius: 8, border: '1px solid var(--border)' }}>
          <pre style={{ whiteSpace: 'pre-wrap', margin: 0, font: 'inherit', fontSize: 13, lineHeight: 1.6 }}>
            {issue.body || '无详细描述'}
          </pre>
        </div>
      </section>
    </div>
  )
}

export function GitHubPrDetailModal({
  pr,
  onClose,
}: {
  pr: GitHubPullRequest
  onClose: () => void
}) {
  return (
    <div className="task-modal-backdrop" onClick={onClose}>
      <section
        className="task-modal"
        style={{ maxWidth: 720 }}
        role="dialog"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="task-board-heading">
          <div>
            <span className="mono bold" style={{ color: '#a371f7' }}>
              PR #{pr.number}
            </span>
            <h2 style={{ marginTop: 4 }}>{pr.title}</h2>
          </div>
          <button className="btn small" onClick={onClose}>
            ✕
          </button>
        </div>

        <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 12 }}>
          <span className={`tag ${pr.state === 'OPEN' ? 'ok' : 'unknown'}`}>
            {pr.state}
          </span>
          <span className="mono small">
            {pr.headRefName} → {pr.baseRefName}
          </span>
          <a
            href={pr.url}
            target="_blank"
            rel="noreferrer"
            className="btn small primary"
            style={{ marginLeft: 'auto' }}
          >
            在 GitHub 审查 / 合并 ↗
          </a>
        </div>

        {pr.latest_action && (
          <div
            style={{
              background: 'rgba(255, 255, 255, 0.04)',
              border: '1px solid var(--border)',
              borderRadius: 8,
              padding: 10,
              marginBottom: 14,
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
            }}
          >
            <div>
              <strong>⚡ CI Action:</strong>{' '}
              <span className="mono">{pr.latest_action.name}</span> (
              {pr.latest_action.conclusion || pr.latest_action.status})
            </div>
            <a
              href={pr.latest_action.url}
              target="_blank"
              rel="noreferrer"
              className="small"
              style={{ color: '#58a6ff' }}
            >
              查看 Action 日志 ↗
            </a>
          </div>
        )}

        <div style={{ background: 'var(--bg, #0e1522)', padding: 14, borderRadius: 8, border: '1px solid var(--border)' }}>
          <pre style={{ whiteSpace: 'pre-wrap', margin: 0, font: 'inherit', fontSize: 13, lineHeight: 1.6 }}>
            {pr.body || '无详细描述'}
          </pre>
        </div>
      </section>
    </div>
  )
}
