import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../api/client";
import type { CheckItem } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { loadBatch } from "./checkLoader";
import { PictureGone, type Flow } from "./checkFlows";
import { admit, answered, dropped, EMPTY_QUEUE, needsMore, restored, seen, skipped, type Queue } from "./checkQueue";
import { retryOnce429 } from "./retry";

export type PictureState<P> = { kind: "loading" } | { kind: "ready"; picture: P } | { kind: "failed"; message: string };
export interface Notice {
  tone: "saved" | "info" | "error";
  text: string;
}

const messageOf = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback);

/**
 * One run through a queue: the picture to answer now, saving, taking an answer back, skipping, and
 * reading the next pictures ahead of time. The page only draws what this returns.
 */
export function useCheckSession<P, A, S>(flow: Flow<P, A, S>) {
  const api = useApi();
  const [queue, setQueue] = useState<Queue>(EMPTY_QUEUE);
  const [reading, setReading] = useState(true);
  const [readError, setReadError] = useState<string | null>(null);
  const [picture, setPicture] = useState<PictureState<P>>({ kind: "loading" });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [last, setLast] = useState<{ item: CheckItem; saved: S } | null>(null);
  const [retry, setRetry] = useState(0);

  const queueRef = useRef(queue);
  const update = (change: (now: Queue) => Queue) => {
    queueRef.current = change(queueRef.current);
    setQueue(queueRef.current);
  };
  const ended = useRef(false);
  const inFlight = useRef(false);
  const pictures = useRef(new Map<string, Promise<P>>());

  const pictureOf = useCallback(
    (item: CheckItem): Promise<P> => {
      const known = pictures.current.get(item.id);
      if (known) return known;
      const loading = flow.load(api, item);
      pictures.current.set(item.id, loading);
      loading.then(
        (loaded) => void (new Image().src = flow.url(loaded)),
        () => pictures.current.delete(item.id),
      );
      return loading;
    },
    [api, flow],
  );

  const readMore = useCallback(async () => {
    if (inFlight.current || ended.current) return;
    inFlight.current = true;
    setReading(true);
    try {
      const before = queueRef.current;
      const batch = await retryOnce429(() => loadBatch(api, flow.query, seen(before), flow.usable));
      update((now) => admit(now, batch.items, batch.total, flow.usable));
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
  }, [api, flow]);

  useEffect(() => {
    if (needsMore(queue)) void readMore();
  }, [queue, readMore]);

  const current = queue.current;
  const nextIds = queue.waiting.slice(0, 2).map((item) => item.id).join(",");
  useEffect(() => {
    if (!current) return;
    let live = true;
    setPicture({ kind: "loading" });
    pictureOf(current).then(
      (loaded) => live && setPicture({ kind: "ready", picture: loaded }),
      (e: unknown) => {
        if (!live) return;
        if (e instanceof PictureGone) {
          update(dropped);
          setNotice({ tone: "info", text: e.message });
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
    for (const item of queueRef.current.waiting.slice(0, 2)) void pictureOf(item).catch(() => undefined);
  }, [nextIds, pictureOf]);

  const answer = async (said: A) => {
    if (busy || !current || picture.kind !== "ready") return;
    setBusy(true);
    setNotice(null);
    try {
      const saved = await flow.save(api, current, picture.picture, said);
      setLast({ item: current, saved });
      update(answered);
      setNotice({ tone: "saved", text: `Saved: ${flow.said(said)}.` });
    } catch (e) {
      if (e instanceof ApiError && flow.skipOn.includes(e.status)) {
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
      await flow.undo(api, last.item, last.saved);
      pictures.current.delete(last.item.id);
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
