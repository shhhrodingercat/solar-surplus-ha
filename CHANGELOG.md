# Changelog

## 0.1.0 — fase 0

- Core puro (nessuna dipendenza da Home Assistant): stima del surplus con contatore non
  direzionale, macchina a stati della ricarica (solare, notte, manuale), pianificazione notturna.
- `tools/replay.py`: replay della logica sui CSV della cronologia di Home Assistant, con
  `--set` e `--sweep` per tarare le soglie.
- Struttura HACS: manifest, `hacs.json`, workflow manuali Hassfest e validazione HACS.
