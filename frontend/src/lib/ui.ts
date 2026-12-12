/** Shared UI constants/helpers (kept out of component files for fast refresh). */
export const SEVERITY_COLOR = ['#868e96', '#2f9e44', '#f08c00', '#e8590c', '#c92a2a'] as const

/** Plain-language reading of total uncertainty (0 = sure, 1 = unsure). */
export function uncertaintyLevel(total: number): { label: string; advice: string; tone: 'ok' | 'warn' | 'bad' } {
  if (total < 0.25) return { label: 'Confident', advice: 'Evidence agrees.', tone: 'ok' }
  if (total < 0.5) return { label: 'Some uncertainty', advice: 'Check the evidence before acting.', tone: 'warn' }
  return { label: 'Highly uncertain', advice: 'Verify on the ground or wait for more data.', tone: 'bad' }
}
