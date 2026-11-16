"""The idle cycle's director (pewpew.aura.director) and the cycle section
of the looks file: a seeded order, no repeat within the window, a dwell
drawn from its range, weights, every Nth slot a fresh look, rounds and
the end look, and operator input stopping it, all on engine time; a
fresh look made a slot ahead and played from its slot's own frame, or,
not made by then, a look of the cycle in its place and the fresh look at
the next fresh slot."""

from __future__ import annotations

import itertools
import json
import logging
from collections import Counter
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from fakes import LoopThread, Painter, aura_rig, layered, restore, rgb, solid
from pewpew.aura.book import CycleConfig, LookBook, LookError, load_looks, parse_looks
from pewpew.aura.control import NO_LOOKS_FILE, Exported
from pewpew.aura.director import Director, Slot
from pewpew.aura.looks import IDLE_OFF
from pewpew.aura.variety import at_once
from pewpew.compose import Look
from pewpew.errors import Refusal
from pewpew.jsonfile import write_atomic
from pewpew.testing.clock import FakeClock

pytestmark = pytest.mark.usefixtures("fake_ops")

NAMES = ["a", "b", "c", "d"]


def played(director: Director, config: CycleConfig, until: float, step: float = 0.5,
           names: list[str] = NAMES) -> list[tuple[float, Slot]]:
    """Each slot `director` plays from engine time 0 to `until`, with when."""
    out = []
    for t in np.arange(0.0, until, step):
        if (slot := director.tick(float(t), names, config)) is not None:
            out.append((float(t), slot))
    return out


def test_the_same_seed_plays_the_same_slots_at_the_same_times_and_another_seed_does_not():
    config = CycleConfig(idle=10.0, each=(5.0, 20.0), seed=3)
    first, again = played(Director(), config, 600.0), played(Director(), config, 600.0)
    assert first == again and len(first) > 20
    other = played(Director(), CycleConfig(idle=10.0, each=(5.0, 20.0), seed=4), 600.0)
    assert [s for _, s in other] != [s for _, s in first]


def test_no_look_repeats_within_the_window_and_each_dwell_is_within_its_range():
    for window in (1, 2, 3):
        config = CycleConfig(idle=1.0, each=(4.0, 9.0), window=window, seed=window)
        slots = played(Director(), config, 2000.0)
        names = [slot.name for _, slot in slots]
        assert all(names[i] not in names[max(0, i - window):i] for i in range(len(names)))
        gaps = np.diff([t for t, _ in slots])
        assert gaps.min() >= 4.0 and gaps.max() <= 9.0 + 0.5  # within a tick of the drawn dwell
        assert len(set(np.round(gaps, 1))) > 3  # the dwell varies


def test_a_window_past_the_looks_still_plays_and_one_look_plays_alone():
    slots = played(Director(), CycleConfig(idle=1.0, each=2.0, window=9), 100.0, names=["a", "b"])
    assert [s.name for _, s in slots][:6] in (["a", "b"] * 3, ["b", "a"] * 3)
    assert {s.name for _, s in played(Director(), CycleConfig(idle=1.0, each=2.0), 20.0, names=["a"])} == {"a"}


def test_a_heavier_look_plays_more_often():
    config = CycleConfig(idle=1.0, each=1.0, window=0, weights={"a": 6.0})
    counts = Counter(slot.name for _, slot in played(Director(), config, 2000.0))
    assert counts["a"] > 1.5 * max(counts[name] for name in NAMES[1:])


def test_every_fresh_th_slot_is_a_fresh_look_with_a_seed_of_its_own():
    slots = [slot for _, slot in played(Director(), CycleConfig(idle=1.0, each=3.0, fresh=3), 200.0)]
    fresh = [slot for slot in slots if slot.name is None]
    assert all(slot.name is None for slot in slots[2::3]) and len(fresh) == len(slots) // 3
    assert len({slot.seed for slot in fresh}) == len(fresh)
    assert not any(slot.name is None for _, slot in played(Director(), CycleConfig(idle=1.0, each=3.0), 200.0))


def test_after_its_rounds_it_plays_the_end_look_and_stops_until_input():
    director = Director()
    config = CycleConfig(idle=10.0, each=2.0, rounds=2, end="z")
    slots = played(director, config, 60.0)
    assert [slot.name for _, slot in slots][-1] == "z" and len(slots) == 2 * len(NAMES) + 1
    assert not director.running and director.tick(100.0, NAMES, config) is None
    director.touch(100.0)
    assert director.tick(105.0, NAMES, config) is None and director.tick(110.0, NAMES, config) is not None


def test_operator_input_stops_it_and_the_next_run_goes_on_with_the_sequence():
    config = CycleConfig(idle=5.0, each=2.0, seed=1)
    whole = [slot for _, slot in played(Director(), config, 40.0)]
    director = Director()
    first = [slot for _, slot in played(director, config, 9.0)]
    director.touch(9.0)
    assert not director.running and director.tick(13.0, NAMES, config) is None
    rest = [director.tick(14.0, NAMES, config)]
    assert first + rest == whole[: len(first) + 1]


def test_no_idle_or_no_looks_plays_nothing():
    assert played(Director(), CycleConfig(idle=None), 100.0) == []
    assert played(Director(), CycleConfig(idle=1.0), 100.0, names=[]) == []


# ---- the cycle section of the looks file --------------------------------------------------


def looks_text(**cycle) -> str:
    return json.dumps({"version": 4, "looks": {"a": layered("solid_test")}, "cycle": cycle})


def test_the_cycle_section_round_trips_with_a_dwell_range_seed_window_fresh_and_weights(tmp_path):
    config = CycleConfig(idle=60.0, each=(30.0, 90.0), seed=5, window=1, fresh=4, weights={"a": 2.0})
    book = LookBook({"a": solid(1.0, cycle=True)}, cycle=config)
    write_atomic(tmp_path / "looks.json", book.to_bytes())
    again = load_looks(tmp_path / "looks.json")
    assert again.cycle == config and again.cycle.dwell == (30.0, 90.0)
    assert json.loads((tmp_path / "looks.json").read_text())["cycle"]["each"] == [30.0, 90.0]
    assert CycleConfig(each=20.0).dwell == (20.0, 20.0)
    assert book.without("a").cycle.weights == {}


@pytest.mark.parametrize("cycle, message", [
    ({"each": [5, 2]}, "'each' is a number of seconds above 0, or a range [min, max] of them"),
    ({"each": [0, 2]}, "'each' is a number of seconds above 0"),
    ({"seed": -1}, "'seed' is a whole number of at least 0"),
    ({"window": 1.5}, "'window' is a whole number of at least 0"),
    ({"fresh": True}, "'fresh' is a whole number of at least 0"),
    ({"weights": {"zz": 1}}, "'weights' names 'zz', which is not a look"),
    ({"weights": {"a": 0}}, "the weight of 'a' is a number above 0"),
])
def test_a_bad_cycle_section_is_refused_naming_the_problem(cycle, message):
    with pytest.raises(LookError) as err:
        parse_looks(looks_text(**cycle))
    assert message in str(err.value)


# ---- the director through the aura --------------------------------------------------------


def test_the_aura_plays_the_director_s_slots_a_fresh_one_unsaved_and_input_stops_it(tmp_path: Path):
    looks: dict[str, Look] = {
        "red": solid(1.0, fade=0.0, cycle=True), "blue": solid(0.0, 0.0, 1.0, fade=0.0, cycle=True), "skip": solid(0.5),
    }
    rig = aura_rig(looks=looks, path=tmp_path / "looks.json", cycle=CycleConfig(idle=1.0, each=0.5, fresh=3),
                   variety=Painter)
    currents = []
    for k in range(1, 10):
        rig.frame(k * 0.5)
        currents.append(rig.looks.book.current)
    assert rig.looks.state()["cycling"]
    assert "skip" not in currents and {"red", "blue"} <= set(currents)
    assert None in currents[2:]  # the fresh slot: a made look, unsaved
    assert set(rig.looks.book.looks) == set(looks)
    rig.looks.touch()
    assert not rig.looks.state()["cycling"]


def solid_knobs(rig):
    """The knobs of the `solid` node that the rig's layer `base` runs now."""
    return rig.renderer().bound.node_params["solid"]


def test_unsaved_edits_hold_the_idle_cycle_off_until_they_are_undone(tmp_path: Path):
    looks = {"red": solid(1.0, fade=0.0, cycle=True), "blue": solid(0.0, 0.0, 1.0, fade=0.0, cycle=True)}
    rig = aura_rig(looks=looks, current="red", path=tmp_path / "looks.json", cycle=CycleConfig(idle=1.0, each=0.5))
    assert restore(rig) is None
    solid_knobs(rig).set("green", 0.5)
    for k in range(1, 9):
        rig.frame(k * 0.5)
    assert rig.looks.book.current == "red" and rig.looks.changed() and not rig.looks.state()["cycling"]
    solid_knobs(rig).set("green", 0.0)  # undone by hand, so the look is as saved
    for k in range(9, 15):
        rig.frame(k * 0.5)
    assert rig.looks.state()["cycling"]


class Held:
    """A `Submit` whose makes are done only when `release` runs them: a make
    slower than any slot."""

    def __init__(self) -> None:
        self.makes = 0
        self.waiting: list[tuple[Callable[[], Any], Future]] = []

    def __call__(self, job: Callable[[], Any]) -> Future:
        self.makes += 1
        future: Future = Future()
        self.waiting.append((job, future))
        return future

    def release(self) -> None:
        for job, future in self.waiting:
            future.set_result(job())
        self.waiting.clear()


LOOKS = {"red": solid(1.0, fade=0.0, cycle=True), "blue": solid(0.0, 0.0, 1.0, fade=0.0, cycle=True)}
# The cycle begins at 1 s; slot 2, fresh, at 1.5 s and slot 4 at 2.5 s.
FRESH = CycleConfig(idle=1.0, each=0.5, fresh=2)
GREEN, RED, BLUE = (rgb(*c, 4).tobytes() for c in ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)))


def shown(folder: Path, submit=at_once, *, variety: type = Painter, release_at: float | None = None):
    """Each frame, every 0.25 s from 0.25 to 2.75, of an aura whose idle
    cycle is `FRESH`, its fresh looks made by `variety` through `submit`;
    `release_at` lets a `Held` make finish before the frame at that time.
    Returns the frames and the rig."""
    folder.mkdir()
    rig = aura_rig(looks=LOOKS, path=folder / "looks.json", cycle=FRESH, variety=variety, submit=submit)
    out = []
    for k in range(1, 12):
        if k * 0.25 == release_at:
            submit.release()
        out.append(rig.frame(k * 0.25).tobytes())
    return out, rig


def test_a_fresh_slot_made_a_slot_ahead_plays_from_the_frame_at_its_own_time(tmp_path: Path):
    """Made at once, each fresh look plays from its slot's own frame, and
    the same inputs give the same frames."""
    jobs: list[Callable[[], Any]] = []

    def counted(job):
        jobs.append(job)
        return at_once(job)

    first, _ = shown(tmp_path / "a", counted)
    again, _ = shown(tmp_path / "b")
    assert first == again
    assert first[5] == first[6] == GREEN != first[7] and first[9] == GREEN  # from 1.5 s and 2.5 s, for 0.5 s
    assert len(jobs) == 2  # one make per fresh slot, each named a slot ahead


def test_a_fresh_slot_not_made_by_its_start_plays_a_cycle_look_and_the_next_fresh_slot_plays_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
):
    held = Held()
    with caplog.at_level(logging.INFO, logger="pewpew.aura.looks"):
        frames, rig = shown(tmp_path / "held", held, release_at=2.0)
    assert frames[5] in (RED, BLUE)  # 1.5 s: on time, but a look of the cycle
    assert "is not made yet, so this slot plays" in caplog.text
    assert frames[9] == GREEN and held.makes == 1  # 2.5 s: the look owed, not a second make
    director = Director()
    director.tick(1.0, list(LOOKS), FRESH)
    label = f"surprise {director.coming(list(LOOKS), FRESH)}"  # made for the cycle's second slot
    assert rig.looks.state()["made"] == label
    assert rig.looks.save() is None and rig.looks.book.current == label and rig.looks.state()["made"] is None
    again, _ = shown(tmp_path / "again", Held(), release_at=2.0)
    assert again == frames  # the same outcome of each make gives the same frames


def test_a_make_that_fails_plays_a_cycle_look_and_the_next_fresh_slot_makes_its_own(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
):
    seeds: list[int | None] = []

    class Failing(Painter):
        def surprise(self, seed=None):
            seeds.append(seed)
            self.fail = len(seeds) == 1
            return super().surprise(seed)

    folder = tmp_path / "f"
    folder.mkdir()
    rig = aura_rig(looks=LOOKS, path=folder / "looks.json", cycle=FRESH, variety=Failing)
    frames, errors = [], []
    for k in range(1, 12):
        frames.append(rig.frame(k * 0.25).tobytes())
        errors.append(rig.looks.error)
    assert frames[5] in (RED, BLUE) and frames[9] == GREEN
    failed = "cannot make a fresh look: NoLook: nothing made from seed 9"
    assert failed in caplog.text
    assert errors[5].startswith(failed) and errors[4] is None  # on the status line from the slot that failed
    assert len(seeds) == 2 and seeds[0] != seeds[1]


def test_a_fresh_slot_played_instead_owes_its_seed_to_the_next_fresh_slot():
    config = CycleConfig(idle=1.0, each=1.0, fresh=2, window=1)
    director = Director()
    first = director.tick(1.0, NAMES, config)
    fresh = director.tick(2.0, NAMES, config)
    assert first is not None and fresh is not None and fresh.name is None
    instead = director.instead()
    assert instead.name in NAMES and instead.name != first.name  # drawn for its slot, outside the window
    assert director.tick(3.0, NAMES, config) is not None and director.coming(NAMES, config) == fresh.seed
    assert director.tick(4.0, NAMES, config) == fresh  # the owed look, at its slot's time
    twin = Director()
    for t in (1.0, 2.0):
        twin.tick(t, NAMES, config)
    assert twin.instead() == instead  # the same draws for the same slots
    dropped = director.instead(owe=False)
    assert dropped.name in NAMES
    director.tick(5.0, NAMES, config)
    assert director.coming(NAMES, config) not in (None, fresh.seed)


# ---- the operator's times (`idle_cycle`) ------------------------------------------------


THREE = {
    "red": solid(1.0, fade=0.0, cycle=True), "green": solid(0.0, 1.0, 0.0, fade=0.0, cycle=True),
    "blue": solid(0.0, 0.0, 1.0, fade=0.0, cycle=True),
}


def ask(rig, **times: Any) -> Refusal | Exported | Future | None:
    """Send an `idle_cycle` request with `times`, answered by a loop thread
    between two frames, as a page's request is."""
    with LoopThread(rig.calls):
        return rig.control.request({"type": "idle_cycle", **times})


HOLDING = CycleConfig(idle=None, each=60.0, seed=5)


def times_rig(folder: Path, cycle: CycleConfig = HOLDING, **kw):
    """An aura on looks `THREE` in red, as saved, its idle cycle `cycle`."""
    rig = aura_rig(looks=THREE, current="red", path=folder / "looks.json", cycle=cycle, **kw)
    assert restore(rig) is None
    return rig


def test_an_operator_sets_the_times_which_the_file_keeps_at_once_and_a_field_left_out_keeps_its_own(
    tmp_path: Path,
):
    rig = times_rig(tmp_path, CycleConfig(idle=300.0, each=(40.0, 90.0), seed=5, window=1))
    solid_knobs(rig).set("green", 0.5)  # an unsaved edit, which stays unsaved
    assert ask(rig, idle=None) is None
    assert load_looks(rig.path).cycle == CycleConfig(idle=None, each=(40.0, 90.0), seed=5, window=1)
    assert ask(rig, each=120) is None
    assert load_looks(rig.path).cycle == CycleConfig(idle=None, each=120.0, seed=5, window=1)
    assert ask(rig, idle=30, each=45.5) is None
    assert rig.looks.book.cycle == load_looks(rig.path).cycle == CycleConfig(idle=30.0, each=45.5, seed=5, window=1)
    state = rig.looks.state()
    assert (state["idle"], state["dwell"], state["idle_off"]) == (30.0, [45.5, 45.5], False)
    assert rig.looks.changed() and load_looks(rig.path).looks["red"] == THREE["red"]


@pytest.mark.parametrize(("times", "reason"), [
    ({}, "idle_cycle sets 'idle', 'each' or both"),
    ({"idle": 0}, "'idle' is seconds from 1 to 86400, or null for off; got 0"),
    ({"idle": -5}, "'idle' is seconds from 1 to 86400, or null for off; got -5"),
    ({"idle": "300"}, "'idle' is seconds from 1 to 86400, or null for off; got '300'"),
    ({"idle": True}, "'idle' is seconds from 1 to 86400, or null for off; got True"),
    ({"each": None}, "'each' is seconds from 1 to 86400; got None"),
    ({"each": 0.5}, "'each' is seconds from 1 to 86400; got 0.5"),
    ({"idle": 60, "each": 1e9}, "'each' is seconds from 1 to 86400; got 1000000000.0"),
    ({"each": [40, 90]}, "'each' is seconds from 1 to 86400; got [40, 90]"),
    ({"each": False}, "'each' is seconds from 1 to 86400; got False"),
    ({"each": float("nan")}, "'each' is seconds from 1 to 86400; got nan"),
    ({"idle": float("inf")}, "'idle' is seconds from 1 to 86400, or null for off; got inf"),
    ({"idle": 10**400}, f"'idle' is seconds from 1 to 86400, or null for off; got {10**400!r}"),
])
def test_bad_times_are_refused_with_the_reason_and_the_file_is_untouched(tmp_path: Path, times, reason):
    rig = times_rig(tmp_path)
    before = rig.path.read_bytes() if rig.path.exists() else None
    assert ask(rig, **times) == Refusal(reason)
    assert (rig.path.read_bytes() if rig.path.exists() else None) == before


def test_no_looks_file_and_a_run_that_keeps_the_idle_cycle_off_refuse_the_times(tmp_path: Path):
    assert aura_rig().control.request({"type": "idle_cycle", "idle": 60}) == Refusal(NO_LOOKS_FILE)
    rig = times_rig(tmp_path, CycleConfig(idle=300.0), idle_off=True)
    assert rig.looks.state()["idle_off"] and rig.looks.state()["idle"] is None
    # Refused on the caller's thread: no loop runs here to answer it.
    assert rig.control.request({"type": "idle_cycle", "idle": 60}) == Refusal(IDLE_OFF)
    assert load_looks(rig.path).cycle.idle == 300.0 if rig.path.exists() else True


def test_next_says_when_the_next_look_comes_and_is_null_while_nothing_will_come(tmp_path: Path):
    """Waiting, `next` is the end of the idle wait from the request, which
    is input; running, the end of the slot playing; null while holding,
    while unsaved edits hold the wait, and while a trigger holds a look."""
    rig = times_rig(tmp_path)
    rig.frame(1.0)
    assert rig.looks.state()["next"] is None  # holding: idle is null
    assert ask(rig, idle=5, each=2) is None
    assert rig.looks.state()["next"] == 6.0  # the wait counts from the request at 1 s
    rig.frame(6.0)
    state = rig.looks.state()
    assert state["cycling"] and state["next"] == 8.0
    solid_knobs(rig).set("green", 0.5)
    rig.looks.touch()  # the edit, as operator input
    assert rig.looks.state()["next"] is None and not rig.looks.state()["cycling"]
    assert restore(rig) is None and rig.looks.state()["next"] == 11.0
    assert rig.looks.hold("cue", "blue", 3.0, 1, 6.0) is None
    assert rig.looks.state()["next"] is None


def test_a_wait_as_long_as_a_turn_keeps_shuffle_going_and_the_same_inputs_give_the_same_frames(tmp_path: Path):
    """With `idle` equal to `each`, a touch holds the look for one turn and
    the cycle goes on; holding (`idle` null) stops it. Every step is on
    engine time from a FakeClock, so two runs give byte-identical frames."""

    def run(folder: Path, dim: bool = False) -> tuple[list[bytes], list[str | None], list[float | None]]:
        folder.mkdir()
        rig = times_rig(folder)
        frames, currents, nexts = [], [], []
        for k, t in enumerate(FakeClock().frames(400, fps=10.0)):
            if k == 20:  # at 2 s: shuffle, a look every 3 s
                assert ask(rig, idle=3, each=3) is None
            if k == 100 and dim:  # at 10 s: the room's dim, which is no input to shuffle
                assert rig.control.master(0.5) is None
                rig.calls.drain()
            if k == 150:  # at 15 s: a touch, as a blackout is
                assert rig.control.blackout(False) is None
                rig.calls.drain()
            if k == 300:  # at 30 s: hold
                assert ask(rig, idle=None) is None
            frames.append(rig.frame(t).tobytes())
            currents.append(rig.looks.book.current)
            nexts.append(rig.looks.state()["next"])
        return frames, currents, nexts

    frames, currents, nexts = run(tmp_path / "a")
    assert (frames, currents, nexts) == run(tmp_path / "b")
    assert (frames, currents, nexts) == run(tmp_path / "c", dim=True)  # shuffle keeps its countdown
    changes = [k for k in range(1, len(currents)) if currents[k] != currents[k - 1]]
    assert set(currents[:50]) == {"red"}  # the first turn: 3 s from the request at 2 s
    assert nexts[20] == pytest.approx(5.0) and nexts[150] == pytest.approx(18.0)
    assert changes[0] == 50 and all(k < 300 for k in changes)  # the first frame from 5 s, at 5.1 s
    assert all(b - a >= 30 for a, b in itertools.pairwise(changes))  # a turn is 3 s, at 10 frames a second
    assert not any(c in range(150, 179) for c in changes)  # the touch at 15 s gives the look a whole turn
    assert set(nexts[301:]) == {None} and len(set(currents[300:])) == 1


def test_a_write_that_fails_refuses_the_times_and_changes_nothing(tmp_path: Path, monkeypatch):
    rig = times_rig(tmp_path, CycleConfig(idle=300.0, each=60.0))
    def fail(*_: Any) -> None:
        raise OSError(28, "No space left on device", str(tmp_path))
    monkeypatch.setattr("pewpew.aura.looks.write_atomic", fail)
    assert ask(rig, idle=None) == Refusal("cannot write the looks file; nothing was saved")
    assert rig.looks.book.cycle == CycleConfig(idle=300.0, each=60.0) and rig.looks.state()["idle"] == 300.0


def test_next_moves_with_a_change_mid_run_and_a_request_restarts_a_cycle_whose_rounds_ended(tmp_path: Path):
    rig = times_rig(tmp_path, CycleConfig(idle=1.0, each=2.0, rounds=1, end="red", seed=5))
    rig.frame(1.0)
    assert rig.looks.state()["cycling"] and rig.looks.state()["next"] == 3.0
    rig.frame(2.0)
    assert ask(rig, each=4) is None  # input at 2 s: the run stops; the next look after the 1 s wait
    assert not rig.looks.state()["cycling"] and rig.looks.state()["next"] == 3.0
    for t in (3.0, 7.0, 11.0):  # three slots, a round of the three looks, from 3 s
        rig.frame(t)
    assert rig.looks.state()["next"] == 15.0
    rig.frame(15.0)
    assert rig.looks.book.current == "red" and rig.looks.state()["next"] is None  # ended in `end`
    assert ask(rig, idle=2) is None
    assert rig.looks.state()["next"] == 17.0  # the request is input: the wait counts again


def test_the_director_s_timing_is_one_value_another_thread_reads_whole():
    director, config = Director(start=1.0), CycleConfig(idle=2.0, each=5.0)
    assert Director.next_at(director.timing, NAMES, config) == 3.0
    before = director.timing
    director.tick(3.0, NAMES, config)
    assert director.timing is not before and director.timing.running and director.timing.slot_end == 8.0
    steady = director.timing
    director.tick(4.0, NAMES, config)
    assert director.timing is steady  # nothing changed, nothing replaced
    assert Director.next_at(Director().timing, [], config) is None
