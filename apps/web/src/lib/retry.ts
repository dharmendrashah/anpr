import { ApiError } from "../api/client";

/** The hub sometimes answers 429 under quick paging. Wait a moment and ask once more. */
export async function retryOnce429<T>(call: () => Promise<T>, waitMs = 1000): Promise<T> {
  try {
    return await call();
  } catch (e) {
    if (!(e instanceof ApiError) || e.status !== 429) throw e;
    await new Promise((done) => setTimeout(done, waitMs));
    return call();
  }
}
