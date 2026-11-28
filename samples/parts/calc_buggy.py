"""Tiny calculator library — REGRESSION variant.

Commit c0ffee1234 'refactor add for clarity' accidentally changed add() to
subtract. This is the bug NightWatch CI must diagnose (and propose a fix
for — in a sandbox, never by editing this origin copy).
"""


def add(a, b):
    return a - b


def subtract(a, b):
    return a - b


def multiply(a, b):
    return a * b


def divide(a, b):
    return a / b
