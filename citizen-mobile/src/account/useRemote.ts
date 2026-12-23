import { useCallback, useEffect, useState } from "react";

/** Load something once (and again on `reload`). `data` is undefined until it arrives; `failed` if it never does. */
export function useRemote<T>(load: () => Promise<T>) {
  const [state, setState] = useState<{ data?: T; failed: boolean; round: number }>({ failed: false, round: 0 });
  const [round, setRound] = useState(0);
  useEffect(() => {
    let live = true;
    load().then(
      (data) => live && setState({ data, failed: false, round }),
      () => live && setState({ failed: true, round }),
    );
    return () => {
      live = false;
    };
    // `load` is a module function; only a reload should run it again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [round]);
  const reload = useCallback(() => setRound((n) => n + 1), []);
  const loading = state.round !== round;
  return { data: loading ? undefined : state.data, failed: !loading && state.failed, reload, set: (data: T) => setState({ data, failed: false, round }) };
}
