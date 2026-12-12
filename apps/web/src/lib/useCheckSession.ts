import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../api/client";
import type { CheckItem, ImageView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { type Distance, DISTANCE_TEXT, distanceBody, nearOf } from "./checkAnswer";
import { loadBatch, type RunQueue } from "./checkLoader";
import { admit, answered, dropped, EMPTY_QUEUE, needsMore, restored, seen, skipped, type Queue } from "./checkQueue";
import { retryOnce429 } from "./retry";

export type PictureState = { kind: "loading" } | { kind: "ready"; image: ImageView } | { kind: "failed"; message: string };
export interface Notice {
  tone: "saved" | "info" | "error";
  text: string;
}

const messageOf = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback);

/**
 * One run through a queue: the picture to answer now, saving, taking an answer back, skipping, and
 * reading the next pictures ahead of time. The page only draws what this returns.
 */
export function useCheckSession(run: RunQueue) {
  const api = useApi();
  const [queue, setQueue] = useState<Queue>(EMPTY_QUEUE);
  const [reading, setReading] = useState(true);
  const [readError, setReadError] = useState<string | null>(null);
  const [picture, setPicture] = useState<PictureState>({ kind: "loading" });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [last, setLast] = useState<{ item: CheckItem; saved: ImageView } | null>(null);
  const [retry, setRetry] = useState(0);

  const queueRef = useRef(queue);
  const update = (change: (now: Queue) => Queue) => {
    queueRef.current = change(queueRef.current);
    setQueue(queueRef.current);
  };
  const ended = useRef(false);
  const inFlight = useRef(false);
  const images = useRef(new Map<string, Promise<ImageView>>());

  const imageOf = useCallback(
    (item: CheckItem): Promise<ImageView> => {
      const id = item.image_id;
      if (id === null) return Promise.reject(new Error("this capture has no saved picture"));
      const known = images.current.get(id);
      if (known) return known;
      const loading = retryOnce429(() => api.image(id));
      images.current.set(id, loading);
      loading.then(
        (image) => void (new Image().src = image.url),
        () => images.current.delete(id),
      );
      return loading;
    },
    [api],
  );

  const readMore = useCallback(async () => {
    if (inFlight.current || ended.current) return;
    inFlight.current = true;
    setReading(true);
    try {
      const before = queueRef.current;
      const batch = await retryOnce429(() => loadBatch(api, run, seen(before)));
      update((now) => admit(now, batch.items, batch.total));
      setReadError(null);
      const now = queueRef.current;
      if (now.waiting.length + (now.current ? 1 : 0) <= before.waiting.length + (before.current ? 1 : 0)) ended.current = true;
    } catch (e) {
      ended.current = true;
      setReadError(messageOf(e, "could not read the list"));
    } finally {
      inFlight.current = false;
      setReading(false);
    }
  }, [api, run]);

  useEffect(() => {
    if (needsMore(queue)) void readMore();
  }, [queue, readMore]);

  const current = queue.current;
  const nextIds = queue.waiting.slice(0, 2).map((item) => item.id).join(",");
  useEffect(() => {
    if (!current) return;
    let live = true;
    setPicture({ kind: "loading" });
    imageOf(current).then(
      (image) => live && setPicture({ kind: "ready", image }),
      (e: unknown) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 404) {
          update(dropped);
          setNotice({ tone: "info", text: "That picture is not here any more. Moved on." });
        } else setPicture({ kind: "failed", message: messageOf(e, "could not load the picture") });
      },
    );
    return () => {
      live = false;
    };
    // the picture is read again when the same one is asked for again (retry), not when the queue changes around it
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current?.id, retry]);
  useEffect(() => {
    for (const item of queueRef.current.waiting.slice(0, 2)) void imageOf(item).catch(() => undefined);
  }, [nextIds, imageOf]);

  const answer = async (distance: Distance) => {
    if (busy || !current || picture.kind !== "ready") return;
    setBusy(true);
    setNotice(null);
    try {
      const saved = await api.review(picture.image.id, distanceBody(picture.image, nearOf(distance)));
      setLast({ item: current, saved });
      update(answered);
      setNotice({ tone: "saved", text: `Saved: ${DISTANCE_TEXT[distance]}.` });
    } catch (e) {
      if (e instanceof ApiError && (e.status === 409 || e.status === 422)) {
        update(dropped);
        setNotice({ tone: "info", text: `Skipped, it cannot be answered here: ${e.message}` });
      } else setNotice({ tone: "error", text: `Not saved: ${messageOf(e, "no answer from the hub")}. Tap the answer to try again.` });
    } finally {
      setBusy(false);
    }
  };

  const skip = () => {
    if (busy || !current) return;
    setNotice(null);
    update(skipped);
  };

  const undo = async () => {
    if (busy || !last) return;
    setBusy(true);
    try {
      await api.review(last.saved.id, distanceBody(last.saved, null));
      if (last.item.image_id) images.current.delete(last.item.image_id);
      update((now) => restored(now, last.item));
      setLast(null);
      setNotice({ tone: "info", text: "Answer taken back." });
    } catch (e) {
      setNotice({ tone: "error", text: `Could not take it back: ${messageOf(e, "no answer from the hub")}.` });
    } finally {
      setBusy(false);
    }
  };

  const reload = () => {
    if (readError !== null) {
      ended.current = false;
      setReadError(null);
      void readMore();
    } else if (picture.kind === "failed") setRetry((n) => n + 1);
  };

  return { queue, reading, readError, picture, busy, notice, canUndo: last !== null && !busy, answer, skip, undo, reload };
}
