import { describe, expect, it } from 'vitest'

import { latencyHint, MAX_UPLOAD_MB, uploadProblem } from './constants'

describe('frontend copies of server settings', () => {
  it('has a latency hint per catalogue model and none for unknown models (decision 19)', () => {
    expect(latencyHint('gemini', 'gemini-3.5-flash-lite')).toBe('A few seconds')
    expect(latencyHint('ollama', 'qwen3.5:4b')).toMatch(/^About 3 minutes/)
    expect(latencyHint('openai', 'gpt-9')).toBeNull()
  })

  it('checks type and size before uploading', () => {
    expect(uploadProblem({ name: 'Paper.PDF', size: 10 })).toBeNull()
    expect(uploadProblem({ name: 'notes.md', size: 10 })).toMatch(/PDF, DOCX or TXT/)
    expect(uploadProblem({ name: 'big.pdf', size: MAX_UPLOAD_MB * 1024 * 1024 + 1 })).toMatch(
      /20 MB/,
    )
    expect(uploadProblem({ name: 'empty.txt', size: 0 })).toMatch(/empty/)
  })
})
