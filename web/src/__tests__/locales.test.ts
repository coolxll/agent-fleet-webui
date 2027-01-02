import { describe, expect, it } from 'vitest'
import { translations } from '../i18n/locales'

describe('i18n locales', () => {
  const enKeys = Object.keys(translations.en).sort()
  const zhKeys = Object.keys(translations.zh).sort()

  it('has non-empty translation tables for both en and zh', () => {
    expect(enKeys.length).toBeGreaterThan(0)
    expect(zhKeys.length).toBeGreaterThan(0)
  })

  it('has matching keys between en and zh', () => {
    const missingInZh = enKeys.filter((k) => !(k in translations.zh))
    const missingInEn = zhKeys.filter((k) => !(k in translations.en))

    expect(missingInZh).toEqual([])
    expect(missingInEn).toEqual([])
    expect(zhKeys).toEqual(enKeys)
  })

  it('has non-empty string values for every key in en and zh', () => {
    const emptyEn = enKeys.filter((k) => {
      const v = translations.en[k as keyof typeof translations.en]
      return typeof v !== 'string' || v.trim().length === 0
    })
    const emptyZh = zhKeys.filter((k) => {
      const v = translations.zh[k as keyof typeof translations.zh]
      return typeof v !== 'string' || v.trim().length === 0
    })

    expect(emptyEn).toEqual([])
    expect(emptyZh).toEqual([])
  })
})
