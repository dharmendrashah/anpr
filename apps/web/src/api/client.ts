import type {
  AgentDetail,
  AnalyticsView,
  BulkReviewBody,
  CameraCopy,
  CameraDetail,
  CameraPage,
  CameraReset,
  CameraSchedule,
  CameraSave,
  BulkReviewResult,
  Command,
  CommandBody,
  CommandPage,
  ShellBody,
  ProposalBatchBody,
  ProposalBatchResult,
  TrainingTally,
  CaptureReviewBody,
  DeviceCreate,
  ControllerSave,
  DeviceUpdate,
  VideoPlan,
  EventDetail,
  EventView,
  DeviceCreated,
  DeviceEnable,
  DevicePage,
  DeviceView,
  EdgeDecision,
  EdgeStats,
  EventPage,
  CheckPage,
  GoldenBody,
  HealthPage,
  GoldenSampleBody,
  GoldenSampleResult,
  ImageDetail,
  ImagePage,
  ImageView,
  JobBody,
  JobCreated,
  JobPage,
  ModelPage,
  PassedSummary,
  ModelTypePage,
  Verdict,
  Promotion,
  QueueCounts,
  ReleaseCreate,
  ReleasePage,
  ReleaseView,
  ReviewBody,
  SoftwareCreate,
  SoftwareView,
  Stats,
  UpdateTargetBody,
} from "./types.gen";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

type FetchFn = (input: string, init?: RequestInit) => Promise<Response>;

/** What goes in the address. The hub parses it into the generated `ImageQuery`, so `rear` is a word here. */
export interface ImageQuery {
  status?: string;
  device?: string;
  rear?: "true";
  q?: string;
  sort?: "newest" | "oldest";
  limit?: number;
  offset?: number;
}

export interface EventQuery {
  device?: string;
  camera?: string;
  decision?: EdgeDecision | "not_read";
  backend?: string;
  view?: string;
  sort?: string;
  seed?: string;
  q?: string;
  hours?: number;
  from?: string;
  to?: string;
  version?: string;
  release?: string;
  reason?: string;
  near?: "unanswered";
  exam?: "1";
  dedupe?: "1";
  /** `"0"`: a light read of one capture, with no neighbours and no list scan. */
  neighbours?: "0";
  limit?: number;
  offset?: number;
}

/** The one list: every capture filter, plus the source and the picture-only ones. */
export interface CheckQuery extends EventQuery {
  source?: "gate" | "pictures";
  queue?: string;
  rear?: "true";
}

/** The filters that choose the captures the "Passed by backend" totals are counted over. */
export interface PassedQuery {
  device?: string;
  q?: string;
  hours?: number;
  from?: string;
  to?: string;
}

/** What the analytics page asks for: a named range or Oman dates, and the filters that narrow it. */
export interface AnalyticsQuery {
  range?: string;
  from?: string;
  to?: string;
  gate?: string;
  camera?: string;
  backend?: string;
  version?: string;
  release?: string;
  twins?: "show";
  split?: string;
}

export interface Api {
  stats(): Promise<Stats>;
  images(query?: ImageQuery): Promise<ImagePage>;
  /** Queue sizes under the filters (the queue itself is ignored) and every gate that has images. */
  imageCounts(query?: ImageQuery): Promise<QueueCounts>;
  /** One image; with filters it also names the images either side of it in that list. */
  image(id: string, query?: ImageQuery): Promise<ImageDetail>;
  review(id: string, body: ReviewBody): Promise<ImageView>;
  setGolden(id: string, golden: boolean): Promise<ImageView>;
  reopen(id: string): Promise<ImageView>;
  createGoldenSet(count: number): Promise<GoldenSampleResult>;
  jobs(): Promise<JobPage>;
  createJob(body: JobBody): Promise<JobCreated>;
  models(task?: string): Promise<ModelPage>;
  promote(modelId: string): Promise<Promotion>;
  putBack(modelId: string): Promise<Promotion>;
  choose(modelId: string): Promise<Promotion>;
  modelTypes(): Promise<ModelTypePage>;
  compareModels(other: string, base?: string): Promise<Verdict>;
  edgeDevices(): Promise<DevicePage>;
  agentHealth(): Promise<HealthPage>;
  agentDevice(id: string): Promise<AgentDetail>;
  createDevice(body: DeviceCreate): Promise<DeviceCreated>;
  setDeviceEnabled(id: string, enabled: boolean): Promise<DeviceView>;
  rotateDeviceToken(id: string): Promise<DeviceCreated>;
  edgeEvents(query?: EventQuery): Promise<EventPage>;
  check(query?: CheckQuery): Promise<CheckPage>;
  edgeEvent(id: string, query?: EventQuery): Promise<EventDetail>;
  updateDevice(id: string, body: DeviceUpdate): Promise<DeviceView>;
  saveController(id: string, body: ControllerSave): Promise<DeviceView>;
  videoPlan(query: VideoQuery): Promise<VideoPlan>;
  reviewCapture(id: string, body: CaptureReviewBody): Promise<EventView>;
  /** Ask the vision model what this capture's plate says; the answer is a suggestion only. */
  proposePlate(id: string): Promise<EventView>;
  proposePlates(body?: ProposalBatchBody): Promise<ProposalBatchResult>;
  undoCaptureReview(id: string): Promise<EventView>;
  bulkReview(body: BulkReviewBody): Promise<BulkReviewResult>;
  trainingTally(): Promise<TrainingTally>;
  edgeStats(hours?: number): Promise<EdgeStats>;
  edgeAnalytics(query?: AnalyticsQuery): Promise<AnalyticsView>;
  /** Counts and step times of what the backend passed, over every capture in the period. */
  edgePassed(query?: PassedQuery): Promise<PassedSummary>;
  cameras(): Promise<CameraPage>;
  camera(device: string, camera: string): Promise<CameraDetail>;
  saveCamera(device: string, camera: string, body: CameraSave): Promise<CameraDetail>;
  resetCamera(device: string, camera: string, body: CameraReset): Promise<CameraDetail>;
  copyToCamera(device: string, camera: string, body: CameraCopy): Promise<CameraDetail>;
  saveSchedule(device: string, camera: string, body: CameraSchedule): Promise<CameraDetail>;
  askForPicture(device: string, camera: string): Promise<CameraDetail>;
  software(): Promise<SoftwareView>;
  publishSoftware(body: SoftwareCreate): Promise<SoftwareView>;
  markSoftwareStable(version: string): Promise<SoftwareView>;
  setUpdateTarget(device: string, body: UpdateTargetBody): Promise<SoftwareView>;
  /** The gate's commands, newest first. Asking also tells the agent someone has the console open. */
  commands(device: string): Promise<CommandPage>;
  command(device: string, id: string): Promise<Command>;
  queueCommand(device: string, body: CommandBody): Promise<Command>;
  cancelCommand(device: string, id: string): Promise<Command>;
  /** Arm the free shell for a gate, or turn it off with 0 minutes. */
  armShell(device: string, body: ShellBody): Promise<{ shell_until: string | null }>;
  releases(): Promise<ReleasePage>;
  createRelease(body: ReleaseCreate): Promise<ReleaseView>;
  publishRelease(version: string): Promise<ReleaseView>;
  withdrawRelease(version: string): Promise<ReleaseView>;
}

export interface VideoQuery {
  device: string;
  camera: string;
  at: string;
  nudge?: string;
}

function errorText(payload: unknown, fallback: string): string {
  if (typeof payload === "object" && payload !== null && "error" in payload) {
    const text = (payload as { error: unknown }).error;
    if (typeof text === "string") return text;
  }
  return fallback;
}

const cameraPath = (device: string, camera: string) =>
  `/api/edge/devices/${encodeURIComponent(device)}/cameras/${encodeURIComponent(camera)}/settings`;

export function createApi(token: () => string, fetchFn: FetchFn = (i, init) => fetch(i, init)): Api {
  async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
    const response = await fetchFn(path, {
      method,
      headers: {
        Authorization: `Bearer ${token()}`,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let payload: unknown = null;
    try {
      payload = await response.json();
    } catch {
      // not JSON: fall through to the generic message
    }
    if (!response.ok) throw new ApiError(response.status, errorText(payload, `HTTP ${response.status}`));
    return payload as T;
  }

  const queryString = (query: ImageQuery | EventQuery | VideoQuery | AnalyticsQuery | PassedQuery): string => {
    const parts = Object.entries(query)
      .filter(([, value]) => value !== undefined)
      .map(([key, value]) => `${key}=${encodeURIComponent(String(value))}`);
    return parts.length ? `?${parts.join("&")}` : "";
  };

  return {
    stats: () => call("GET", "/api/stats"),
    images: (query = {}) => call("GET", `/api/images${queryString(query)}`),
    imageCounts: (query = {}) => call("GET", `/api/image-counts${queryString(query)}`),
    image: (id, query = {}) => call("GET", `/api/images/${encodeURIComponent(id)}${queryString(query)}`),
    review: (id, body) => call("PUT", `/api/images/${encodeURIComponent(id)}/review`, body),
    setGolden: (id, golden) => {
      const body: GoldenBody = { golden };
      return call("PUT", `/api/images/${encodeURIComponent(id)}/golden`, body);
    },
    reopen: (id) => call("PUT", `/api/images/${encodeURIComponent(id)}/reopen`),
    createGoldenSet: (count) => {
      const body: GoldenSampleBody = { count };
      return call("POST", "/api/golden/sample", body);
    },
    jobs: () => call("GET", "/api/jobs"),
    createJob: (body) => call("POST", "/api/jobs", body),
    models: (task) => call("GET", `/api/models${task ? `?task=${encodeURIComponent(task)}` : ""}`),
    promote: (modelId) => call("POST", `/api/models/${encodeURIComponent(modelId)}/promote`),
    putBack: (modelId) => call("POST", `/api/models/${encodeURIComponent(modelId)}/put-back`),
    choose: (modelId) => call("POST", `/api/models/${encodeURIComponent(modelId)}/choose`),
    modelTypes: () => call("GET", "/api/model-types"),
    compareModels: (other, base) =>
      call("GET", `/api/models/compare?a=${encodeURIComponent(other)}${base === undefined ? "" : `&b=${encodeURIComponent(base)}`}`),
    edgeDevices: () => call("GET", "/api/edge/devices"),
    agentHealth: () => call("GET", "/api/agent/health"),
    agentDevice: (id) => call("GET", `/api/agent/devices/${encodeURIComponent(id)}`),
    createDevice: (body) => call("POST", "/api/edge/devices", body),
    setDeviceEnabled: (id, enabled) => {
      const body: DeviceEnable = { enabled };
      return call("PUT", `/api/edge/devices/${encodeURIComponent(id)}/enabled`, body);
    },
    rotateDeviceToken: (id) => call("POST", `/api/edge/devices/${encodeURIComponent(id)}/token`),
    edgeEvent: (id, query = {}) => call("GET", `/api/edge/events/${encodeURIComponent(id)}${queryString(query)}`),
    reviewCapture: (id, body) => call("PUT", `/api/edge/events/${encodeURIComponent(id)}/review`, body),
    bulkReview: (body) => call("POST", "/api/edge/review-bulk", body),
    proposePlate: (id) => call("POST", `/api/edge/events/${encodeURIComponent(id)}/proposal`),
    proposePlates: (body = { limit: 30 }) => call("POST", "/api/edge/proposals", body),
    trainingTally: () => call("GET", "/api/edge/training-tally"),
    undoCaptureReview: (id) => call("DELETE", `/api/edge/events/${encodeURIComponent(id)}/review`),
    videoPlan: (query) => call("GET", `/api/edge/video${queryString(query)}`),
    updateDevice: (id, body) => call("PUT", `/api/edge/devices/${encodeURIComponent(id)}`, body),
    saveController: (id, body) => call("PUT", `/api/edge/devices/${encodeURIComponent(id)}/controller`, body),
    edgeEvents: (query = {}) => call("GET", `/api/edge/events${queryString(query)}`),
    check: (query = {}) => call("GET", `/api/edge/check${queryString(query)}`),
    cameras: () => call("GET", "/api/edge/cameras"),
    camera: (device, camera) => call("GET", cameraPath(device, camera)),
    saveCamera: (device, camera, body) => call("POST", cameraPath(device, camera), body),
    resetCamera: (device, camera, body) => call("POST", `${cameraPath(device, camera)}/reset`, body),
    copyToCamera: (device, camera, body) => call("POST", `${cameraPath(device, camera)}/copy`, body),
    saveSchedule: (device, camera, body) => call("PUT", `${cameraPath(device, camera).replace(/\/settings$/, "")}/schedule`, body),
    askForPicture: (device, camera) => call("POST", `${cameraPath(device, camera).replace(/\/settings$/, "")}/snapshot`),
    software: () => call("GET", "/api/software"),
    publishSoftware: (body) => call("POST", "/api/software", body),
    markSoftwareStable: (version) => call("POST", `/api/software/${encodeURIComponent(version)}/stable`),
    setUpdateTarget: (device, body) => call("PUT", `/api/software/devices/${encodeURIComponent(device)}`, body),
    commands: (device) => call("GET", `/api/edge/devices/${encodeURIComponent(device)}/commands`),
    command: (device, id) => call("GET", `/api/edge/devices/${encodeURIComponent(device)}/commands/${encodeURIComponent(id)}`),
    queueCommand: (device, body) => call("POST", `/api/edge/devices/${encodeURIComponent(device)}/commands`, body),
    cancelCommand: (device, id) => call("POST", `/api/edge/devices/${encodeURIComponent(device)}/commands/${encodeURIComponent(id)}/cancel`),
    armShell: (device, body) => call("POST", `/api/edge/devices/${encodeURIComponent(device)}/shell`, body),
    releases: () => call("GET", "/api/releases"),
    createRelease: (body) => call("POST", "/api/releases", body),
    publishRelease: (version) => call("POST", `/api/releases/${encodeURIComponent(version)}/release`),
    withdrawRelease: (version) => call("POST", `/api/releases/${encodeURIComponent(version)}/withdraw`),
    edgeAnalytics: (query = {}) => call("GET", `/api/edge/analytics${queryString(query)}`),
    edgePassed: (query = {}) => call("GET", `/api/edge/passed${queryString(query)}`),
    edgeStats: (hours) => call("GET", `/api/edge/stats${hours ? `?hours=${hours}` : ""}`),
  };
}
