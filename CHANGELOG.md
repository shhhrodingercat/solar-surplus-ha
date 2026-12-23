# Changelog

## 0.8.2

- **Logo**: l'integrazione ha icona e logo propri (sole, auto e fulmine), anche per il tema scuro.
  Home Assistant li mostra dalla versione 2026.3; con versioni precedenti tutto funziona come prima,
  senza icona. I sorgenti SVG sono in `docs/brand`.

## 0.8.1

- **Corretto**: lo «stop non ripetuto» poteva bloccare gli stop per sempre se la wallbox non
  mandava più dati (22/12: in carica e fuori rete, nessun nuovo stop). Ora uno stop trattenuto si
  ripete comunque dopo 15 minuti, e mettere *Modo di controllo* su *Spento* manda sempre lo stop.
- Se la wallbox non risponde in LAN, per 5 minuti si usa solo il cloud invece di ritentare la
  connessione locale a ogni lettura.

## 0.8.0

- **Controllo in rete locale (LAN)**: in *Configura › Controllo in rete locale* metti IP e local key
  della wallbox (protocollo 3.5 per la dé). Letture e comandi passano direttamente in LAN con
  tinytuya: niente cloud, niente `501`, risposta in circa un secondo. I DP sono quelli del modello
  cloud (101 stato, 102 misure, 109 stato di debug, 140 avvio/stop, 142 riavvio, 150 corrente);
  il 141 (reset di fabbrica) non può essere scritto. Se la LAN non risponde si usa il cloud.

## 0.7.3

- **Corretto: stop ripetuti che facevano cadere la wallbox.** Quando la wallbox perde il collegamento
  lo shadow continua a dire «in carica»; con la gestione spenta (o una ricarica non autorizzata)
  l'integrazione mandava uno stop ogni 5 minuti, e ogni stop la raggiungeva appena tornava online
  per pochi secondi, facendola cadere di nuovo (19/12: stop alle 17:19:23, sparita dalla rete alle
  17:19:38). Ora, dopo uno stop, il successivo parte solo quando la wallbox ha mandato dati nuovi
  (ora di aggiornamento delle proprietà nel cloud); nel registro compare `stop_held` una volta.
- Quando Tuya rifiuta un comando, l'integrazione chiede al cloud se la wallbox è **online**. Se è
  offline il registro dice *Wallbox offline nel cloud Tuya (ultimo contatto …): il comando non può
  arrivare. Controlla il Wi-Fi della wallbox* al posto del `code 501`, e lo stop non viene ripetuto
  né seguito dal riavvio (non possono arrivare neanche quelli). Le letture dello shadow restano
  disponibili anche offline perché sono l'ultima copia nel cloud.
- Tolto il "riallineamento" della 0.7.1 (accendere e rispegnere `x_do_charge` prima dello stop):
  `x_do_charge` nello shadow non viene mai aggiornato dalla wallbox (resta al valore
  dell'installazione), quindi non dice se la ricarica è partita da sola. Lo stop torna a essere solo
  `x_do_charge: false`, come negli script AppDaemon, con un secondo tentativo e il riavvio come ripiego.

## 0.7.2

- I comandi alla wallbox partono esattamente come negli script AppDaemon `wallbox_write`:
  `cloudrequest(url, action="POST", post={"properties": {...}})`, poi il formato alternativo
  `[{"code": ..., "value": ...}]`. Prima `action` non era passato (tinytuya lo ricavava da solo,
  con la stessa richiesta HTTP), ora un test lo fissa.
- Ogni comando scrive nel log di Home Assistant la risposta completa di Tuya (con `tid`), come
  facevano gli script.

## 0.7.1

- **Corretto**: quando il cloud Tuya rifiutava lo stop (`code 501`, *request fail with unkown
  error*) la wallbox continuava a caricare e l'integrazione si limitava a riprovare ogni 5 minuti.
  Probabilmente succede quando la ricarica parte da sola alla connessione dell'auto: `x_do_charge` risulta già
  spento e Tuya rifiuta di spegnerlo di nuovo. Ora, dopo il primo rifiuto, se la wallbox carica con
  il comando spento lo si accende e lo si rispegne; altrimenti lo stop si ripete dopo 10 s
  (`wallbox.stop_retry_delay_s`). Se viene rifiutato ancora la
  wallbox si **riavvia** per interrompere la ricarica e, finito il riavvio, si controlla lo stato e
  si ripete lo stop se serve. Nel registro compare *Stop rifiutato da Tuya: wallbox riavviata*.
  Si disattiva con `wallbox.reboot_on_stop_failure: false`; tra due riavvii di emergenza passano
  almeno 30 minuti (`wallbox.stop_reboot_cooldown_min`).

## 0.7.0

- **Domani serve l'auto**: interruttore che segue la programmazione da solo e che puoi cambiare per il
  prossimo mattino (attributi `giorno` e `motivo`). La scelta vince su ferie, programmazione e
  telelavoro e vale solo per quel mattino.
- **Ferie**: interruttore *In ferie* e data *Rientro dalle ferie*. Fino al giorno prima del rientro
  la notte non si pianifica; il giorno del rientro le ferie si spengono da sole.
- **Batteria di sicurezza** (`night.safety_battery_pct`, 0 = disattivata): sotto questo livello la
  notte si carica anche quando l'auto non serve.
- **Ricalcolo dopo le 21:00**: se cambi una scelta che riguarda la notte (serve/non serve, ferie,
  giorni, orari, soglie della notte, *Salta la notte*) la pianificazione si rifà subito, finché la
  ricarica notturna non è partita.
- **Corretto**: se l'auto rientrava dopo le 21:00 la notte poteva saltare, perché era stata decisa
  sulla batteria letta prima della partenza. Ora la notte si rifà quando l'auto si collega e quando
  arriva una lettura nuova della batteria senza una notte in programma.
- Nuovo sensore binario **Scelta per domani decisiva** ed esempio di notifica serale con i pulsanti
  *Serve* / *Non serve*, inviata solo quando la risposta conta.

## 0.6.0

- Esempi di notifica: script unico `script.notifica` (gruppi `admin`/`user`, solo Android), gruppi di notifica e automazioni di smistamento degli eventi, con test.

## 0.5.1

- **Corretto**: con il microinverter «non disponibile» (di notte) l'integrazione non decideva nulla e
  la ricarica notturna sarebbe stata saltata. Ora, con il sole sotto l'orizzonte, la produzione non
  disponibile vale 0 W. Di giorno resta un problema segnalato.
- Nuovo sensore **Stato avvio solare**: spiega in una frase perché la ricarica solare parte o non parte
  (export sotto soglia, auto non collegata, già in carica, pausa...). Quando il motivo cambia, la frase
  compare anche nel registro (`solar_waiting`).
- README: spiegazione di perché le soglie vanno riportate al surplus reale rispetto ai vecchi template.

## 0.5.0

- **Config flow in linguaggio chiaro**: ogni campo ha un'etichetta che dice cosa selezionare
  («Seleziona il sensore che misura la potenza che IMMETTI in rete») e una spiegazione; ogni
  schermata spiega cosa si sta configurando e c'è una panoramica dei passi all'inizio.
- **Nuovo passo «Controlla le letture»**: mostra cosa leggono i sensori scelti e cosa significa
  («stai prelevando circa 350 W dalla rete»), per verificare schema, sensori e segni prima di
  continuare. Anche nelle opzioni.
- **Comandi manuali tra i controlli principali**: pulsanti *Avvia ricarica* e *Ferma ricarica*,
  *Modo di controllo* con tre voci (Automatico, Manuale, Spento) e *Corrente manuale* come cursore.
  L'interruttore *Gestione abilitata* è sostituito dal modo *Spento*.
- Un test della notte dipendeva dall'ora di esecuzione: ora l'ora è iniettabile.

## 0.4.0

- **Programmazione settimanale** della ricarica notturna: giorni in cui serve l'auto pronta e ora
  diversa per ogni giorno, con interruttori e orari tra le entità, un passo nel config flow e
  la sezione `night.days` / `night.day_ready_time` nel YAML. Di default da lunedì a venerdì.
- Il weekend non è più escluso a codice: lo decide la programmazione. Il calendario del telelavoro
  resta un'esclusione in più per il giorno dopo.
- Nuovi: sensore *Prossima auto pronta*, scheda *Settimana* nella dashboard. Rinominati: *Domani
  telelavoro* (prima «… o weekend») e *Ora predefinita auto pronta* (prima «Auto pronta alle»).
- Il registro spiega perché una notte non è stata pianificata.

## 0.3.0

- **Schemi di misura**: oltre al contatore non direzionale + produzione, ora si possono usare un
  contatore bidirezionale sulla linea di casa o al punto di consegna, produzione + consumo lordo, o due
  sensori separati per export e import. Gestiti anche dal replay.
- **Config flow guidato**: credenziali con spiegazioni, scelta dello schema, sensori dello schema,
  informazioni facoltative e domanda sull'impostazione immediata delle soglie. Ogni campo ha una
  descrizione. Le opzioni ripetono i passi di misura.
- Nuova entità: capacità della batteria dell'auto.
- README riscritto.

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
