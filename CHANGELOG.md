# Changelog

## 0.2.1

- Il file YAML è facoltativo: le sorgenti si scelgono nel config flow (secondo passo, con selettori
  di entità) e cambiano dalle opzioni; senza file valgono i valori predefiniti. Se il file esiste,
  ha la precedenza.

## 0.2.0 — fase 1

- Integrazione per Home Assistant: config flow (credenziali Tuya e file YAML), driver Tuya cloud
  basato su `tinytuya`, manager con salvataggio dello stato, polling adattivo e log.
- Entità: sensori di stato e di stima, timer, energia di sessione, soglie (`number`), orario
  «auto pronta», interruttori (dry-run, gestione, salto della notte, reboot), modo di controllo,
  pulsanti.
- Dry-run (stato iniziale), blocco della ricarica non autorizzata, rilevamento di un avvio non
  riuscito, ripristino della sessione dopo un riavvio.
- Pianificazione notturna con controllo del calendario telelavoro.
- `examples/`: configurazione YAML e dashboard Lovelace. `docs/CUTOVER.md`: passaggio ad Attivo.
- Test dell'integrazione con Home Assistant 2025.1.4.

## 0.1.0 — fase 0

- Core puro (nessuna dipendenza da Home Assistant): stima del surplus con contatore non
  direzionale, macchina a stati della ricarica (solare, notte, manuale), pianificazione notturna.
- `tools/replay.py`: replay della logica sui CSV della cronologia di Home Assistant, con
  `--set` e `--sweep` per tarare le soglie.
- Struttura HACS: manifest, `hacs.json`, workflow manuali Hassfest e validazione HACS.
