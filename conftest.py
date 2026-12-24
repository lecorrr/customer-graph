"""What the tests of all packages share: how those run that need a service or a JVM."""

import pytest

# Every DataFrame that was collected leaves a connection to the JVM for the garbage collector.
PYSPARK_LEAVES_SOCKETS = "ignore:Exception ignored in. <socket:pytest.PytestUnraisableExceptionWarning"


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Tests that share a database or a Spark session run one after the other in one process."""
    for item in items:
        if item.get_closest_marker("spark"):
            item.add_marker(pytest.mark.filterwarnings(PYSPARK_LEAVES_SOCKETS))
        for kind in ("spark", "graph"):
            if item.get_closest_marker(kind) and not item.get_closest_marker("xdist_group"):
                item.add_marker(pytest.mark.xdist_group(kind))
