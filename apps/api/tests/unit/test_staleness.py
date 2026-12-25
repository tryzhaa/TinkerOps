"""What a brief change undoes, decided without a database."""

import uuid

from common.constants import ArtifactKind as K
from workflow.enums import TaskStatus as S
from workflow.staleness import ArtifactRow, TaskRow, compute_impact


def art(kind: K, *, approved: bool = True, stale: bool = False, published: bool = False):
    return ArtifactRow(uuid.uuid4(), kind, 1, stale, approved, published)


def task(name: str, status: S, artifact: ArtifactRow | None = None, after: tuple = ()):
    return TaskRow(uuid.uuid4(), name, status, artifact.id if artifact else None, after)


def test_no_change_undoes_nothing() -> None:
    letter = art(K.LETTER_TEXT)
    assert compute_impact([], 2, [letter], [task("Letter", S.DONE, letter)]).is_empty


def test_a_time_change_voids_approvals_and_reopens_their_tasks() -> None:
    letter, poster = art(K.LETTER_TEXT), art(K.POSTER_FEED)
    draft = task("Draft letter", S.DONE, letter)
    render = task("Render poster", S.AWAITING_APPROVAL, poster)
    impact = compute_impact(["starts_at"], 2, [letter, poster], [draft, render])
    assert set(impact.voided) == {"letter_text", "poster_feed"}
    assert set(impact.reopened) == {"Draft letter", "Render poster"}


def test_tasks_downstream_of_a_reopened_task_are_reopened_too() -> None:
    letter = art(K.LETTER_TEXT)
    draft = task("Draft letter", S.DONE, letter)
    approve = task("Approve letter", S.DONE, None, (draft.id,))
    later = task("Not started", S.PENDING, None, (approve.id,))
    impact = compute_impact(["starts_at"], 2, [letter], [draft, approve, later])
    assert set(impact.reopened) == {"Draft letter", "Approve letter"}


def test_the_plan_survives_a_time_change_but_not_a_mode_change() -> None:
    plan = art(K.PLAN)
    assert compute_impact(["starts_at"], 2, [plan], []).artifact_ids == ()
    assert compute_impact(["mode"], 2, [plan], []).artifact_ids == (plan.id,)


def test_published_work_is_named_because_it_cannot_be_recalled() -> None:
    caption = art(K.CAPTION_INSTAGRAM, published=True)
    assert compute_impact(["starts_at"], 2, [caption], []).published == ("caption_instagram",)


def test_an_unapproved_draft_goes_stale_without_a_voided_approval() -> None:
    draft = art(K.POST_LINKEDIN, approved=False)
    impact = compute_impact(["title"], 2, [draft], [])
    assert impact.artifact_ids == (draft.id,) and impact.voided == ()


def test_already_stale_work_is_not_counted_again() -> None:
    assert compute_impact(["title"], 2, [art(K.LETTER_TEXT, stale=True)], []).is_empty


def test_a_running_task_is_reported_not_reopened() -> None:
    poster = art(K.POSTER_FEED)
    running = task("Render poster", S.RUNNING, poster)
    impact = compute_impact(["starts_at"], 2, [poster], [running])
    assert impact.in_flight == ("Render poster",) and impact.reopened == ()


def test_the_planner_may_spare_work_but_never_add_to_it() -> None:
    letter, poster = art(K.LETTER_TEXT), art(K.POSTER_FEED)
    spared = compute_impact(["starts_at"], 2, [letter, poster], [], {K.POSTER_FEED})
    assert spared.artifact_ids == (poster.id,)
    # A proposal naming something the blunt rule would not touch is discarded.
    greedy = compute_impact(["starts_at"], 2, [letter], [], {K.LETTER_TEXT, K.POST_LINKEDIN})
    assert greedy.artifact_ids == (letter.id,)
