# Solar Surplus — design

Versione consolidata, aggiornata alla fase 1. Sostituisce il documento di design
precedente, che aveva accumulato sezioni con precedenze.

## 1. Obiettivo e perimetro

Un'integrazione personale per Home Assistant che raggruppa in un solo posto la logica di
ricarica dell'auto (wallbox Tuya) e dell'avvio degli elettrodomestici col surplus solare,
oggi sparsa tra circa quindici script e automazioni YAML e due app AppDaemon. Non sostituisce
repository esistenti e non è pensata per l'elenco ufficiale di HACS, ma ne segue la struttura
per poterla installare come repository personalizzato.

**Dentro:** core puro con replay, driver Tuya, profilo di misura del proprio impianto, una
wallbox, elettrodomestici in numero libero, regole a finestra, ricarica notturna, dry-run, log,
entità, configurazione in YAML, dashboard Lovelace.
**Fuori:** pannello JavaScript, profili di misura alternativi, più impianti, driver generico
via entità, batterie, taratura automatica delle soglie (ipotesi futura).

## 2. Impianto e misure

Dal contatore del fornitore partono la linea A (casa e microinverter, con il misuratore
`contatore_potenza`) e la linea B (solo wallbox). Il misuratore è non direzionale: riporta
r = |consumo − produzione|, quindi il segno va stimato.

Con produzione P e lettura r:

- P sotto 30 W: si importa, consumo = r;
- r ≤ P − 90 W: si esporta, consumo = P − r;
- altrimenti si importa, consumo = P + r.

I 90 W sono il consumo base notturno della casa. Il surplus lordo è P − consumo, e
l'export/import al punto di consegna si ottengono sottraendo la potenza della wallbox.

**Punto cieco:** un carico che porta il consumo sopra la produzione ma sotto il doppio viene
letto come export. L'errore dura quanto il carico, di solito minuti, e il timer di isteresi
lo assorbe.

I vecchi template `export_rete` e `prelievo_rete` trattavano il contatore come consumo lordo:
di giorno `export_rete` rifletteva il consumo di casa e non l'export. Le soglie attuali
(300 W e 800 W) sono state tarate sul segnale sbagliato e vanno ritarate in dry-run.

### Schemi di misura

Il profilo (`estimator.profile`) decide come si ricava il surplus: `net_abs` (contatore non
direzionale + produzione, stima del segno), `house_signed`, `grid_signed`, `load_gross`,
`export_import`. Tutti producono lo stesso risultato: surplus lordo, export e import al punto di
consegna. Si sceglie nel config flow e si può cambiare dalle opzioni.

## 3. Logica solare

- **Avvio** (da idle): auto collegata e ferma, sole sopra l'orizzonte, export sopra 300 W,
  eventuale produzione residua prevista sopra la soglia.
- **Gestione**: export oltre 1200 W → 7 A; import sotto 800 W → 6 A e timer annullato;
  altrimenti parte il timer di stop (60 min) e, allo scadere, la sessione si ferma se la
  condizione è ancora sfavorevole. Stop immediato al tramonto.
- **Idle**: una ricarica non autorizzata (l'auto parte da sola) viene fermata.
- **Disabilitata, manuale, scollegata**: stop, nessun automatismo, stop.

## 4. Ricarica notturna

La ricarica segue una **programmazione settimanale**: i giorni in cui serve l'auto pronta (default
lunedì–venerdì) e un'ora per ciascuno (default 07:30). Alle 20:00 si legge il calendario del
telelavoro; alle 21:00, se la prossima mattina utile è in programma e non è di telelavoro e la batteria è
sotto il minimo, si calcola la durata dal fabbisogno (capacità, tensione, fasi e corrente sono parametri) e si sottrae
all'ora in cui l'auto deve essere pronta, con un margine. Un avvio già passato viene portato a
«adesso». La ricarica si ferma quando la batteria raggiunge il minimo.

## 5. Fasi

0. **Core puro e replay** (fatta).
1. **Integrazione** (fatta, 0.2.0): driver Tuya, config flow minimale, entità, solare, notte, regole a
   finestra, dry-run, log, dashboard.
2. **Elettrodomestici e allocatore:** auto prima, elettrodomestici dopo, friggitrice subito,
   FIFO con soglie a gradini e partenza forzata ai limiti di attesa.
3. **Estensioni** solo se servono.

## 6. Configurazione, dry-run e interfaccia

- Il **file YAML** contiene la struttura (dispositivi, priorità, azioni, sorgenti) e i valori
  predefiniti. Le **soglie** sono entità modificabili (number, time, switch, select) con valore
  persistente e un pulsante di ripristino dal YAML.
- **Dry-run** globale e per dispositivo: legge tutto, decide, registra cosa farebbe senza
  inviare comandi, e confronta con il sistema attuale. Dopo l'installazione parte sempre così.
  Il passaggio ad «Attivo» richiede conferma e che le automazioni del vecchio sistema siano spente.
- **Dashboard Lovelace** nel menu laterale, con sole carte standard: stato, auto, elettrodomestici,
  soglie, dry-run, log.
- **Log:** ogni decisione nel logbook di Home Assistant, con la dicitura DRY-RUN o ESEGUITO.

## 7. Repository e HACS

Stessa radice dei repository già pubblicati (`custom_components`, `tests`, `hacs.json`,
`pyproject.toml`, `pytest.ini`, licenza MIT, README). I workflow sono solo quelli richiesti da
HACS (Hassfest e validazione HACS) e partono a mano. Aggiunte specifiche: `examples/`, `tools/`,
`docs/` e `CHANGELOG`. Installazione da HACS come repository personalizzato.

## 8. Cosa si elimina e cosa si corregge

Eliminati: Power Up e blocco `[Energia]`, AppDaemon, entità legacy, flag `*_avvio_automatico`,
pseudo-lock con `is_state` sugli script, codice disabilitato, credenziali nel codice.
Corretti: doppio scrittore di `wallbox_attiva`, reset delle statistiche, stima dell'export,
statistiche di sessione (la quota solare ignorava i consumi di casa), timer di stop senza
ricontrollo, finestre cieche dell'Event Router, notify verso destinatari diversi, parametri fissi
(batteria 40 kWh, 230 V, monofase).

## 9. Punti aperti

1. Capacità reale della batteria e conferma dell'impianto monofase (default 40 kWh, 230 V).
2. Attese massime e ore limite degli elettrodomestici (default proposti: lavastoviglie 5 h e
   asciugatrice 4 h, limite alle 18:00).
3. Taratura delle soglie sui dati: si fa con `tools/replay.py` e poi in dry-run.
4. Rotazione delle credenziali Tuya, da considerare compromesse.
