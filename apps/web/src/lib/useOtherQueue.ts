import { useEffect, useState } from "react";
import { useApi } from "../ApiContext";
import type { CheckQuery } from "../api/client";

/** How many pictures wait in the other queue, read once, so the page can offer a switch only when it has work. */
export function useOtherQueue(query: CheckQuery): number {
  const api = useApi();
  const [total, setTotal] = useState(0);
  useEffect(() => {
    let live = true;
    api.check({ ...query, limit: 1 }).then(
      (page) => live && setTotal(page.total),
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api, query]);
  return total;
}
