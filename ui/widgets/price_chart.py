"""
Widget graphique matplotlib (thème sombre, rendu paresseux) affichant l'évolution
des prix effectifs par fournisseur pour un produit donné.
"""
from __future__ import annotations

from typing import Any

import matplotlib
matplotlib.use("QtAgg")
import matplotlib.dates as mdates
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from ui.theme import BG_CARD, BG_MAIN, BORDER, DANGER, TEXT_DIM, TEXT_MAIN

_PALETTE = [
    "#7c6af7",
    "#6bcb77",
    "#f7c76a",
    "#4cc9f0",
    "#f77f6a",
    "#e06c9f",
    "#a0e8af",
    "#ffd166",
]


class PriceChartWidget(QWidget):
    """Courbe d'évolution des prix effectifs par fournisseur avec marqueurs pour les lignes suspectes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._history: list[dict[str, Any]] = []
        self._title: str = ""
        self._dirty: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)

        self._fig = Figure(figsize=(6, 3.2), dpi=100, facecolor=BG_CARD)
        self._canvas = FigureCanvas(self._fig)
        layout.addWidget(self._canvas)
        self._draw_empty()

    def set_history(self, history_rows: list[dict[str, Any]], title: str = "") -> None:
        self._history = list(history_rows)
        self._title = title
        self._dirty = True
        if self.isVisible():
            self._render()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._dirty:
            self._render()

    def _draw_empty(self, msg: str = "Aucune donnée d'achat à tracer") -> None:
        self._fig.clear()
        ax = self._fig.add_subplot(111, facecolor=BG_MAIN)
        ax.text(0.5, 0.5, msg, ha="center", va="center", color=TEXT_DIM, fontsize=10, transform=ax.transAxes)
        ax.set_xticks([])
        ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_color(BORDER)
        self._canvas.draw_idle()

    def render_now(self) -> None:
        """Force le rendu (utile pour le contrôle de performance / selftest)."""
        self._render()

    def _render(self) -> None:
        self._dirty = False
        if not self._history:
            self._draw_empty()
            return

        self._fig.clear()
        ax = self._fig.add_subplot(111, facecolor=BG_MAIN)

        by_tiers: dict[str, list[dict[str, Any]]] = {}
        suspects: list[dict[str, Any]] = []
        for r in self._history:
            if not r.get("DATE_DOC"):
                continue
            if r.get("SUSPECT"):
                suspects.append(r)
            else:
                by_tiers.setdefault(r["NOM_TIERS"], []).append(r)

        if not by_tiers and not suspects:
            self._draw_empty()
            return

        for idx, (nom, rows) in enumerate(sorted(by_tiers.items())):
            rows_sorted = sorted(rows, key=lambda x: x["DATE_DOC"])
            dates = [x["DATE_DOC"] for x in rows_sorted]
            prices = [x["PRIX_EFFECTIF"] for x in rows_sorted]
            color = _PALETTE[idx % len(_PALETTE)]
            ax.plot(
                dates,
                prices,
                marker="o",
                markersize=4.5,
                linewidth=1.7,
                color=color,
                label=nom,
            )

        if suspects:
            ax.scatter(
                [x["DATE_DOC"] for x in suspects],
                [x["PRIX_EFFECTIF"] for x in suspects],
                marker="x",
                s=55,
                linewidths=2.0,
                color=DANGER,
                zorder=5,
                label=f"Prix suspect ({len(suspects)})",
            )

        ax.set_title(
            f"Évolution des prix effectifs — {self._title}" if self._title else "Évolution des prix effectifs",
            color=TEXT_MAIN,
            fontsize=10,
            fontweight="bold",
            pad=8,
        )
        ax.set_ylabel("Prix effectif (DA)", color=TEXT_DIM, fontsize=9)
        ax.tick_params(colors=TEXT_DIM, labelsize=8.5)
        ax.grid(True, linestyle="--", linewidth=0.5, alpha=0.35, color=TEXT_DIM)
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%m/%Y"))
        for sp in ax.spines.values():
            sp.set_color(BORDER)

        if len(by_tiers) + (1 if suspects else 0) > 0:
            leg = ax.legend(loc="best", frameon=True, facecolor=BG_CARD, edgecolor=BORDER, fontsize=8)
            for txt in leg.get_texts():
                txt.set_color(TEXT_MAIN)

        self._fig.subplots_adjust(left=0.10, right=0.97, top=0.88, bottom=0.14)
        self._canvas.draw_idle()
