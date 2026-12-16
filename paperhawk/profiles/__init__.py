"""Profil-Engine: Schema, Lader, Vererbung, Erkennung und Auswertung."""

from paperhawk.profiles.registry import ProfileError, ProfileRegistry, parse_profile
from paperhawk.profiles.result import MetricResult, ProbeResult
from paperhawk.profiles.schema import Profile, ProfileSpec

__all__ = [
    "MetricResult",
    "ProbeResult",
    "Profile",
    "ProfileError",
    "ProfileRegistry",
    "ProfileSpec",
    "parse_profile",
]
