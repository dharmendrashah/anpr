import { vi } from "vitest";
import { ApiError, type Api } from "./api/client";
import type { ImageView, QueueCounts } from "./api/types.gen";

export const reviewImage = (id: string, over: Partial<ImageView> = {}): ImageView => ({
  id,
  uri: `gs://b/${id}.jpg`,
  background: false,
  backend_digits: null,
  event_id: null,
  captured_at: null,
  near_enough: null,
  not_front_kind: null,
  front_area: null,
  settings_version: null,
  exam: false,
  backend_plate: null,
  backend_front: null,
  plate_box_loose: false,
  url: `https://x/${id}.jpg`,
  width: 100,
  height: 50,
  device: "wb1",
  group: id,
  status: "proposed",
  proposals: [
    { class_id: 1, box: { cx: 0.5, cy: 0.4, w: 0.6, h: 0.7 }, confidence: 0.9, origin: "ai" },
    { class_id: 0, box: { cx: 0.5, cy: 0.5, w: 0.2, h: 0.1 }, confidence: 0.6, origin: "ai" },
  ],
  annotations: [],
  audit_pending: false,
  golden: false,
  reviewed_at: null,
  plate_text: "1871",
  plate_unreadable: false,
  suggested_plate: null,
  ...over,
});

export const ids = (count: number, from = 1): string[] => Array.from({ length: count }, (_, i) => `i${from + i}`);

/** A hub with `items` in its list. Every route the review page uses answers; override any of them. */
export function reviewApi(items: ImageView[], over: Partial<Api> = {}, total = items.length): Api {
  const counts: QueueCounts = { queues: { proposed: total, reviewed: 3, audit: 1 }, devices: ["wb1", "wb2"] };
  return {
    images: vi.fn(async () => ({ total, items })),
    imageCounts: vi.fn(async () => counts),
    edgeEvents: vi.fn(async () => ({ items: [], total: 0, counts: { all: 0, needs_look: 0, checked: 0, wrong: 0, audit: 0, audit_checked: 0, audit_wrong: 0 } })),
    trainingTally: vi.fn(async () => ({ added_today: 0, waiting: 0, corrected: 0, checked_read: 0, front_negatives: 0, front_negatives_needed: 75, exam_images: 0 })),
    image: vi.fn(async (id: string) => {
      const found = items.find((item) => item.id === id);
      if (!found) throw new ApiError(404, `unknown image ${id}`);
      return { ...found, previous_id: null, next_id: null, in_list: true };
    }),
    review: vi.fn(async (id: string, body: { annotations: unknown[] }) =>
      reviewImage(id, {
        status: "reviewed",
        reviewed_at: "2026-12-11T10:00:00Z",
        annotations: body.annotations as ImageView["annotations"],
      }),
    ),
    setGolden: vi.fn(async (id: string, golden: boolean) => reviewImage(id, { status: "reviewed", golden })),
    reopen: vi.fn(async (id: string) => reviewImage(id)),
    ...over,
  } as unknown as Api;
}
