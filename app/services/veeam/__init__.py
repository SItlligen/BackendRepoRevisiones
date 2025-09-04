# app/services/veeam/__init__.py
from .base import BaseVeeamClient
from .sessions import SessionsMixin
from .jobs import JobsMixin
from .aggregates import AggregatesMixin
from .inventory import InventoryMixin

class VeeamClient(InventoryMixin, AggregatesMixin, JobsMixin, SessionsMixin, BaseVeeamClient):
    pass
