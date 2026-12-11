import { describe, expect, it } from 'vitest'

import { accountErrorTarget, PASSWORD_MAX, validateAccount } from './accountForm'

const ok = { username: 'mintu', password: 'correct horse', inviteCode: '' }

describe('validateAccount', () => {
  it('needs both fields in either mode', () => {
    expect(validateAccount('login', { ...ok, username: '', password: '' })).toEqual({
      username: 'Enter a username.',
      password: 'Enter a password.',
    })
  })

  it('checks the account rules only when registering', () => {
    const bad = { ...ok, username: 'has space', password: 'short' }
    expect(validateAccount('login', bad)).toEqual({})
    expect(validateAccount('register', bad)).toEqual({
      username: 'Letters and digits only.',
      password: 'Use 8–100 characters.',
    })
    expect(validateAccount('register', { ...ok, password: 'p'.repeat(PASSWORD_MAX + 1) })).toEqual({
      password: 'Use 8–100 characters.',
    })
  })

  it('leaves the invite code to the server (an open server takes none)', () => {
    expect(validateAccount('register', ok)).toEqual({})
    expect(validateAccount('register', { ...ok, inviteCode: 'abc' })).toEqual({})
  })
})

describe('accountErrorTarget', () => {
  it('puts a wrong or missing invite code under the invite code field', () => {
    expect(accountErrorTarget('invalid_invite_code', 'server text')).toEqual({
      field: 'inviteCode',
      text: 'The invite code is missing or wrong.',
    })
  })

  it('maps the other account errors', () => {
    expect(accountErrorTarget('invalid_credentials', 'x')?.field).toBe('form')
    expect(accountErrorTarget('username_taken', 'x')?.field).toBe('username')
    expect(accountErrorTarget('invalid_username', 'rule text')).toEqual({
      field: 'username',
      text: 'rule text',
    })
    expect(accountErrorTarget('invalid_password', 'rule text')?.field).toBe('password')
  })

  it('returns null for anything else', () => {
    expect(accountErrorTarget('internal_error', 'x')).toBeNull()
  })
})
