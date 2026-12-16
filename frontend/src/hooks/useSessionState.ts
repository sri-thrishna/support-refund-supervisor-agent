import { useCallback, useState } from 'react'

/** String state mirrored to sessionStorage (cleared when the tab closes; used for the manager token). */
export function useSessionState(key: string): [string, (v: string) => void] {
  const [value, setValue] = useState(() => sessionStorage.getItem(key) ?? '')
  const set = useCallback(
    (v: string) => {
      setValue(v)
      if (v) sessionStorage.setItem(key, v)
      else sessionStorage.removeItem(key)
    },
    [key],
  )
  return [value, set]
}
