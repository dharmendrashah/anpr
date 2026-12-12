"""The models as the dashboard shows them: four types, a number for each version, where each runs.

One pass over the models and the releases answers every page, so Overview, Training and Releases
cannot disagree. Nothing here changes a record.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from anpr_core.model_types import MODEL_TYPES, ModelType, known_task
from anpr_core.model_versions import version_numbers
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.ports import ModelRepository, ReleaseRepository
from anpr_core.registry import check_promotion, newest_chosen
from anpr_core.releases import Release, ReleaseStatus, current_release
from anpr_core.verdict import Verdict, compare
from anpr_hub.http import HttpError, Request, Response
from pydantic import BaseModel

_Route = tuple[str, re.Pattern[str], Callable[..., Response], str]
_MODEL_ID = re.compile(r"[A-Za-z0-9_.-]{1,80}")


class Promotion(BaseModel):
    promoted: bool
    reasons: list[str]


class ModelView(ModelRecord):
    """A model with its number, the releases that hold it and, for a candidate, whether it may be
    promoted now and why not."""

    promotion: Promotion | None = None
    version: int  # its number inside its type: v1, v2, v3
    released_in: list[str]  # versions of the releases that hold it


class ModelPage(BaseModel):
    items: list[ModelView]


class GateModel(BaseModel):
    release: str  # the version of the release the gates run
    model_id: str
    model_version: int | None  # None when the record has gone


class ModelTypeSummary(BaseModel):
    task: str
    label: str
    does: str
    kind: str
    trained_here: bool
    train_job: str | None
    in_bundle: bool
    auto_train: bool
    auto_promote: bool
    score_label: str
    chosen: ModelView | None  # the best model the hub has; not necessarily on a gate
    newest_candidate: ModelView | None
    ready_candidate: ModelView | None  # the newest candidate that beats the chosen model
    on_gates: GateModel | None  # what the release on the gates holds; None when not a bundle model
    chosen_not_released: bool  # a bundle model that is chosen but is not what the gates run


class ModelTypePage(BaseModel):
    items: list[ModelTypeSummary]


def _released_in(releases: Iterable[Release]) -> dict[str, list[str]]:
    held: dict[str, list[str]] = {}
    for release in releases:
        if release.status is ReleaseStatus.WITHDRAWN:
            continue
        for released in release.models.values():
            held.setdefault(released.model_id, []).append(release.version)
    return held


def build_views(models: list[ModelRecord], releases: list[Release]) -> list[ModelView]:
    numbers = version_numbers(models)
    held = _released_in(releases)
    chosen = {
        task.task: newest_chosen(m for m in models if m.task == task.task) for task in MODEL_TYPES
    }
    views: list[ModelView] = []
    for model in models:
        promotion = None
        if model.status is ModelStatus.CANDIDATE and known_task(model.task):
            decision = check_promotion(model, chosen[model.task])
            promotion = Promotion(promoted=decision.promote, reasons=list(decision.reasons))
        views.append(
            ModelView(
                **model.model_dump(),
                promotion=promotion,
                version=numbers[model.id],
                released_in=held.get(model.id, []),
            )
        )
    return views


def build_summaries(
    models: list[ModelRecord], releases: list[Release], auto_promote: bool = False
) -> list[ModelTypeSummary]:
    views = build_views(models, releases)
    gates = current_release(releases)
    return [
        _summary(spec, [v for v in views if v.task == spec.task], gates, auto_promote)
        for spec in MODEL_TYPES
    ]


def _summary(
    spec: ModelType, views: list[ModelView], gates: Release | None, auto_promote: bool
) -> ModelTypeSummary:
    chosen = newest_chosen(views)
    chosen_view = next((v for v in views if chosen is not None and v.id == chosen.id), None)
    candidates = sorted(
        (v for v in views if v.status is ModelStatus.CANDIDATE),
        key=lambda v: (v.created_at, v.id),
        reverse=True,
    )
    ready = next((v for v in candidates if v.promotion and v.promotion.promoted), None)
    on_gates = _on_gates(spec, views, gates)
    return ModelTypeSummary(
        task=spec.task,
        label=spec.label,
        does=spec.does,
        kind=spec.kind,
        trained_here=spec.train_job is not None,
        train_job=spec.train_job,
        in_bundle=spec.in_bundle,
        auto_train=spec.auto_train,
        auto_promote=spec.auto_promote and auto_promote,
        score_label=spec.score_label,
        chosen=chosen_view,
        newest_candidate=candidates[0] if candidates else None,
        ready_candidate=ready,
        on_gates=on_gates,
        chosen_not_released=(
            spec.in_bundle
            and chosen_view is not None
            and (on_gates is None or on_gates.model_id != chosen_view.id)
        ),
    )


def _on_gates(spec: ModelType, views: list[ModelView], gates: Release | None) -> GateModel | None:
    if gates is None or not spec.in_bundle:
        return None
    held = gates.models.get(spec.task)
    if held is None:
        return None
    number = next((v.version for v in views if v.id == held.model_id), None)
    return GateModel(release=gates.version, model_id=held.model_id, model_version=number)


@dataclass(frozen=True)
class ModelCatalogue:
    models: ModelRepository
    releases: ReleaseRepository | None = None
    auto_promote: bool = False  # the hub switch; a model type reports it only when both allow

    def routes(self) -> list[_Route]:
        return [
            ("GET", re.compile(r"/api/models"), self._list, "admin"),
            ("GET", re.compile(r"/api/model-types"), self._types, "admin"),
            ("GET", re.compile(r"/api/models/compare"), self._compare, "admin"),
        ]

    def _releases(self) -> list[Release]:
        return [] if self.releases is None else self.releases.list()

    def _list(self, request: Request) -> Response:
        task = request.query.get("task")
        everything = build_views(self.models.list(), self._releases())
        items = [v for v in everything if task is None or v.task == task]
        return Response(200, ModelPage(items=items).model_dump(mode="json"))

    def _types(self, request: Request) -> Response:
        page = ModelTypePage(
            items=build_summaries(self.models.list(), self._releases(), self.auto_promote)
        )
        return Response(200, page.model_dump(mode="json"))

    def _compare(self, request: Request) -> Response:
        """`a` is judged against `b`, the one it would replace. Leave `b` out if none is chosen."""
        other = self._model(request.query.get("a"), "a")
        base_id = request.query.get("b")
        base = None if base_id is None else self._model(base_id, "b")
        try:
            verdict: Verdict = compare(other, base)
        except ValueError as error:
            raise HttpError(422, str(error)) from error
        return Response(200, verdict.model_dump(mode="json"))

    def _model(self, model_id: str | None, name: str) -> ModelRecord:
        if model_id is None or _MODEL_ID.fullmatch(model_id) is None:
            raise HttpError(422, f"give the model id as {name}=")
        found = self.models.get(model_id)
        if found is None:
            raise HttpError(404, f"unknown model {model_id!r}")
        return found
