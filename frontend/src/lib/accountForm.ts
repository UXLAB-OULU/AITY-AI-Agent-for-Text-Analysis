// Log in / Create account form rules: field checks before sending, and which field an API
// error belongs to (ADR-005 §3.3; the invite code is checked by the server first).

export type AccountMode = 'login' | 'register'
export type AccountField = 'username' | 'password' | 'inviteCode' | 'form'

export const USERNAME_PATTERN = /^[A-Za-z0-9]+$/
export const PASSWORD_MIN = 8
export const PASSWORD_MAX = 100
export const INVITE_CODE_MAX = 256

export interface AccountInput {
  username: string
  password: string
  inviteCode: string
}

export type AccountErrors = Partial<Record<'username' | 'password', string>>

/** Register checks the rules before sending; login only needs both fields filled in.
 * The invite code is not checked here: the server decides (an open server takes none). */
export function validateAccount(mode: AccountMode, input: AccountInput): AccountErrors {
  const errors: AccountErrors = {}
  if (!input.username) errors.username = 'Enter a username.'
  else if (mode === 'register' && !USERNAME_PATTERN.test(input.username))
    errors.username = 'Letters and digits only.'
  if (!input.password) errors.password = 'Enter a password.'
  else if (
    mode === 'register' &&
    (input.password.length < PASSWORD_MIN || input.password.length > PASSWORD_MAX)
  )
    errors.password = `Use ${PASSWORD_MIN}–${PASSWORD_MAX} characters.`
  return errors
}

/** The field an API error code belongs to and the text to show there; null = generic message. */
export function accountErrorTarget(
  code: string,
  message: string,
): { field: AccountField; text: string } | null {
  switch (code) {
    case 'invalid_credentials':
      return { field: 'form', text: 'Wrong username or password.' }
    case 'invalid_invite_code':
      return { field: 'inviteCode', text: 'The invite code is missing or wrong.' }
    case 'username_taken':
      return { field: 'username', text: 'That username is taken. Try another.' }
    case 'invalid_username':
      return { field: 'username', text: message }
    case 'invalid_password':
      return { field: 'password', text: message }
    default:
      return null
  }
}
