
import pytest
import time
import tracemalloc


@pytest.mark.parametrize("n", [
    100,
    1000,
    10000,
    100000,
    1000000
])
def test_performance(n):
    tracemalloc.start()
    start = time.perf_counter()

    try:
        data = generate_outbreaks(n)
        result = process_outbreaks(data)

        duration = time.perf_counter() - start
        current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    print(f"\nRecords: {n:,}")
    print(f"Time: {duration:.4f} seconds")
    print(f"Current memory: {current / 1024**2:.2f} MB")
    print(f"Peak memory: {peak / 1024**2:.2f} MB")
    print(f"Records per second: {n / duration:,.2f}")

    assert result is not None
