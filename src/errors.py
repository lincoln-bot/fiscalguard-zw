"""Exceptions shared by invoice extraction and the UI."""


class InvalidDocument(ValueError):
    """An upload that cannot be rendered for either extraction mode."""
