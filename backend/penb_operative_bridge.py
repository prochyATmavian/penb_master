"""Simultaneous, conservative coupling of an operative-temperature detail."""
from dataclasses import dataclass

import numpy as np
from pydantic import Field

from .models import Model
from .penb_normative import Basis


class Link(Model):
    id: str = Field(min_length=1, max_length=100)
    zone_a: str
    zone_b: str | None
    incremental_conductance_w_k: float = Field(ge=-1e8, le=1e8)
    source_basis: Basis


def validate_links(links, zone_index, method):
    if not links:
        return
    if method != 'simultaneous_research':
        raise ValueError('Vazba operativních teplot je dostupná pouze v současném fyzikálním řešiči zón.')
    if len({link.id for link in links}) != len(links):
        raise ValueError('ID vazeb operativních teplot musí být jedinečná.')
    for link in links:
        if (link.zone_a not in zone_index or link.zone_a == link.zone_b
                or (link.zone_b is not None and link.zone_b not in zone_index)):
            raise ValueError('Vazba operativních teplot potřebuje různé existující zóny nebo venkovní okraj.')


@dataclass
class Operator:
    weights: np.ndarray
    conductance: np.ndarray
    exterior: np.ndarray
    zone_a: np.ndarray
    zone_b: np.ndarray
    outdoor_forcing_per_k: np.ndarray

    def flows(self, temperatures, outdoor_c):
        """Signed watts from zone_a toward zone_b or outdoors."""
        return self.conductance * (self.weights @ temperatures - self.exterior*outdoor_c)

    def zone_losses(self, flow, zone_count):
        exterior = np.bincount(self.zone_a[self.exterior], weights=flow[self.exterior], minlength=zone_count)
        internal = np.bincount(self.zone_a[~self.exterior], weights=flow[~self.exterior], minlength=zone_count)
        internal -= np.bincount(self.zone_b[~self.exterior], weights=flow[~self.exterior], minlength=zone_count)
        return internal, exterior


def assemble(base, operative, zone_index, links, closed_window_changes):
    a = np.array([zone_index[link.zone_a] for link in links])
    b = np.array([zone_index[link.zone_b] if link.zone_b is not None else -1 for link in links])
    exterior = b == -1
    weights = operative[a].copy()
    weights[~exterior] -= operative[b[~exterior]]
    g = np.array([link.incremental_conductance_w_k for link in links])
    adjustment = weights.T @ (g[:, None]*weights)
    if (g < 0).any():
        # An incremental coefficient can be negative. The resulting physical
        # conduction must remain passive without help from storage or HVAC.
        minimum = base + adjustment
        for first, last, delta in closed_window_changes:
            minimum[first, first] += delta
            minimum[last, last] += delta
            minimum[first, last] -= delta
            minimum[last, first] -= delta
        tolerance = 64*np.finfo(float).eps*len(minimum)*max(1., np.linalg.norm(minimum, ord=np.inf))
        if np.linalg.eigvalsh(minimum)[0] < -tolerance:
            raise ValueError('Záporný přírůstek ruší pasivitu fyzického prostupu. Ověřte odečtené cesty detailu.')
    base += adjustment
    return Operator(weights, g, exterior, a, b, g[exterior] @ weights[exterior])
