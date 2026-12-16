"""Poller: fragt alle Drucker zyklisch und parallel ab und speichert Stand + Verlauf."""

from paperhawk.poller.service import Poller, summarize

__all__ = ["Poller", "summarize"]
