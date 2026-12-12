import { ApiError, type Api, type CheckQuery } from "../api/client";
import type { CheckItem, EventView, ImageView } from "../api/types.gen";
import { distanceBody, missingSaid, type MissingAnswer, nearOf, type NewAnswer, newBody, notFrontBody, saidAbout } from "./checkAnswer";
import { retryOnce429 } from "./retry";

/** The picture is not there to answer about. The queue moves on, and the message is shown once. */
export class PictureGone extends Error {}

/** What differs between the queues: how to read a picture, save an answer and take it back. */
export interface Flow<P, A, S> {
  run: "missing" | "new";
  /** The hub's question for this queue. */
  query: CheckQuery;
  /** Can this item be answered at all? Ones that cannot are left out quietly. */
  usable: (item: CheckItem) => boolean;
  load: (api: Api, item: CheckItem) => Promise<P>;
  url: (picture: P) => string;
  save: (api: Api, item: CheckItem, picture: P, answer: A) => Promise<S>;
  undo: (api: Api, item: CheckItem, saved: S) => Promise<void>;
  said: (answer: A) => string;
  /** Hub answers that mean this picture cannot be answered here, so the queue moves on instead of asking again. */
  skipOn: readonly number[];
}

/** The picture as it was before the answer, and as the hub has it now: undo needs both. */
export interface Saved {
  before: ImageView;
  after: ImageView;
}

/** Checked fronts nobody said close or far about: set only that, or say it is not a front. */
export const missingFlow: Flow<ImageView, MissingAnswer, Saved> = {
  run: "missing",
  query: { source: "gate", near: "unanswered", hours: 720 },
  usable: (item) => item.image_id !== null,
  load: (api, item) => {
    const id = item.image_id;
    if (id === null) return Promise.reject(new PictureGone("This capture has no saved picture. Moved on."));
    return retryOnce429(() => api.image(id)).catch((e: unknown) => {
      throw e instanceof ApiError && e.status === 404 ? new PictureGone("That picture is not here any more. Moved on.") : e;
    });
  },
  url: (image) => image.url,
  save: async (api, _item, image, answer) => {
    const body = answer.kind === "near" ? distanceBody(image, nearOf(answer.distance)) : notFrontBody(image, answer.why);
    return { before: image, after: await api.review(image.id, body) };
  },
  undo: async (api, _item, saved) => void (await api.review(saved.before.id, { ...distanceBody(saved.before, null), expected_reviewed_at: saved.after.reviewed_at })),
  said: missingSaid,
  skipOn: [409, 422],
};

export interface NewPicture {
  event: EventView;
  url: string;
}

/** Gate captures nobody has checked: front or not, close or far, and the plate. */
export const newFlow: Flow<NewPicture, NewAnswer, EventView> = {
  run: "new",
  query: { source: "gate", view: "needs-look", hours: 168, sort: "newest" },
  usable: (item) => !item.blind && item.event !== null && (item.image_url ?? item.event.image_url) !== null,
  load: (_api, item) => {
    const url = item.image_url ?? item.event?.image_url ?? null;
    if (item.event === null || url === null) return Promise.reject(new PictureGone("The picture has not arrived yet. Moved on."));
    return Promise.resolve({ event: item.event, url });
  },
  url: (picture) => picture.url,
  save: (api, item, _picture, answer) => api.reviewCapture(item.id, newBody(answer)),
  undo: async (api, item) => void (await api.undoCaptureReview(item.id)),
  said: saidAbout,
  skipOn: [],
};
