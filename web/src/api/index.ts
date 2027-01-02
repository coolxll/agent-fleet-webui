export type * from './types'
export * from './client'
export * from './fleet'
export * from './machines'
export * from './sessions'
export * from './quotas'
export * from './usage'
export * from './settings'

import { fleetApi } from './fleet'
import { machinesApi } from './machines'
import { quotasApi } from './quotas'
import { sessionsApi } from './sessions'
import { settingsApi } from './settings'
import { usageApi } from './usage'

export const api = {
  ...fleetApi,
  ...machinesApi,
  ...sessionsApi,
  ...quotasApi,
  ...usageApi,
  ...settingsApi,
}
