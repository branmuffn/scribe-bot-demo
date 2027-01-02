"""How slow is this computer right now? A speed limit is meant for a cool M14; on a hot, slowed-down or busy one it has
to stretch, or the tests turn red (and stop a deploy) although nothing is wrong.

    limit_s(1.0)   # 1 second on a cool M14, more when the same fixed piece of work takes longer at this moment

COOL_M14_S is what that piece of work takes on the M14 when it is cool and has nothing to do. NOT MEASURED YET (2027-01-01):
0.020 is a careful guess from a 2.3 GHz Xeon (0.017), on the high side on purpose, because a number that is too high only
makes the limits stricter, never looser. To measure it, on the M14 while `m14` says Speed 100% and nothing is being processed:
    cd ~/scribe-bot && uv run python tests/unit/yardstick.py
Write the number it prints here, with the date."""
import time

COOL_M14_S = 0.020


def work_s() -> float:
    """Seconds for 200,000 rounds of a small loop, best of three."""
    return min(_once() for _ in range(3))


def _once() -> float:
    start, x = time.perf_counter(), 0
    for i in range(200_000):
        x = (x + i * i) % 1_000_003
    return time.perf_counter() - start


def limit_s(cool_s: float) -> float:
    """Never under the limit itself: a faster computer gets no stricter one."""
    return cool_s * max(1.0, work_s() / COOL_M14_S)


if __name__ == "__main__":
    print(f"COOL_M14_S = {min(work_s() for _ in range(5)):.4f}   # measured {time.strftime('%Y-%m-%d')}")
