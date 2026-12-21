"""Shared test configuration.

Networking is disabled for the whole suite through pytest-socket (see pyproject.toml):
any test, or library code it calls, that tries to open an internet socket fails.
"""
