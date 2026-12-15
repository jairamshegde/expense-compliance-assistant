import { expect, it } from 'vitest'
import { initials } from './initials'

it('takes the first letters of the first and last names', () => {
  expect(initials('Priya Sharma')).toBe('PS')
  expect(initials('  Ana Maria  de Souza ')).toBe('AS')
  expect(initials('priya')).toBe('PR')
  expect(initials('')).toBe('')
})
