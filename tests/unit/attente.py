"""Attendre un état, jamais une durée fixe : celle-ci suffit sur un ordinateur rapide,
puis échoue au hasard sur une machine lente (GitHub, 2026-12-28)."""

import time

from PyQt5.QtTest import QTest


def attendre_que(condition, limite_ms=5000) -> bool:
    """Fait tourner Qt jusqu'à ce que `condition()` soit vraie ; False à la limite."""
    fin = time.monotonic() + limite_ms / 1000
    while not condition():
        if time.monotonic() > fin:
            return False
        QTest.qWait(5)
    return True
