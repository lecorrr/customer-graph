"""The five systems Larkmoor works with and its identity provider, served by one process."""

from larkmoor.apis.app import create_app
from larkmoor.apis.office import Office

__all__ = ["Office", "create_app"]
