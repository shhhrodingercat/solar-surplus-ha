"""Stima del surplus a partire dalle misure disponibili.

Topologia (impianto reale):

* dal punto di consegna partono la linea A (casa + microinverter, con il
  contatore ``contatore_potenza``) e la linea B (solo wallbox);
* il contatore è non direzionale: riporta r = |consumo_A - produzione|.

Con r e la produzione P ci sono due consumi compatibili: P - r (si esporta) e
P + r (si importa). Si sceglie così:

* produzione quasi nulla: il flusso è sicuramente in import, consumo = r;
* se P - r è almeno il consumo minimo plausibile della casa: export;
* altrimenti: import (con export il consumo sarebbe sotto il minimo).

Punto cieco: un carico tra P e 2P - consumo_minimo viene letto come export.
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import EstimatorConfig


@dataclass(frozen=True)
class Estimate:
    house_load_w: float
    """Consumo stimato della linea A (W)."""
    line_a_net_w: float
    """Flusso netto sulla linea A: positivo = si esporta (W)."""
    gross_surplus_w: float
    """Surplus disponibile prima di qualunque carico controllato (W, mai negativo)."""
    export_w: float
    """Export al punto di consegna dopo la wallbox (W)."""
    import_w: float
    """Import al punto di consegna con la wallbox (W)."""
    sign: str
    """'night', 'export' o 'import': ramo usato per stimare il segno."""

    @property
    def ambiguous(self) -> bool:
        """Vero quando la lettura è compatibile anche con l'ipotesi opposta."""
        return self.sign == "export"


def estimate(
    production_w: float,
    net_meter_w: float,
    wallbox_w: float,
    cfg: EstimatorConfig | None = None,
) -> Estimate:
    cfg = cfg or EstimatorConfig()
    p = max(production_w, 0.0)
    r = abs(net_meter_w)
    w = max(wallbox_w, 0.0)

    if p <= cfg.min_production_w:
        load, sign = r, "night"
    elif r <= p - cfg.min_load_w:
        load, sign = p - r, "export"
    else:
        load, sign = p + r, "import"

    net_a = p - load
    net_zero = net_a - w
    return Estimate(
        house_load_w=load,
        line_a_net_w=net_a,
        gross_surplus_w=max(net_a, 0.0),
        export_w=max(net_zero, 0.0),
        import_w=max(-net_zero, 0.0),
        sign=sign,
    )


def legacy_estimate(
    production_w: float, net_meter_w: float, wallbox_w: float
) -> tuple[float, float]:
    """Riproduce i vecchi template ``export_rete`` e ``prelievo_rete``.

    Serve solo per il confronto: i template trattano il contatore come consumo
    lordo di casa. Restituisce (export, import) in W.
    """
    p = max(production_w, 0.0)
    r = abs(net_meter_w)
    w = max(wallbox_w, 0.0)
    return max(p - r - w, 0.0), max(r + w - p, 0.0)
