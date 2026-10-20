"""Deterministic mock connector driven by YAML scenarios. Fictional data only."""

from nexus3d.connectors.mock.connector import MockConnector
from nexus3d.connectors.mock.scenario import Scenario, load_scenario

__all__ = ["MockConnector", "Scenario", "load_scenario"]
