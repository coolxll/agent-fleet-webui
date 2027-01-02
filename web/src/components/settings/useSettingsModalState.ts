import { useCallback, useEffect, useState } from 'react'
import {
  api,
  AUTH_REQUIRED_EVENT,
  clearApiToken,
  getApiToken,
  getErrorMessage,
  setApiToken,
  verifyApiToken,
  type Overview,
  type Runtime,
  type ScheduleConfig,
  type SchedulePatch,
  type SystemVersion,
} from '../../api'
import type { TranslationFn } from '../../i18n'
import {
  buildFleetExportFilename,
  buildWebhookTestPayload,
  buildWebhookUpdatePayload,
  DEFAULT_WEBHOOK_BASE_URL,
  isUnauthorizedError,
  MASKED_SECRET_SENTINEL,
  type SettingsTabKey,
  type StatusBanner,
} from './helpers'

export function useSettingsModalState({
  isOpen,
  onDataChanged,
  t,
}: {
  isOpen: boolean
  onDataChanged?: () => void
  t: TranslationFn
}) {
  const [activeTab, setActiveTab] = useState<SettingsTabKey>('inventory')
  const [runtimes, setRuntimes] = useState<Runtime[]>([])
  const [overview, setOverview] = useState<Overview | null>(null)
  const [schedule, setSchedule] = useState<ScheduleConfig | null>(null)
  const [exporting, setExporting] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [authRequired, setAuthRequired] = useState(false)

  // API Token credentials state
  const [tokenInput, setTokenInput] = useState(() => getApiToken())
  const [showToken, setShowToken] = useState(false)
  const [tokenTesting, setTokenTesting] = useState(false)
  const [tokenStatusMsg, setTokenStatusMsg] = useState<StatusBanner | null>(null)

  // Version info state
  const [sysVersion, setSysVersion] = useState<SystemVersion | null>(null)
  const [copiedCommit, setCopiedCommit] = useState(false)

  // Webhook notification state
  const [webhookEnabled, setWebhookEnabled] = useState(false)
  const [webhookUrl, setWebhookUrl] = useState('')
  const [webhookSecret, setWebhookSecret] = useState('')
  const [webhookBaseUrl, setWebhookBaseUrl] = useState(DEFAULT_WEBHOOK_BASE_URL)
  const [hasWebhookSecret, setHasWebhookSecret] = useState(false)
  const [showWebhookSecret, setShowWebhookSecret] = useState(false)
  const [webhookTesting, setWebhookTesting] = useState(false)
  const [webhookSaving, setWebhookSaving] = useState(false)
  const [webhookStatusMsg, setWebhookStatusMsg] = useState<StatusBanner | null>(null)

  useEffect(() => {
    const handleAuthReq = () => setAuthRequired(true)
    window.addEventListener(AUTH_REQUIRED_EVENT, handleAuthReq)
    return () => window.removeEventListener(AUTH_REQUIRED_EVENT, handleAuthReq)
  }, [])

  const loadData = useCallback(async () => {
    try {
      const [rRes, ovRes, schRes, verRes, notifRes] = await Promise.all([
        api.runtimes(false, true).catch((e: unknown) => {
          if (isUnauthorizedError(getErrorMessage(e))) setAuthRequired(true)
          throw e
        }),
        api.overview().catch(() => null),
        api.getSchedule().catch(() => null),
        api.getVersion().catch(() => null),
        api.getNotificationConfig().catch(() => null),
      ])
      setRuntimes(rRes.runtimes)
      if (ovRes) setOverview(ovRes)
      if (schRes) setSchedule(schRes)
      if (verRes) setSysVersion(verRes)
      if (notifRes) {
        setWebhookEnabled(notifRes.webhook_enabled)
        setWebhookUrl(notifRes.webhook_url || '')
        setWebhookSecret(notifRes.has_secret ? MASKED_SECRET_SENTINEL : '')
        setHasWebhookSecret(notifRes.has_secret)
        setWebhookBaseUrl(notifRes.base_url || DEFAULT_WEBHOOK_BASE_URL)
      }
      setAuthRequired(false)
      setError(null)
    } catch (e: unknown) {
      const errMsg = getErrorMessage(e)
      if (isUnauthorizedError(errMsg)) setAuthRequired(true)
      setError(errMsg)
    }
  }, [])

  useEffect(() => {
    if (isOpen) {
      setTokenInput(getApiToken())
      setTokenStatusMsg(null)
      loadData()
      setMsg(null)
      setError(null)
    }
  }, [isOpen, loadData])

  const handleToggleRuntime = async (rt: Runtime) => {
    try {
      await api.setRuntimeEnabled(rt.id, !rt.enabled)
      setRuntimes((prev) =>
        prev.map((r) => (r.id === rt.id ? { ...r, enabled: !rt.enabled } : r))
      )
      onDataChanged?.()
    } catch (e: unknown) {
      setError(getErrorMessage(e))
    }
  }

  const handleDeleteRuntime = async (rt: Runtime) => {
    if (!window.confirm(t('overview.confirmRemove', { host: rt.host }))) return
    try {
      await api.deleteRuntime(rt.id)
      setRuntimes((prev) => prev.filter((r) => r.id !== rt.id))
      onDataChanged?.()
    } catch (e: unknown) {
      setError(getErrorMessage(e))
    }
  }

  const handleSaveSchedule = async (patch: SchedulePatch) => {
    try {
      const data = await api.updateSchedule(patch)
      setSchedule(data)
      setMsg(t('schedule.title') + ': ' + t('common.completed'))
    } catch (e: unknown) {
      setError(getErrorMessage(e))
    }
  }

  const handleExportJson = async () => {
    setExporting(true)
    try {
      const data = await api.exportData()
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = buildFleetExportFilename()
      a.click()
      URL.revokeObjectURL(url)
      setMsg(
        t('toast.exported', {
          hosts: data.counts?.hosts ?? data.counts?.runtimes ?? 0,
          installations: data.counts?.installations ?? 0,
        })
      )
    } catch (e: unknown) {
      setError(getErrorMessage(e))
    } finally {
      setExporting(false)
    }
  }

  const handleSaveToken = async () => {
    const trimmed = tokenInput.trim()
    setApiToken(trimmed)
    setTokenInput(trimmed)
    setTokenStatusMsg(null)
    setMsg(t('auth.saved'))
    try {
      const res = await verifyApiToken(trimmed)
      if (res.valid) {
        setTokenStatusMsg({
          type: 'ok',
          text: res.authRequired ? t('auth.valid') : t('auth.notRequired'),
        })
        setAuthRequired(false)
        setError(null)
        await loadData()
        onDataChanged?.()
      } else {
        setTokenStatusMsg({
          type: 'err',
          text: t('auth.invalid') + (res.message ? ` (${res.message})` : ''),
        })
      }
    } catch (err: unknown) {
      setTokenStatusMsg({ type: 'err', text: getErrorMessage(err) })
    }
  }

  const handleTestToken = async () => {
    setTokenTesting(true)
    setTokenStatusMsg(null)
    try {
      const res = await verifyApiToken(tokenInput.trim())
      if (res.valid) {
        setTokenStatusMsg({
          type: 'ok',
          text: res.authRequired ? t('auth.valid') : t('auth.notRequired'),
        })
        if (getApiToken() === tokenInput.trim()) {
          setAuthRequired(false)
          setError(null)
          await loadData()
          onDataChanged?.()
        }
      } else {
        setTokenStatusMsg({
          type: 'err',
          text: t('auth.invalid') + (res.message ? ` (${res.message})` : ''),
        })
      }
    } catch (err: unknown) {
      setTokenStatusMsg({ type: 'err', text: getErrorMessage(err) })
    } finally {
      setTokenTesting(false)
    }
  }

  const handleClearToken = async () => {
    clearApiToken()
    setTokenInput('')
    setTokenStatusMsg({ type: 'ok', text: t('auth.cleared') })
    setMsg(t('auth.cleared'))
    try {
      await loadData()
      onDataChanged?.()
    } catch {
      // If auth is required, loadData will fail and set authRequired flag
    }
  }

  const handleCopyCommit = async (sha: string) => {
    try {
      await navigator.clipboard.writeText(sha)
      setCopiedCommit(true)
      setTimeout(() => setCopiedCommit(false), 2000)
    } catch {
      // ignore clipboard error
    }
  }

  const handleSaveWebhookConfig = async () => {
    setWebhookSaving(true)
    setWebhookStatusMsg(null)
    try {
      const res = await api.updateNotificationConfig(
        buildWebhookUpdatePayload({ webhookEnabled, webhookUrl, webhookSecret, webhookBaseUrl })
      )
      setWebhookEnabled(res.webhook_enabled)
      setWebhookUrl(res.webhook_url || '')
      setHasWebhookSecret(res.has_secret)
      setWebhookSecret(res.has_secret ? MASKED_SECRET_SENTINEL : '')
      setWebhookBaseUrl(res.base_url || DEFAULT_WEBHOOK_BASE_URL)
      setWebhookStatusMsg({ type: 'ok', text: t('notifications.saved') })
    } catch (err: unknown) {
      setWebhookStatusMsg({ type: 'err', text: getErrorMessage(err) })
    } finally {
      setWebhookSaving(false)
    }
  }

  const handleTestWebhook = async () => {
    setWebhookTesting(true)
    setWebhookStatusMsg(null)
    try {
      const res = await api.sendTestWebhook(
        buildWebhookTestPayload({ webhookUrl, webhookSecret, webhookBaseUrl })
      )
      setWebhookStatusMsg({ type: 'ok', text: res.message || t('notifications.testSuccess') })
    } catch (err: unknown) {
      setWebhookStatusMsg({ type: 'err', text: getErrorMessage(err) })
    } finally {
      setWebhookTesting(false)
    }
  }

  return {
    activeTab,
    setActiveTab,
    runtimes,
    overview,
    schedule,
    exporting,
    msg,
    error,
    authRequired,
    tokenInput,
    setTokenInput,
    showToken,
    setShowToken,
    tokenTesting,
    tokenStatusMsg,
    sysVersion,
    copiedCommit,
    webhookEnabled,
    setWebhookEnabled,
    webhookUrl,
    setWebhookUrl,
    webhookSecret,
    setWebhookSecret,
    webhookBaseUrl,
    setWebhookBaseUrl,
    hasWebhookSecret,
    showWebhookSecret,
    setShowWebhookSecret,
    webhookTesting,
    webhookSaving,
    webhookStatusMsg,
    handleToggleRuntime,
    handleDeleteRuntime,
    handleSaveSchedule,
    handleExportJson,
    handleSaveToken,
    handleTestToken,
    handleClearToken,
    handleCopyCommit,
    handleSaveWebhookConfig,
    handleTestWebhook,
  }
}
