# -*- coding: utf-8 -*-
"""ball_core 的离线单测（CPython，不需要摄像头）。

运行：
    python tools/test_ball_core.py
或在项目根目录：
    <Python> tools\\test_ball_core.py

覆盖：形状筛选、候选选择、门限拒绝、3 帧外推、valid 翻转、丢帧后重捕。
"""

import os
import sys
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "openmv", "lib")
sys.path.insert(0, LIB)

import ball_core as core  # noqa: E402


CFG = SimpleNamespace(
    MIN_PIXELS=120,
    MAX_PIXELS=20000,
    MIN_ROUNDNESS=0.50,
    MIN_DENSITY=0.45,
    ASPECT_TOL=0.35,
    MAX_JUMP_PX=60,
    LOST_FRAMES_MAX=3,
    EMA_ALPHA=0.5,
    VEL_ALPHA=0.3,
    MAX_DT_MS=100,
    SPEED_EMA_ALPHA=0.35,
    SPEED_DECAY_LOST=0.85,
    SPEED_MAX_MM_S=1500.0,
    SPEED_MAX_DT_MS=200,
    PREDICT_BEFORE_FILTER=True,
    SMALL_BLOB_PIXELS=150,
    SMALL_ROUNDNESS=0.35,
    SMALL_DENSITY=0.35,
    SMALL_ASPECT_TOL=0.5,
    TRACK_RELAX=True,
    RELAX_ROUNDNESS=0.35,
    RELAX_DENSITY=0.35,
    RELAX_ASPECT=0.70,
)


class Blob:
    """模拟 OpenMV v5 的 blob 属性。"""

    def __init__(self, cx, cy, w=30, h=30, pixels=600,
                 roundness=0.9, density=0.7):
        self.cx = cx
        self.cy = cy
        self.w = w
        self.h = h
        self.pixels = pixels
        self.roundness = roundness
        self.density = density
        self.x = int(cx - w / 2)
        self.y = int(cy - h / 2)
        self.rect = (self.x, self.y, w, h)
        self.area = w * h


TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


@test
def test_good_ball_passes():
    assert core.is_ball_like(Blob(100, 100), CFG)


@test
def test_too_small_rejected():
    assert not core.is_ball_like(Blob(100, 100, pixels=50), CFG)


@test
def test_too_large_rejected():
    assert not core.is_ball_like(Blob(100, 100, pixels=30000), CFG)


@test
def test_elongated_rejected():
    assert not core.is_ball_like(Blob(100, 100, w=80, h=10), CFG)


@test
def test_low_roundness_rejected():
    assert not core.is_ball_like(Blob(100, 100, roundness=0.2), CFG)


@test
def test_low_density_rejected():
    assert not core.is_ball_like(Blob(100, 100, density=0.2), CFG)


@test
def test_pick_largest():
    a = Blob(50, 50, pixels=200)
    b = Blob(60, 60, pixels=900)
    c = Blob(70, 70, pixels=400)
    assert core.pick_largest([a, b, c]) is b
    assert core.pick_largest([]) is None


@test
def test_pick_near():
    a = Blob(100, 100)
    b = Blob(200, 100)
    assert core.pick_near([a, b], 110, 100, 40) is a
    assert core.pick_near([a, b], 150, 100, 40) is None


@test
def test_tracker_first_measure():
    tracker = core.Tracker(CFG)
    x, y, valid, lost = tracker.update([Blob(100, 120)], 33)
    assert valid is True and lost == 0
    assert abs(x - 100.0) < 0.001 and abs(y - 120.0) < 0.001


@test
def test_tracker_no_ball_initial():
    tracker = core.Tracker(CFG)
    x, y, valid, lost = tracker.update([], 33)
    assert valid is False
    assert x == 0.0 and y == 0.0
    # 重捕：第一帧出现目标应接受
    x, y, valid, lost = tracker.update([Blob(50, 60)], 33)
    assert valid is True and abs(x - 50.0) < 0.001


@test
def test_tracker_smoothing():
    tracker = core.Tracker(CFG)
    tracker.update([Blob(100, 100)], 33)
    x, y, valid, lost = tracker.update([Blob(110, 100)], 33)
    assert valid is True
    assert 100.0 < x < 110.0  # 位置做了 EMA，不会直接跳满


@test
def test_gate_rejects_far_jump():
    tracker = core.Tracker(CFG)
    tracker.update([Blob(100, 100)], 33)
    tracker.update([Blob(110, 100)], 33)
    x, y, valid, lost = tracker.update([Blob(300, 100)], 33)
    assert valid is True
    assert lost == 1  # 远处候选被门限拒绝，按丢帧处理
    assert x < 130.0  # 没有被 300 拉过去


@test
def test_prediction_and_valid_after_three_losses():
    tracker = core.Tracker(CFG)
    tracker.update([Blob(100, 100)], 33)
    tracker.update([Blob(110, 100)], 33)
    # 第 1~3 帧丢帧：外推，仍 valid
    for expected_lost in (1, 2, 3):
        x, y, valid, lost = tracker.update([], 33)
        assert valid is True, "lost=%d 时应该仍 valid" % expected_lost
        assert lost == expected_lost
    # 第 4 帧丢帧：valid=0
    x, y, valid, lost = tracker.update([], 33)
    assert valid is False
    assert lost == 4


@test
def test_reacquire_after_long_loss():
    tracker = core.Tracker(CFG)
    tracker.update([Blob(100, 100)], 33)
    tracker.update([Blob(110, 100)], 33)
    for _ in range(4):
        tracker.update([], 33)
    # 长时间消失后在远处重新出现：应该解除门限并重捕
    x, y, valid, lost = tracker.update([Blob(300, 200)], 33)
    assert valid is True
    assert lost == 0
    assert abs(x - 300.0) < 0.001 and abs(y - 200.0) < 0.001
    # 重捕后速度清零，下一帧小位移不应产生大跳变
    x, y, valid, lost = tracker.update([Blob(310, 200)], 33)
    assert valid is True
    assert 300.0 < x < 310.0


@test
def test_speed_first_sample_is_zero():
    est = core.SpeedEstimator(CFG)
    vx, vy = est.update(50.0, -20.0, 100, True)
    assert vx == 0.0 and vy == 0.0
    assert est.speed() == 0.0 and est.direction() == 0.0


@test
def test_speed_constant_velocity():
    # 每 100 ms 前进 10 mm -> 100 mm/s
    est = core.SpeedEstimator(CFG)
    est.update(0.0, 0.0, 100, True)
    for i in range(1, 40):
        vx, vy = est.update(10.0 * i, 0.0, 100, True)
    assert abs(vx - 100.0) < 1.0, vx
    assert abs(vy) < 1e-6
    assert abs(est.speed() - 100.0) < 1.0


@test
def test_speed_direction_forward_is_90deg():
    # 只沿 +y 走：方向应为 +90°
    est = core.SpeedEstimator(CFG)
    est.update(0.0, 0.0, 100, True)
    for i in range(1, 40):
        est.update(0.0, 5.0 * i, 100, True)
    assert abs(est.direction() - 90.0) < 1.0, est.direction()
    assert abs(est.speed() - 50.0) < 1.0


@test
def test_speed_direction_negative_x():
    est = core.SpeedEstimator(CFG)
    est.update(0.0, 0.0, 100, True)
    for i in range(1, 40):
        est.update(-8.0 * i, 0.0, 100, True)
    assert abs(abs(est.direction()) - 180.0) < 1.0, est.direction()


@test
def test_speed_decays_when_not_measured():
    est = core.SpeedEstimator(CFG)
    est.update(0.0, 0.0, 100, True)
    for i in range(1, 40):
        est.update(10.0 * i, 0.0, 100, True)
    before = est.speed()
    assert before > 50.0
    for _ in range(10):
        est.update(0.0, 0.0, 100, False)
    assert est.speed() < before * 0.5


@test
def test_speed_ignores_long_gap():
    # 卡帧（dt 超过上限）不应产生一个巨大的假速度
    est = core.SpeedEstimator(CFG)
    est.update(0.0, 0.0, 100, True)
    for i in range(1, 40):
        est.update(10.0 * i, 0.0, 100, True)
    v_before = est.speed()
    vx, vy = est.update(500.0, 0.0, 1000, True)
    assert abs(vx) < v_before
    assert abs(vx) <= CFG.SPEED_MAX_MM_S


@test
def test_speed_clamped():
    est = core.SpeedEstimator(CFG)
    est.update(0.0, 0.0, 10, True)
    vx, vy = est.update(1000.0, 0.0, 10, True)  # 原始 100000 mm/s
    assert abs(vx) <= CFG.SPEED_MAX_MM_S, vx


@test
def test_no_lag_on_constant_velocity():
    """匀速运动时跟踪输出不应滞后（α-β 预测修正的回归测试）。

    旧实现 "last + α*(meas-last)" 在 20 fps、156 px/s 下稳态滞后约 7.8 px，
    这正是"04 的十字总比球慢一点"的原因。
    """
    tracker = core.Tracker(CFG)
    dt = 50.0            # 20 fps
    v = 156.0            # px/s
    pos = 100.0
    errs = []
    for i in range(40):
        pos += v * dt / 1000.0
        x, y, valid, lost = tracker.update([Blob(pos, 100.0, w=12, h=12, pixels=110)], dt)
        if i > 10:
            errs.append(abs(pos - x))
    lag = sum(errs) / len(errs)
    assert lag < 0.5, "匀速滞后 %.2f px" % lag


@test
def test_motion_blur_rejected_strict_but_accepted_when_locked():
    """运动模糊把球拉长后：严格门槛会拒（高速丢球的原因），锁定后应接受。

    数据来自合成实验：13 px 的球 + 11 px 水平模糊 -> 19x13、长宽比 1.46，
    超过 ASPECT_TOL=0.35 被拒；这正是"球一动就丢"的直接原因。
    """
    blurred = Blob(100, 100, w=19, h=13, pixels=215, roundness=0.96, density=0.87)
    assert not core.is_ball_like(blurred, CFG), "严格门槛不应接受被拉长的色块"
    assert core.is_ball_like(blurred, CFG, loose=True), "锁定后应接受"


def main():
    failed = 0
    for fn in TESTS:
        try:
            fn()
            print("PASS  %s" % fn.__name__)
        except AssertionError as err:
            failed += 1
            print("FAIL  %s  %s" % (fn.__name__, err))
        except Exception as err:  # noqa: BLE001
            failed += 1
            print("ERROR %s  %r" % (fn.__name__, err))
    print("-" * 48)
    print("%d/%d passed" % (len(TESTS) - failed, len(TESTS)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
