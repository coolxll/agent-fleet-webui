import type { GitHubIssue, GitHubPullRequest } from '../../taskApi'
import type { GroupedGitHubBoard } from './helpers'

type GitHubPipelineBoardProps = {
  repo?: string
  grouped: GroupedGitHubBoard
  zh: boolean
  rerunningRunId: number | null
  onSelectIssue: (issue: GitHubIssue) => void
  onSelectPr: (pr: GitHubPullRequest) => void
  onRerunAction: (runId: number) => void
}

export default function GitHubPipelineBoard({
  repo,
  grouped,
  zh,
  rerunningRunId,
  onSelectIssue,
  onSelectPr,
  onRerunAction,
}: GitHubPipelineBoardProps) {
  const { openIssues, inProgressPRs, recentActions, reviewPRs, closedAndMerged } = grouped

  return (
    <div>
      {/* 仓库信息与统计条 */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '8px 14px',
          background: 'var(--panel, #141b29)',
          border: '1px solid var(--border, #2b3546)',
          borderRadius: 8,
          marginBottom: 16,
          fontSize: 12,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span className="small muted">{zh ? '当前目标仓库:' : 'Target Repository:'}</span>
          <span className="bold mono" style={{ color: '#58a6ff' }}>
            {repo || 'coolxll/agent-fleet-webui'}
          </span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <span>
            📋 待办 Issue: <strong>{openIssues.length}</strong>
          </span>
          <span>
            🌿 开发中 PR: <strong>{inProgressPRs.length}</strong>
          </span>
          <span>
            👀 待评审: <strong>{reviewPRs.length}</strong>
          </span>
          <span>
            ⚡ 活跃 Action: <strong>{recentActions.length}</strong>
          </span>
        </div>
      </div>

      {/* 五列流水线看板 */}
      <div className="task-columns" style={{ gridTemplateColumns: 'repeat(5, minmax(230px, 1fr))' }}>
        {/* Column 1: Open Issues */}
        <section className="task-column">
          <h3>
            <span>📋 待办需求 / Issue</span>
            <span>{openIssues.length}</span>
          </h3>
          {openIssues.map((iss) => (
            <div
              key={iss.number}
              className="task-card"
              style={{ cursor: 'pointer' }}
              onClick={() => onSelectIssue(iss)}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                <span className="mono bold" style={{ color: '#58a6ff' }}>
                  #{iss.number}
                </span>
                <span className="small muted" style={{ fontSize: 10 }}>
                  {new Date(iss.createdAt).toLocaleDateString()}
                </span>
              </div>
              <strong>{iss.title}</strong>
              {iss.labels && iss.labels.length > 0 && (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 6 }}>
                  {iss.labels.map((l, i) => (
                    <span
                      key={i}
                      className="tag"
                      style={{
                        fontSize: 10,
                        padding: '1px 5px',
                        background: l.color ? `#${l.color}25` : 'rgba(255,255,255,0.05)',
                        borderColor: l.color ? `#${l.color}80` : 'var(--border)',
                      }}
                    >
                      {l.name}
                    </span>
                  ))}
                </div>
              )}
              <div style={{ marginTop: 8, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <small className="muted">{zh ? '未挂载 PR' : 'No PR yet'}</small>
                <a
                  href={iss.url}
                  target="_blank"
                  rel="noreferrer"
                  className="small"
                  style={{ fontSize: 11, color: '#58a6ff' }}
                  onClick={(e) => e.stopPropagation()}
                >
                  GitHub ↗
                </a>
              </div>
            </div>
          ))}
          {openIssues.length === 0 && <div className="task-empty">{zh ? '暂无待办 Issue' : 'No open issues'}</div>}
        </section>

        {/* Column 2: In Progress / Branches */}
        <section className="task-column">
          <h3>
            <span>🌿 进行中 / 分支研发</span>
            <span>{inProgressPRs.length}</span>
          </h3>
          {inProgressPRs.map((pr) => (
            <div
              key={pr.number}
              className="task-card"
              style={{ cursor: 'pointer' }}
              onClick={() => onSelectPr(pr)}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                <span className="mono bold" style={{ color: '#a371f7' }}>
                  PR #{pr.number}
                </span>
                {pr.isDraft && <span className="tag small" style={{ fontSize: 10 }}>Draft</span>}
              </div>
              <strong>{pr.title}</strong>
              <div className="mono small" style={{ fontSize: 11, color: 'var(--muted)', marginTop: 4 }}>
                {pr.headRefName}
              </div>
              {pr.latest_action && (
                <div style={{ marginTop: 8 }}>
                  <span
                    className={
                      'tag ' +
                      (pr.latest_action.conclusion === 'success'
                        ? 'ok'
                        : pr.latest_action.status === 'in_progress'
                          ? 'unknown'
                          : 'bad')
                    }
                    style={{ fontSize: 10, padding: '1px 6px' }}
                  >
                    {pr.latest_action.status === 'in_progress'
                      ? '⏳ CI 运行中...'
                      : pr.latest_action.conclusion === 'success'
                        ? '✓ CI Passed'
                        : '✕ CI Failed'}
                  </span>
                </div>
              )}
              <div style={{ marginTop: 8, textAlign: 'right' }}>
                <a
                  href={pr.url}
                  target="_blank"
                  rel="noreferrer"
                  className="small"
                  style={{ fontSize: 11, color: '#58a6ff' }}
                  onClick={(e) => e.stopPropagation()}
                >
                  PR 页面 ↗
                </a>
              </div>
            </div>
          ))}
          {inProgressPRs.length === 0 && <div className="task-empty">{zh ? '无进行中 PR' : 'No active PRs'}</div>}
        </section>

        {/* Column 3: CI & Actions */}
        <section className="task-column">
          <h3>
            <span>⚡ CI & Actions 状态</span>
            <span>{recentActions.length}</span>
          </h3>
          {recentActions.map((act) => {
            const isSuccess = act.conclusion === 'success'
            const isRunning = act.status === 'in_progress' || act.status === 'queued'
            const isFail = act.conclusion === 'failure'
            return (
              <div key={act.databaseId} className="task-card" style={{ padding: '10px 12px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span
                    className={'tag ' + (isSuccess ? 'ok' : isRunning ? 'unknown' : 'bad')}
                    style={{ fontSize: 10, padding: '1px 6px' }}
                  >
                    {isRunning ? '⏳ Running' : isSuccess ? '✓ Success' : '✕ Failed'}
                  </span>
                  <small className="muted" style={{ margin: 0 }}>
                    {new Date(act.updatedAt).toLocaleTimeString()}
                  </small>
                </div>
                <strong style={{ fontSize: 12, marginTop: 6, display: 'block' }}>
                  {act.name} ({act.event})
                </strong>
                <div className="mono small" style={{ fontSize: 11, color: 'var(--muted)', marginTop: 2 }}>
                  {act.headBranch}
                </div>
                <div style={{ marginTop: 8, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  {isFail && (
                    <button
                      type="button"
                      className="btn small"
                      style={{ fontSize: 10, padding: '1px 6px' }}
                      onClick={() => onRerunAction(act.databaseId)}
                      disabled={rerunningRunId === act.databaseId}
                    >
                      {rerunningRunId === act.databaseId ? '重跑中...' : '🔄 重跑'}
                    </button>
                  )}
                  <a
                    href={act.url}
                    target="_blank"
                    rel="noreferrer"
                    className="small"
                    style={{ fontSize: 11, color: '#58a6ff', marginLeft: 'auto' }}
                  >
                    Run #{act.databaseId} ↗
                  </a>
                </div>
              </div>
            )
          })}
          {recentActions.length === 0 && <div className="task-empty">{zh ? '无最近 Actions' : 'No actions'}</div>}
        </section>

        {/* Column 4: Review / Ready to Merge */}
        <section className="task-column">
          <h3>
            <span>👀 待评审 / 验收</span>
            <span>{reviewPRs.length}</span>
          </h3>
          {reviewPRs.map((pr) => (
            <div
              key={pr.number}
              className="task-card"
              style={{ borderLeft: '3px solid #3fb950', cursor: 'pointer' }}
              onClick={() => onSelectPr(pr)}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                <span className="mono bold" style={{ color: '#3fb950' }}>
                  PR #{pr.number}
                </span>
                <span className="tag ok" style={{ fontSize: 10, padding: '1px 5px' }}>
                  ✓ CI 绿灯
                </span>
              </div>
              <strong>{pr.title}</strong>
              <div className="mono small" style={{ fontSize: 11, color: 'var(--muted)', marginTop: 4 }}>
                {pr.headRefName} → {pr.baseRefName}
              </div>
              {pr.linked_issue_numbers && pr.linked_issue_numbers.length > 0 && (
                <div style={{ marginTop: 6 }}>
                  {pr.linked_issue_numbers.map((n) => (
                    <span key={n} className="mono small" style={{ fontSize: 10, color: '#58a6ff' }}>
                      Closes #{n}{' '}
                    </span>
                  ))}
                </div>
              )}
              <div style={{ marginTop: 8, textAlign: 'right' }}>
                <a
                  href={pr.url}
                  target="_blank"
                  rel="noreferrer"
                  className="small"
                  style={{ fontSize: 11, color: '#58a6ff' }}
                  onClick={(e) => e.stopPropagation()}
                >
                  前往验收合并 ↗
                </a>
              </div>
            </div>
          ))}
          {reviewPRs.length === 0 && <div className="task-empty">{zh ? '暂无待验收 PR' : 'No PRs awaiting review'}</div>}
        </section>

        {/* Column 5: Merged & Closed */}
        <section className="task-column">
          <h3>
            <span>✅ 已交付 / 闭环</span>
            <span>{closedAndMerged.length}</span>
          </h3>
          {closedAndMerged.map((item) => {
            const isPR = item._type === 'pr'
            return (
              <div
                key={`${item._type}-${item.number}`}
                className="task-card"
                style={{ opacity: 0.75, padding: '10px 12px' }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span
                    className="mono bold"
                    style={{ color: isPR ? '#a371f7' : '#8b949e', fontSize: 12 }}
                  >
                    {isPR ? `PR #${item.number} (Merged)` : `Issue #${item.number} (Closed)`}
                  </span>
                  <small className="muted" style={{ margin: 0 }}>
                    {new Date(item.updatedAt).toLocaleDateString()}
                  </small>
                </div>
                <strong style={{ fontSize: 12, marginTop: 4, display: 'block' }}>
                  {item.title}
                </strong>
                <div style={{ marginTop: 6, textAlign: 'right' }}>
                  <a
                    href={item.url}
                    target="_blank"
                    rel="noreferrer"
                    className="small"
                    style={{ fontSize: 11, color: '#58a6ff' }}
                  >
                    查看 ↗
                  </a>
                </div>
              </div>
            )
          })}
          {closedAndMerged.length === 0 && <div className="task-empty">{zh ? '无交付记录' : 'No merged/closed items'}</div>}
        </section>
      </div>
    </div>
  )
}
