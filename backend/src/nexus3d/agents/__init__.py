"""Nexus3d agents (ADR 0025): servers that connect out to the console and answer a
fixed list of read operations. This package knows the protocol and the live links;
the Docker connector reads through it like through a socket proxy."""
