import replay_accept as ra
from anpr_core.accept_policy import TODAY, AcceptRule, FrameVote
from anpr_core.accept_replay import ReplayPass, replay


def _pass(name: str, digits: str, confidence: float) -> ReplayPass:
    return ReplayPass(
        id=name,
        device="gate-1",
        reads=(FrameVote(digits, confidence),),
        truth="1871",
        frame_sharpness=(1.0,),
        logged_digits=digits,
        logged_accepted=confidence >= 0.85,
    )


def test_the_report_shows_the_data_each_rule_and_the_honest_bound() -> None:
    passes = [_pass("a", "1871", 0.95), _pass("b", "1877", 0.9), _pass("c", "1871", 0.5)]
    rules = {"today": TODAY, "very strict": AcceptRule(read_confidence=1.0)}
    text = ra.render(passes, replay(passes, rules))
    assert "3 checked passes" in text
    assert "reproduces the gate's own decision on 3 of 3" in text
    today = next(line for line in text.splitlines() if line.startswith("today "))
    assert "2/3 acc, 1 wrong" in today
    strict = next(line for line in text.splitlines() if line.startswith("very strict"))
    assert "0/3 accepted" in strict
    assert "95% upper bound" in text
