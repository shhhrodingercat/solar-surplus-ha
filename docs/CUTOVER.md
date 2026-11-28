# Dal sistema attuale a Solar Surplus

## Prima di tutto

1. **Ruota le credenziali Tuya** (Access Secret): quelle vecchie sono comparse in chiaro e vanno
   considerate compromesse. Usa le nuove nel config flow. Non serve nessun file di configurazione.
2. Installa l'integrazione e lasciala in **dry-run** (è lo stato iniziale).

## Durante il dry-run

L'integrazione legge il cloud Tuya per conto suo (le letture raddoppiano per qualche giorno),
decide sullo stato reale e scrive nel log cosa farebbe, con la dicitura `[DRY-RUN]`. Il sistema
attuale continua a governare la ricarica.

Cosa guardare nella dashboard:

- il **registro** e la carta delle ultime decisioni: quando avrebbe avviato, alzato la corrente,
  fermato, confrontato con quello che è successo davvero;
- *Decisione allineata alla wallbox*: acceso se la modalità del controllore e la ricarica reale
  concordano (differenze brevi dopo un comando sono normali);
- *Problema*: sorgenti non disponibili o cloud non raggiungibile.

Le soglie si ritoccano dalla scheda *Soglie*; con `tools/replay.py` le provi prima sui dati storici.

## Passaggio ad Attivo

Due controllori attivi insieme si ostacolano. Prima di spegnere il dry-run:

**Da disattivare**

- automazioni: `[Wallbox] Event Router`, `Timer stop solare`, `Start notturno`,
  `Pianificazione notturna`, `Aggiorna flag telelavoro domani`;
- automazioni legacy: `[Energia] Power Up - Avvio`, `[Energia] Power Up - Fine`;
- statistiche: `Reset statistiche sessione` e `Accumulo statistiche sessione`
  (sostituite dai sensori di sessione);
- AppDaemon: l'app **wallbox_write** in `apps.yaml` (è quella che invia i comandi).

**Da lasciare, per ora**

- l'app **wallbox_read**: i sensori `sensor.wallbox_potenza`, `export_rete` e `prelievo_rete`
  alimentano ancora `[Elettrodomestici] Gestione automatica solare` e la notifica persistente.
  Si spegne con la fase 2;
- `[Elettrodomestici] Gestione automatica solare`.

Poi: **spegni l'interruttore Dry-run**. Se la wallbox sta già caricando, la sessione viene adottata
come solare. Per tornare indietro: riaccendi il dry-run e riattiva le automazioni e l'app
wallbox_write.

## Dopo

Quando va bene, gli script `[Wallbox] ...` e le entità legacy (`input_select.modalita_wallbox`,
`input_boolean.wallbox_*`, gli `input_number` delle soglie) si possono eliminare.
