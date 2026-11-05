// True during the one render in which a dialog's `open` turns from false to true, so the dialog can
// reset its form right there (React's "adjust state when a prop changes") instead of in an effect,
// which would render the stale form first and then again.
import { useState } from 'react'

export function useOpened(open: boolean): boolean {
  const [wasOpen, setWasOpen] = useState(open)
  if (open === wasOpen) return false
  setWasOpen(open)
  return open
}
