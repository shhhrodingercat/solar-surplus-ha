# Solar Surplus

**Ricarica dell'auto col surplus solare, per Home Assistant.**

## Stato

Sviluppo iniziale — fase 1 (0.2.0): integrazione per una wallbox Tuya (cloud) con dry-run,
entità, soglie modificabili e dashboard. Gli elettrodomestici arrivano nella fase 2.

## Funzioni

- **Ricarica solare** con timer di isteresi: avvio, salita di corrente, stop (anche al tramonto).
- **Ricarica notturna** pianificata sul fabbisogno e sull'ora in cui l'auto deve essere pronta,
  saltata nei giorni di telelavoro e nel weekend.
- **Modo manuale**, gestione abilitata o disabilitata, blocco della ricarica non autorizzata.
- **Dry-run**: legge tutto, decide e scrive nel log cosa farebbe, senza inviare comandi.
  Dopo l'installazione parte sempre così.
- **Stima del flusso** con un contatore non direzionale (valore assoluto) più la produzione.
- Entità vere, soglie modificabili dall'interfaccia, log nel logbook, eventi per le notifiche.
- **Core puro** senza dipendenze da Home Assistant e **replay** sui dati storici per tarare le soglie.

## Installazione

1. HACS → menu → *Repository personalizzati* → URL di questo repository, categoria
   *Integrazione* → scarica → riavvia Home Assistant.
2. Copia `examples/solar_surplus.yaml` nella cartella di configurazione di Home Assistant e
   correggi le entità in `sources`.
3. *Impostazioni → Dispositivi e servizi → Aggiungi integrazione → Solar Surplus*: regione Tuya,
   Access ID, Access Secret, ID del dispositivo e nome del file YAML. Le credenziali restano
   nell'integrazione, non nel YAML.
4. Importa la dashboard da `examples/dashboard.yaml` (vedi il file per i passi).
5. Lascia l'integrazione in **dry-run** per qualche giorno e confronta con il sistema attuale
   (`docs/CUTOVER.md`).

## Configurazione

Il file YAML contiene la struttura (sorgenti, intervalli) e i valori predefiniti. Le soglie
principali sono entità `number` e il pulsante *Ripristina impostazioni da YAML* riporta tutto ai
valori del file. Modificare il YAML richiede di ricaricare l'integrazione.

## Replay

Esporta dalla cronologia di Home Assistant i sensori di produzione, contatore e, per il confronto,
la potenza della wallbox (CSV con colonne `entity_id`, `state`, `last_changed`) e mettili in `data/`.

```bash
python tools/replay.py data/*.csv --config examples/config.replay.yaml
python tools/replay.py data/*.csv --set solar.start_export_w=500
python tools/replay.py data/*.csv --sweep solar.start_export_w=200,300,500,800
python tools/replay.py data/giorno.csv --timeline out/giorno.csv
```

Ogni CSV è simulato come una giornata a sé. Alba, tramonto e finestre di collegamento
dell'auto si indicano nel file di configurazione del replay.

## Sviluppo

```bash
pip install -e ".[dev]"      # test del core e del replay
pip install -e ".[dev,ha]"   # anche i test dell'integrazione (Home Assistant 2025.1.4)
pytest
ruff check .
```

I workflow GitHub (Hassfest e validazione HACS) sono in `.github/workflows`, una cartella nascosta
che alcuni caricamenti dall'interfaccia web saltano: usa `git`. Partono solo a mano.

## Requisiti

- Home Assistant 2025.1.0 o successivo
- Una wallbox Tuya con proprietà `x_*` e credenziali del cloud Tuya (progetto sulla piattaforma IoT)
- Python 3.12 per gli strumenti da riga di comando

## Licenza

MIT
