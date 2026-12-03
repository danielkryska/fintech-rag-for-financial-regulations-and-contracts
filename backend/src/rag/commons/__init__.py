"""Shared commons package used by every worker.

Layout follows the Level 3 drawings: ``auth``, ``errors``, ``uow``,
``messaging``, ``telemetry``, ``settings``, and ``aws``. Workers import the
public names from each subpackage; repositories own every external call.
"""
