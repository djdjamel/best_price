"""
Widget graphique matplotlib (thème sombre, rendu paresseux) affichant l'évolution
des prix nets réels par fournisseur, avec :
- ligne horizontale pointillée du dernier PPA (repère de marge)
- marqueur losange distinctif sur les achats incluant des bonus UG
- marqueur rouge `x` sur les lignes suspectes.
"""
from __future__ import annotations

from typing import Any

import matplotlib
matplotlib.use("QtAgg")
import matplotlib.dates as mdates
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from ui.theme import BG_CARD, BG_MAIN, BORDER, DANGER, INFO, TEXT_DIM, TEXT_MAIN, fmt_price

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
    """Courbe d'évolution des prix nets réels par fournisseur avec repère PPA et marqueurs UG / suspects."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._history: list[dict[str, Any]] = []
        self._title: str = ""
        self._last_ppa: float = 0.0
        self._dirty: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)

        self._fig = Figure(figsize=(6, 3.2), dpi=100, facecolor=BG_CARD)
        self._canvas = FigureCanvas(self._fig)
        layout.addWidget(self._canvas)
        self._draw_empty()

    def set_history(self, history_rows: list[dict[str, Any]], title: str = "", last_ppa: float = 0.0) -> None:
        self._history = list(history_rows)
        self._title = title
        self._last_ppa = float(last_ppa or 0.0)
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
        """Force le rendu (contrôle de performance / selftest)."""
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
        ug_points_x: list[Any] = []
        ug_points_y: list[float] = []

        for r in self._history:
            if not r.get("DATE_DOC"):
                continue
            if r.get("SUSPECT"):
                suspects.append(r)
            else:
                by_tiers.setdefault(r["NOM_TIERS"], []).append(r)
                if float(r.get("QTE_UG") or 0.0) > 0.0:
                    ug_points_x.append(r["DATE_DOC"])
                    ug_points_y.append(float(r["PRIX_EFFECTIF"]))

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
                markersize=4.2,
                linewidth=1.7,
                color=color,
                label=nom,
            )

        if ug_points_x:
            ax.scatter(
                ug_points_x,
                ug_points_y,
                marker="D",
                s=46,
                facecolors="none",
                edgecolors="#ffffff",
                linewidths=1.3,
                zorder=4,
                label=f"Achat avec UG ({len(ug_points_x)})",
            )

        ppa_ref = self._last_ppa
        if ppa_ref <= 0.0:
            ppas = [float(r.get("PPA") or 0.0) for r in self._history if float(r.get("PPA") or 0.0) > 0.0]
            ppa_ref = ppas[0] if ppas else 0.0
        if ppa_ref > 0.0:
            ax.axhline(
                ppa_ref,
                linestyle="--",
                linewidth=1.2,
                color=INFO,
                alpha=0.85,
                label=f"Dernier PPA ({fmt_price(ppa_ref, with_unit=True)})",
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
            f"Évolution du prix net réel — {self._title}" if self._title else "Évolution du prix net réel",
            color=TEXT_MAIN,
            fontsize=10,
            fontweight="bold",
            pad=8,
        )
        ax.set_ylabel("Prix net réel (DA)", color=TEXT_DIM, fontsize=9)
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
