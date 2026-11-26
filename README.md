# Solar Surplus

**Ricarica dell'auto e degli elettrodomestici con il surplus solare, per Home Assistant.**

## Stato

Sviluppo iniziale — fase 0 (0.1.0): core puro e replay sui dati storici. L'integrazione per
Home Assistant (driver Tuya, entità, dry-run, dashboard) arriva nelle fasi successive.

## Cosa c'è già

- **Core puro** in `custom_components/solar_surplus/core`, senza dipendenze da Home Assistant:
  stima del surplus con un contatore non direzionale, macchina a stati della ricarica
  (solare con timer di isteresi, notte, manuale), pianificazione della ricarica notturna.
- **Replay** (`tools/replay.py`): riesegue la logica sulla cronologia esportata da Home Assistant,
  con soglie diverse, per tararle senza aspettare il sole.

## Replay

Esporta dalla cronologia di Home Assistant i sensori di produzione, contatore e, se vuoi il
confronto, la potenza della wallbox (CSV con colonne `entity_id`, `state`, `last_changed`) e
mettili in `data/`.

```bash
python tools/replay.py data/*.csv --config examples/config.replay.yaml
python tools/replay.py data/*.csv --set solar.start_export_w=500
python tools/replay.py data/*.csv --sweep solar.start_export_w=200,300,500,800
python tools/replay.py data/giorno.csv --timeline out/giorno.csv
```

Servono solo Python 3.12 e, per leggere il file di configurazione, PyYAML. Ogni CSV è
simulato come una giornata a sé: l'auto parte scollegata e senza sessioni in corso.
Il file di configurazione contiene anche l'orario di alba e tramonto e le finestre in cui l'auto è collegata.

## Sviluppo

```bash
pip install -e ".[dev]"
pytest
ruff check .
```

I workflow GitHub (Hassfest e validazione HACS) partono solo a mano.

## Requisiti

- Home Assistant 2025.1.0 o successivo (per le fasi successive)
- Python 3.12 per gli strumenti da riga di comando

## Licenza

MIT
