"""Stima del surplus a partire dalle misure disponibili, per diversi schemi d'impianto.

Si ragiona su due grandezze:

* **linea casa (A)**: il flusso netto della casa e dell'impianto fotovoltaico, senza la
  wallbox; positivo = si esporta. Il surplus lordo è questo valore (mai negativo);
* **punto di consegna**: il flusso verso la rete con anche la wallbox. L'export è la sua parte
  positiva, l'import quella negativa.

Profili (`estimator.profile`):

``net_abs``
    Produzione + contatore sulla linea casa **non direzionale**
    (riporta r = |consumo - produzione|). La wallbox è su una linea separata.
    Il segno si stima: produzione quasi nulla → import; r <= P - consumo minimo → export;
    altrimenti import. Punto cieco: un carico tra P e 2P - consumo minimo viene letto
    come export.
``house_signed``
    Contatore **con segno** sulla linea casa (la wallbox è su un'altra linea).
``grid_signed``
    Contatore **con segno** al punto di consegna: comprende la wallbox.
``load_gross``
    Produzione + **consumo lordo** della casa (per default senza la wallbox).
``export_import``
    Due sensori separati, export e import al punto di consegna (comprendono la wallbox).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from .config import EstimatorConfig


class Profile(StrEnum):
    NET_ABS = "net_abs"
    HOUSE_SIGNED = "house_signed"
    GRID_SIGNED = "grid_signed"
    LOAD_GROSS = "load_gross"
    EXPORT_IMPORT = "export_import"


@dataclass(frozen=True)
class Estimate:
    house_load_w: float
    """Consumo stimato della linea casa (W)."""
    line_a_net_w: float
    """Flusso netto sulla linea casa, senza wallbox: positivo = si esporta (W)."""
    gross_surplus_w: float
    """Surplus disponibile prima di qualunque carico controllato (W, mai negativo)."""
    export_w: float
    """Export al punto di consegna, con la wallbox (W)."""
    import_w: float
    """Import al punto di consegna, con la wallbox (W)."""
    sign: str
    """'night', 'export' o 'import' (profilo net_abs: ramo usato per stimare il segno);
    'measured' per i profili con segno noto."""

    @property
    def ambiguous(self) -> bool:
        """Vero quando la lettura è compatibile anche con l'ipotesi opposta."""
        return self.sign == "export"


def estimate(
    production_w: float = 0.0,
    meter_w: float = 0.0,
    wallbox_w: float = 0.0,
    cfg: EstimatorConfig | None = None,
    *,
    export_w: float = 0.0,
    import_w: float = 0.0,
) -> Estimate:
    cfg = cfg or EstimatorConfig()
    profile = Profile(cfg.profile)
    p = max(production_w, 0.0)
    w = max(wallbox_w, 0.0)
    sign = "measured"

    if profile is Profile.NET_ABS:
        r = abs(meter_w)
        if p <= cfg.min_production_w:
            load, sign = r, "night"
        elif r <= p - cfg.min_load_w:
            load, sign = p - r, "export"
        else:
            load, sign = p + r, "import"
        net_a = p - load
        net_zero = net_a - w
    elif profile is Profile.HOUSE_SIGNED:
        net_a = _export_positive(meter_w, cfg)
        net_zero = net_a - w
    elif profile is Profile.GRID_SIGNED:
        net_zero = _export_positive(meter_w, cfg)
        net_a = net_zero + w
    elif profile is Profile.LOAD_GROSS:
        load = max(meter_w, 0.0)
        if cfg.consumption_includes_wallbox:
            net_zero = p - load
            net_a = net_zero + w
        else:
            net_a = p - load
            net_zero = net_a - w
    else:  # EXPORT_IMPORT
        net_zero = max(export_w, 0.0) - max(import_w, 0.0)
        net_a = net_zero + w

    if profile is not Profile.NET_ABS:
        load = max(p - net_a, 0.0)
    return Estimate(
        house_load_w=load,
        line_a_net_w=net_a,
        gross_surplus_w=max(net_a, 0.0),
        export_w=max(net_zero, 0.0),
        import_w=max(-net_zero, 0.0),
        sign=sign,
    )


def _export_positive(reading_w: float, cfg: EstimatorConfig) -> float:
    """Porta la lettura di un contatore con segno a: positivo = export."""
    return reading_w if cfg.invert_sign else -reading_w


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
