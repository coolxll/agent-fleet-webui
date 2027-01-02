import type { FleetTask, TaskStatus } from '../../taskApi'
import type { TranslationKey } from '../../i18n'
import { getExecutionLabel, localColumns } from './helpers'

type LocalTaskColumnsProps = {
  tasks: FleetTask[]
  selectedId: string | null
  busy: boolean
  zh: boolean
  t: (key: TranslationKey) => string
  onSelectTask: (task: FleetTask) => void
  onMoveTask: (taskId: string, status: TaskStatus) => void
}

export default function LocalTaskColumns({
  tasks,
  selectedId,
  busy,
  zh,
  t,
  onSelectTask,
  onMoveTask,
}: LocalTaskColumnsProps) {
  return (
    <div className="task-columns">
      {localColumns.map((column) => (
        <section
          className="task-column"
          key={column.id}
          onDragOver={(event) => event.preventDefault()}
          onDrop={(event) => {
            event.preventDefault()
            const id = event.dataTransfer.getData('text/task-id')
            if (id && tasks.some((task) => task.id === id)) {
              onMoveTask(id, column.id)
            }
          }}
        >
          <h3>
            {t(column.labelKey)}
            <span>{tasks.filter((task) => task.status === column.id).length}</span>
          </h3>
          {tasks
            .filter((task) => task.status === column.id)
            .map((task) => {
              const latest = task.stages[task.stages.length - 1]
              return (
                <button
                  className={'task-card' + (selectedId === task.id ? ' selected' : '')}
                  key={task.id}
                  draggable={!busy}
                  onDragStart={(event) => event.dataTransfer.setData('text/task-id', task.id)}
                  onClick={() => onSelectTask(task)}
                >
                  <strong>{task.title}</strong>
                  <p>{task.goal || (zh ? '尚未填写任务目标' : 'No task goal specified')}</p>
                  {task.project_path && <small title={task.project_path}>{task.project_path}</small>}
                  {latest ? (
                    <>
                      <div className="task-agent">
                        {latest.host_name} · {latest.agent_id}
                      </div>
                      <small>
                        {getExecutionLabel(latest.status, t, zh)} ·{' '}
                        {new Date(latest.updated_at).toLocaleString()}
                      </small>
                    </>
                  ) : (
                    <small>{zh ? '尚未关联 Agent 会话' : 'No associated agent session'}</small>
                  )}
                </button>
              )
            })}
          {!tasks.some((task) => task.status === column.id) && (
            <div className="task-empty">{zh ? '拖动卡片到这里' : 'Drag card here'}</div>
          )}
        </section>
      ))}
    </div>
  )
}
