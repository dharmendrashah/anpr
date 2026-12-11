from agent_support import FakeShell
from anpr_agent.cleanup import CLEAN_EVERY_S, Cleaner
from anpr_agent.docker import DockerImages
from anpr_agent.shell import ShellResult

REPO = "ghcr.io/dharmendrashah/anpr-edge"
LISTING = (
    f"{REPO}:1.7.0\n{REPO}:1.6.0\n{REPO}:1.5.0\n{REPO}:1.4.0\n{REPO}:<none>\nother/app:latest\n"
)


class FakeImages:
    def __init__(self, listed: list[str] | None, refuse: tuple[str, ...] = ()) -> None:
        self.listed = listed
        self.refuse = refuse
        self.removed: list[str] = []
        self.pruned = 0

    def of_repo(self, repo: str) -> list[str] | None:
        return self.listed

    def remove(self, image: str) -> bool:
        if image in self.refuse:
            return False
        self.removed.append(image)
        return True

    def prune_unnamed(self) -> bool:
        self.pruned += 1
        return True


class Clock:
    t = 100.0

    def __call__(self) -> float:
        return self.t


def _cleaner(
    images: FakeImages, current: str | None = f"{REPO}:1.6.0", clock: Clock | None = None
) -> Cleaner:
    return Cleaner(images, lambda: current, REPO, clock or Clock())


def test_the_running_image_and_the_newest_other_are_kept_and_older_ones_removed() -> None:
    images = FakeImages(LISTING.split())
    removed = _cleaner(images).run_if_due()
    assert removed == (f"{REPO}:1.5.0", f"{REPO}:1.4.0")
    assert images.removed == list(removed)
    assert images.pruned == 1


def test_an_image_of_another_project_or_without_a_name_is_never_removed_by_name() -> None:
    images = FakeImages(["other/app:latest", f"{REPO}:<none>", f"{REPO}:1.6.0"])
    assert _cleaner(images).run_if_due() == ()
    assert images.removed == []


def test_an_image_docker_refuses_to_remove_is_not_reported_as_removed() -> None:
    images = FakeImages(LISTING.split(), refuse=(f"{REPO}:1.5.0",))
    assert _cleaner(images).run_if_due() == (f"{REPO}:1.4.0",)


def test_a_gate_the_agent_does_not_manage_is_left_alone() -> None:
    images = FakeImages(LISTING.split())
    assert _cleaner(images, current=None).run_if_due() == ()
    assert (images.removed, images.pruned) == ([], 0)


def test_docker_not_answering_removes_nothing() -> None:
    images = FakeImages(None)
    assert _cleaner(images).run_if_due() == ()
    assert images.pruned == 0


def test_it_cleans_once_a_day() -> None:
    clock = Clock()
    images = FakeImages(LISTING.split())
    cleaner = _cleaner(images, clock=clock)
    cleaner.run_if_due()
    clock.t += CLEAN_EVERY_S - 1
    cleaner.run_if_due()
    assert images.pruned == 1
    clock.t += 1
    cleaner.run_if_due()
    assert images.pruned == 2


def test_docker_is_asked_the_way_an_operator_would_by_hand() -> None:
    shell = FakeShell(
        {
            f"docker image ls {REPO} --format {{{{.Repository}}}}:{{{{.Tag}}}}": ShellResult(
                0, f"{REPO}:1.7.0\n{REPO}:1.6.0\n"
            ),
            f"docker rmi {REPO}:1.6.0": ShellResult(0, ""),
            "docker image prune -f": ShellResult(0, ""),
        }
    )
    docker = DockerImages(shell)
    assert docker.of_repo(REPO) == [f"{REPO}:1.7.0", f"{REPO}:1.6.0"]
    assert docker.remove(f"{REPO}:1.6.0")
    assert docker.prune_unnamed()
    assert not docker.remove("something/else:1")  # the fake answers "did not run"
    assert DockerImages(FakeShell()).of_repo(REPO) is None
