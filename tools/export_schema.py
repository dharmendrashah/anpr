"""Write the API contract as one JSON Schema file. The dashboard's TypeScript types come from it.

The Python models are the single source of truth. Run `python tools/export_schema.py` after
changing one; a test fails when the committed file is out of date.
"""

from __future__ import annotations

import json
from pathlib import Path

from anpr_core.capture_filter import EventCounts
from anpr_core.controller import ControllerSave
from anpr_core.front_rules import MIN_FRONT_AREA, REAR_VETO_IOU
from anpr_core.image_query import ImageQuery
from anpr_core.job_params import (
    IngestParams,
    PrelabelParams,
    RescoreParams,
    TidyParams,
    TrainDigitsParams,
    TrainJobParams,
    TrainOcrParams,
)
from anpr_core.models import ModelRecord
from anpr_core.passed import PassedSummary
from anpr_core.records import PLATE_PATTERN
from anpr_core.tasks import HUB_CLASSES
from anpr_core.verdict import Measure, Verdict
from anpr_hub.agent_api import AgentDetail, HealthPage
from anpr_hub.analytics_api import AnalyticsView
from anpr_hub.api import (
    GoldenBody,
    GoldenSampleBody,
    GoldenSampleResult,
    ImageDetail,
    ImagePage,
    ImageView,
    JobBody,
    JobCreated,
    JobFailedToStart,
    JobPage,
    QueueCounts,
    ReviewBody,
    Stats,
)
from anpr_hub.camera_api import CameraCopy, CameraDetail, CameraPage, CameraReset, CameraSave
from anpr_hub.check_api import CheckPage
from anpr_hub.command_api import CommandBody, CommandPage, ShellBody
from anpr_hub.edge_api import (
    BulkReviewBody,
    BulkReviewResult,
    CaptureReviewBody,
    DeviceCreate,
    DeviceCreated,
    DeviceEnable,
    DevicePage,
    DeviceUpdate,
    EdgeStats,
    EventDetail,
    EventPage,
    ProposalBatchBody,
    ProposalBatchResult,
    TrainingTally,
)
from anpr_hub.model_catalogue import (
    GateModel,
    ModelPage,
    ModelTypePage,
    ModelTypeSummary,
    ModelView,
    Promotion,
)
from anpr_hub.releases_api import ReleaseCreate, ReleasePage, ReleaseView
from anpr_hub.software_api import SoftwareCreate, SoftwareView, UpdateTargetBody
from anpr_hub.video_api import VideoPlan
from pydantic import BaseModel

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "apps/web/src/api/schema.json"

CONTRACT: tuple[type[BaseModel], ...] = (
    CheckPage,
    PassedSummary,
    AgentDetail,
    HealthPage,
    CameraSave,
    CameraReset,
    CameraCopy,
    CameraPage,
    CameraDetail,
    ImageView,
    ImageDetail,
    ImagePage,
    QueueCounts,
    ImageQuery,
    ReviewBody,
    GoldenBody,
    GoldenSampleBody,
    GoldenSampleResult,
    JobBody,
    JobPage,
    JobCreated,
    JobFailedToStart,
    ModelRecord,
    ModelPage,
    ModelView,
    ModelTypePage,
    ModelTypeSummary,
    GateModel,
    Verdict,
    Measure,
    Promotion,
    Stats,
    IngestParams,
    PrelabelParams,
    TrainJobParams,
    RescoreParams,
    TidyParams,
    TrainOcrParams,
    TrainDigitsParams,
    DeviceCreate,
    DeviceCreated,
    DeviceEnable,
    DevicePage,
    EventPage,
    AnalyticsView,
    EdgeStats,
    DeviceUpdate,
    ControllerSave,
    EventCounts,
    EventDetail,
    BulkReviewBody,
    BulkReviewResult,
    ProposalBatchBody,
    ProposalBatchResult,
    TrainingTally,
    VideoPlan,
    CaptureReviewBody,
    ReleaseCreate,
    ReleasePage,
    ReleaseView,
    SoftwareView,
    SoftwareCreate,
    UpdateTargetBody,
    CommandPage,
    CommandBody,
    ShellBody,
)


# What the dashboard sends has optional fields; what it receives always has every field.
REQUESTS = {
    ReviewBody,
    ImageQuery,
    GoldenBody,
    GoldenSampleBody,
    JobBody,
    IngestParams,
    PrelabelParams,
    TrainJobParams,
    RescoreParams,
    TidyParams,
    TrainOcrParams,
    TrainDigitsParams,
    DeviceCreate,
    DeviceEnable,
    DeviceUpdate,
    ControllerSave,
    CaptureReviewBody,
    BulkReviewBody,
    ReleaseCreate,
    SoftwareCreate,
    UpdateTargetBody,
    CommandBody,
    ShellBody,
}


def _without_titles(node: object) -> object:
    """Pydantic titles every field, which makes the generator name a type for each one."""
    if isinstance(node, dict):
        return {
            key: _without_titles(value)
            for key, value in node.items()
            if not (key == "title" and isinstance(value, str))
        }
    if isinstance(node, list):
        return [_without_titles(item) for item in node]
    return node


def build_schema() -> dict[str, object]:
    definitions: dict[str, object] = {}
    for model in CONTRACT:
        schema = model.model_json_schema(ref_template="#/$defs/{model}")
        definitions.update(schema.pop("$defs", {}))
        definitions[model.__name__] = schema
    definitions = dict(_without_titles(definitions))  # type: ignore[call-overload]
    for name, definition in definitions.items():
        if name not in {m.__name__ for m in REQUESTS} and isinstance(definition, dict):
            properties = definition.get("properties")
            if isinstance(properties, dict):
                definition["required"] = sorted(properties)  # responses always carry every field
    return {
        "title": "ApiContract",
        "x-hub-classes": list(HUB_CLASSES.names),
        "x-min-front-area": MIN_FRONT_AREA,
        "x-rear-veto-iou": REAR_VETO_IOU,
        "x-plate-pattern": PLATE_PATTERN.pattern,
        "type": "object",
        "additionalProperties": False,
        "properties": {m.__name__: {"$ref": f"#/$defs/{m.__name__}"} for m in CONTRACT},
        "required": [m.__name__ for m in CONTRACT],
        "$defs": definitions,
    }


def render() -> str:
    return json.dumps(build_schema(), indent=2, sort_keys=True) + "\n"


def main() -> None:
    SCHEMA_PATH.parent.mkdir(parents=True, exist_ok=True)
    SCHEMA_PATH.write_text(render())


if __name__ == "__main__":
    main()
