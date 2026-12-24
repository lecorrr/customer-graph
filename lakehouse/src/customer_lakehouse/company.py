"""What the tables have to know about the company they are built for."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Company:
    # Addresses under it belong to colleagues, all others to customers.
    own_domain: str
    # SharePoint sites that hold one folder for each customer.
    customer_sites: tuple[str, ...]
