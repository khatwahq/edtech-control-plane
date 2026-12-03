import { useLocation, useSearchParams, type Location } from "react-router";

// React Router evaluates each functional updater against its own render snapshot.
// Collect writes on this location until the event finishes, then navigate once.
const pending = new WeakMap<Location, Map<string, string | null>>();

export function useUrlFilter(name: string, defaultValue: string): [string, (value: string) => void] {
  const location = useLocation();
  const [params, setParams] = useSearchParams();

  function setValue(value: string) {
    let changes = pending.get(location);
    if (!changes) {
      changes = new Map();
      pending.set(location, changes);
      const batch = changes;
      queueMicrotask(() => {
        pending.delete(location);
        setParams((current) => {
          for (const [key, next] of batch) {
            if (next === null) current.delete(key);
            else current.set(key, next);
          }
          return current;
        }, { replace: true });
      });
    }
    changes.set(name, value === defaultValue ? null : value);
  }

  return [params.get(name) ?? defaultValue, setValue];
}
