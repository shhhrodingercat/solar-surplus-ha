# Solar Surplus

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/shhhrodingercat/solar-surplus-ha/main/custom_components/solar_surplus/brand/dark_logo.png">
  <img alt="Logo di Solar Surplus" src="https://raw.githubusercontent.com/shhhrodingercat/solar-surplus-ha/main/custom_components/solar_surplus/brand/logo.png" height="128">
</picture>

**Ricarica la tua auto con l'energia solare che avanza, senza mai andare alla cieca: Home Assistant, wallbox Tuya, dry-run e soglie che regoli tu.**

## Indice

1. [Cos'è e come funziona](#cosè-e-come-funziona)
2. [Cosa serve](#cosa-serve)
3. [Installazione](#installazione)
4. [Configurazione guidata](#configurazione-guidata)
5. [Schemi di misura](#schemi-di-misura)
6. [Come decide](#come-decide)
7. [Le soglie spiegate](#le-soglie-spiegate)
   - [Programmazione settimanale](#programmazione-settimanale)
8. [Dry-run: provare senza rischi](#dry-run-provare-senza-rischi)
9. [Entità](#entità)
10. [Dashboard](#dashboard)
11. [Eventi e notifiche](#eventi-e-notifiche)
12. [File YAML facoltativo](#file-yaml-facoltativo)
13. [Replay: tarare le soglie sui dati storici](#replay-tarare-le-soglie-sui-dati-storici)
14. [Risoluzione dei problemi](#risoluzione-dei-problemi)
15. [Limiti noti e prossimi passi](#limiti-noti-e-prossimi-passi)
16. [Sviluppo](#sviluppo)
17. [Licenza](#licenza)

## Cos'è e come funziona

Con un impianto fotovoltaico, a volte produci più di quanto consumi: quella differenza è il **surplus**.
Se la usi per caricare l'auto, la paghi zero; se l'auto carica quando il sole non basta, prendi
energia dalla rete.

Solar Surplus guarda ogni minuto quanta energia avanza e comanda la wallbox di conseguenza:

- **parte** quando il surplus è sufficiente;
- **alza o abbassa la corrente** (da 6 a 7 A, per default) in base a quanto avanza;
- **si ferma** quando per troppo tempo prende dalla rete più di quanto vuoi, o al tramonto;
- di notte può fare una **ricarica pianificata**, calcolata su quanto manca alla batteria e su quando
  ti serve l'auto. La programmazione è **settimanale**: scegli in quali giorni serve l'auto pronta e a
  che ora, giorno per giorno; la notte si salta nei giorni che non sono in programma, in ferie, in
  quelli di telelavoro segnati sul calendario o quando dici che domani l'auto non serve. Sotto una
  **batteria di sicurezza** carica comunque.

Il punto è che il surplus non si misura direttamente: si ricava da sensori diversi a seconda di come
è fatto il tuo impianto. Per questo l'integrazione ti chiede **che tipo di sensori hai**
([schemi di misura](#schemi-di-misura)) e funziona con contatori con o senza segno, con un solo
sensore di consumo, o con due sensori separati per export e import.

Tutto parte in **dry-run**: l'integrazione legge, decide e scrive nel registro cosa *farebbe*, senza
toccare la wallbox. Quando le decisioni ti convincono, lo spegni.

## Cosa serve

- **Home Assistant 2025.1.0** o successivo, e **HACS** per l'installazione.
- Una **wallbox Tuya** controllabile dal cloud, che espone queste proprietà: `x_work_state`,
  `x_work_st_debug`, `x_charge_current`, `x_do_charge`, `x_metrics` (e `x_do_reboot` per il riavvio).
  Il driver è stato scritto su una wallbox con queste proprietà; altri modelli non sono supportati.
  Aggiungerne uno significa scrivere un nuovo driver (`custom_components/solar_surplus/drivers`).
- Un **progetto cloud sulla piattaforma Tuya IoT** (iot.tuya.com) con la wallbox collegata: ti servono
  *Access ID*, *Access Secret* e l'*ID del dispositivo*.
- Almeno **due sensori di potenza** in Home Assistant, secondo lo [schema di misura](#schemi-di-misura)
  che scegli (di solito produzione fotovoltaica e contatore).
- Facoltativi: la batteria dell'auto (per la ricarica notturna), un calendario per il telelavoro,
  la produzione residua prevista di oggi.

## Installazione

1. In Home Assistant: **HACS → menu (tre puntini) → Repository personalizzati**. Incolla l'URL di
   questo repository e scegli la categoria **Integrazione**, poi *Aggiungi*.
2. Cerca *Solar Surplus* in HACS, **scarica** e **riavvia Home Assistant**.
3. **Impostazioni → Dispositivi e servizi → Aggiungi integrazione → Solar Surplus** e segui la
   [configurazione guidata](#configurazione-guidata). Non serve creare nessun file.

Gli aggiornamenti arrivano da HACS. Dopo averli scaricati, riavvia Home Assistant.

L'integrazione compare in *Dispositivi e servizi* (non tra i componenti aggiuntivi) e crea **un
dispositivo**, *Solar Surplus*, con tutte le entità.

## Configurazione guidata

La procedura ha pochi passi. **Ogni campo ha un'etichetta che dice cosa selezionare e, sotto, una
spiegazione**; in cima a ogni schermata c'è la descrizione di cosa stai configurando.

1. **Collega la wallbox**: credenziali Tuya (sotto).
2. **Come misura l'energia il tuo impianto?** Scegli lo schema di misura.
3. **Sensori dello schema**: solo quelli che servono al tuo schema.
4. **Controlla le letture**: ti mostro cosa leggo dai sensori scelti e cosa significa.
5. **Informazioni facoltative**: sole, batteria dell'auto, produzione residua, calendario.
6. **Programmazione settimanale** (solo se hai indicato la batteria dell'auto).
7. **Soglie**: ti chiedo se vuoi impostarle ora.

### 1. Collega la wallbox

| Campo | Cosa inserire |
|---|---|
| Seleziona la regione del tuo progetto Tuya | Il data center scelto alla creazione del progetto. Per l'Italia di solito *Europa*. |
| Inserisci l'Access ID (Client ID) | Nella pagina *Overview* del progetto Tuya. |
| Inserisci l'Access Secret (Client Secret) | Nella stessa pagina. Non viene scritto nei log. |
| Inserisci l'ID del dispositivo | L'identificativo della wallbox nell'elenco dei dispositivi collegati al progetto. |

Premendo Invia, l'integrazione prova a leggere la wallbox: se qualcosa non va, il messaggio dice se
sono le credenziali o la raggiungibilità. Se già controlli la wallbox con un altro sistema, usa lo
stesso progetto Tuya.

### 2. Come misura l'energia il tuo impianto?

Scegli lo schema più simile al tuo (i disegni sono in [Schemi di misura](#schemi-di-misura)):

| Schema | Quando sceglierlo |
|---|---|
| **Contatore senza segno + produzione** | Hai la produzione e un contatore che dice *quanta* potenza passa ma non il verso (un numero sempre positivo). |
| **Contatore con segno sulla linea di casa** | Un contatore positivo in un verso e negativo nell'altro, sulla linea della casa; la wallbox è su un'altra linea. |
| **Contatore con segno all'allaccio** | Come sopra, installato dove arriva la rete: misura anche la wallbox. |
| **Produzione + consumo totale** | Un sensore con la produzione e uno con il consumo di tutta la casa. |
| **Due sensori: potenza immessa e potenza prelevata** | Un sensore con la potenza che **dai** alla rete e uno con quella che **prendi**, entrambi sempre positivi. |

### 3. Sensori dello schema

Il passo chiede solo i sensori dello schema scelto, con etichette come *«Seleziona il sensore che
misura la potenza che IMMETTI in rete (export)»* e una spiegazione sotto ogni campo. Le unità (W o kW)
si riconoscono dal sensore. Per i contatori con segno c'è la casella *«Il mio contatore segna valori
positivi quando immetto energia in rete»*.

### 4. Controlla le letture

Subito dopo, l'integrazione **legge i sensori che hai scelto e te lo dice a parole**, per esempio:

> - Potenza immessa in rete (export): **0 W** (`sensor.export_rete`)
> - Potenza prelevata dalla rete (import): **350 W** (`sensor.prelievo_rete`)
>
> In questo momento stai **prelevando circa 350 W dalla rete**.

Confronta con quello che vedi sull'impianto (app dell'inverter o del contatore). Se non torna, rispondi
*no*: torni alla scelta dello schema (tipico errore: export e import scambiati, o convenzione dei segni
al contrario). Se un sensore non è leggibile, il passo lo segnala.

### 5. Informazioni facoltative

Nessun campo è obbligatorio; ognuno abilita una funzione in più.

| Campo | A cosa serve |
|---|---|
| Entità del sole (di solito `sun.sun`) | Ferma la ricarica solare al tramonto. |
| Sensore con il livello di carica della batteria dell'auto (%) | Serve per la ricarica notturna: calcola quanta energia manca e quando partire. Senza, la ricarica notturna non viene pianificata. |
| Produzione residua prevista per oggi (kWh) | Se indicata, la ricarica solare non parte quando oggi resta poca produzione. |
| Calendario in cui segni i giorni di telelavoro | Se il giorno dopo ci sono eventi, non si pianifica la ricarica notturna. |
| File YAML avanzato | **Lascia vuoto.** Vedi [File YAML facoltativo](#file-yaml-facoltativo). |

### 6. Programmazione settimanale

Compare solo se hai indicato la batteria dell'auto. Scegli i **giorni in cui ti serve l'auto pronta al
mattino**: di default da lunedì a venerdì. La sera prima viene pianificata la ricarica notturna solo per
questi giorni; negli altri (ad esempio il weekend) conti sul solare. L'ora, e un'ora diversa per ogni
giorno, si impostano dalle entità: vedi [Programmazione settimanale](#programmazione-settimanale).

### 7. Soglie

L'ultimo passo chiede se vuoi **impostare subito le soglie**. Se rispondi di no, valgono i valori
predefiniti (presi da un impianto reale) e li regoli dopo, con calma, dalle entità. Se rispondi di sì,
ogni campo ha una domanda in chiaro, ad esempio *«Energia che deve avanzare per far partire la
ricarica solare (W)»*, con la spiegazione di cosa cambia alzandola o abbassandola; i significati sono in
[Le soglie spiegate](#le-soglie-spiegate).

Dopo il salvataggio, l'integrazione parte in **dry-run**. Per cambiare schema, sensori o informazioni
facoltative più avanti: *Dispositivi e servizi → Solar Surplus → Configura* (ripete i passi 2-5).

> **Se nel form vedi i nomi tecnici dei campi** (come `telework_calendar`) invece delle etichette in
> chiaro, Home Assistant sta usando traduzioni vecchie in cache. Riavvia **completamente** Home
> Assistant (non basta ricaricare l'integrazione), aggiorna la pagina con Ctrl+F5 e controlla che in
> `custom_components/solar_surplus/translations/` ci siano `it.json` ed `en.json`.

## Schemi di misura

In tutti gli schemi l'integrazione calcola due valori che ritrovi tra i sensori:

- **Surplus lordo**: energia che avanza alla casa *prima* di dare qualcosa all'auto.
- **Export/Import al punto di consegna**: quanto stai immettendo o prelevando *con* l'auto.

Il confronto con le soglie avviene su questi valori. Ecco come si arriva in ogni schema.

### Contatore non direzionale + produzione

```
Rete ──┬── Linea A ──┬── Casa
       │             └── Fotovoltaico   (sensore di produzione)
       │      contatore non direzionale su A: misura |consumo − produzione|
       └── Linea B ─── Wallbox
```

Il contatore dà solo un valore assoluto *r*, senza dire se stai esportando o importando. Con la
produzione *P* ci sono due consumi possibili: *P − r* (esporti) e *P + r* (importi). L'integrazione
sceglie così:

1. produzione quasi nulla (sotto 30 W) → stai importando;
2. se *P − r* è almeno il **consumo minimo della casa** (90 W per default) → stai esportando;
3. altrimenti → stai importando.

**Limite noto:** un carico acceso che porta il consumo sopra la produzione, ma sotto il doppio,
viene letto come export. Dura quanto il carico (di solito minuti) e il timer di stop lo assorbe.
Il *consumo minimo* è una soglia regolabile.

### Contatore bidirezionale sulla linea di casa

```
Rete ──┬── Linea A ──┬── Casa
       │             └── Fotovoltaico
       │      contatore CON SEGNO su A
       └── Linea B ─── Wallbox
```

Il segno è noto: per default **positivo = prelievo**, **negativo = immissione**. Se il tuo contatore ha
la convenzione opposta, spunta *Il contatore segna positivo quando immetto*. La produzione è facoltativa
(serve solo per mostrare il consumo stimato).

### Contatore bidirezionale al punto di consegna

```
Rete ── [contatore CON SEGNO] ──┬── Casa + fotovoltaico
                                └── Wallbox
```

Il contatore misura anche la wallbox: l'integrazione la sottrae per ricavare il surplus lordo. Stessa
regola del segno dello schema precedente.

### Produzione + consumo lordo

Due sensori: produzione e consumo totale. Il surplus è la differenza. Se il consumo comprende anche la
wallbox (stesso quadro), spunta *Il consumo comprende la wallbox*, altrimenti la si considera esclusa.

### Due sensori: export e import

Due sensori separati misurati all'allaccio: potenza immessa e potenza prelevata (valori positivi).
Comprendono la wallbox, che viene compensata.

## Come decide

Il controllore valuta ogni minuto (e dopo ogni lettura della wallbox) nell'ordine seguente.

1. **Modo di controllo «Spento»**: ferma la sessione e la gestione automatica resta in pausa finché non
   scegli «Automatico». Se l'auto parte da sola mentre è spento, la ricarica viene fermata.
2. **Modo di controllo «Manuale»**: nessun automatismo. Parte alla corrente manuale e si ferma solo
   quando cambi modo.
3. **Auto scollegata**: ferma la sessione.
4. **A riposo (idle)**:
   - se l'auto è collegata, non sta caricando, il sole è sopra l'orizzonte e l'**export supera la
     soglia di avvio** → parte la ricarica solare alla corrente base;
   - se la wallbox sta caricando ma il sistema è a riposo (ad esempio l'auto parte da sola) → la
     ricarica viene fermata (non in dry-run).
5. **Ricarica solare**:
   - export oltre la **soglia di salita** → corrente alta (7 A);
   - altrimenti, se il prelievo dalla rete è sotto la **soglia di stop** → corrente base (6 A) e
     timer di stop annullato;
   - altrimenti parte il **timer di stop** (60 minuti per default); se alla scadenza il prelievo è
     ancora sopra la soglia, la sessione si ferma. Il timer evita gli attacca-stacca con le nuvole;
   - al tramonto la sessione si ferma comunque.
6. **Ricarica notturna**: si ferma quando la batteria raggiunge il livello minimo.

**Ricarica notturna.** Alle 20:00 si legge il calendario del telelavoro. Alle 21:00 si guarda se la
prossima mattina utile (oggi, se l'ora è ancora davanti, altrimenti domani) **serve l'auto**, in
quest'ordine: la tua scelta su *Domani serve l'auto*, poi le ferie, poi la
[programmazione settimanale](#programmazione-settimanale) e infine il telelavoro. Se serve e la
batteria è sotto il livello minimo, si calcola quando partire:

```
energia da caricare = capacità batteria × (livello minimo − livello attuale)
durata              = energia / (corrente × tensione × fasi)
avvio               = ora in cui l'auto deve essere pronta − durata − margine
```

Un avvio già passato diventa «adesso». L'interruttore *Salta la notte di stasera* la annulla (si
riazzera da solo dopo la pianificazione).

Se la mattina **non serve** ma la batteria è sotto la *Batteria di sicurezza* (0 = disattivata), la
notte si pianifica comunque, fino al livello minimo: così non ti trovi l'auto scarica per un
imprevisto. **Se cambi idea dopo le 21:00** (serve / non serve, ferie, giorni, orari, soglie della
notte, *Salta la notte*), la pianificazione si rifà subito, finché la ricarica notturna non è partita.
Si rifà anche quando **l'auto rientra dopo le 21:00**: quando si collega alla wallbox, o quando
arriva una lettura nuova della batteria con l'auto collegata e nessuna notte in programma. Così una
batteria letta prima della partenza («sufficiente») non fa saltare la ricarica. Il motivo di una notte non pianificata (giorno non in
programma, telelavoro, batteria sufficiente) compare nel registro con il codice `night_not_needed`.

**Microinverter spento di notte.** Molti inverter risultano «non disponibili» quando non c'è sole: se il
sole è sotto l'orizzonte, la produzione non disponibile vale 0 W e non è un problema (la ricarica
notturna funziona comunque). Di giorno, invece, un sensore non disponibile resta un problema.

**Robustezza.** Se una sorgente non è disponibile o il cloud Tuya non risponde, l'integrazione non
decide alla cieca: segnala il problema (*Problema* acceso) e aspetta. Un avvio non riuscito viene
rilevato e il controllore torna a riposo. Se Home Assistant si riavvia durante una sessione, lo stato
viene ripreso.

## Le soglie spiegate

| Entità | Default | Cosa fa | Come regolarla |
|---|---|---|---|
| Avvio solare (export) | 300 W | Surplus che deve avanzare prima di avviare la ricarica solare. | Più alta: aspetta il sole pieno e prende meno dalla rete. Più bassa: parte prima ma può prendere dalla rete finché non sale la produzione. |
| Stop solare (import) | 800 W | Prelievo dalla rete oltre il quale parte il timer di stop. | Più bassa: tollera meno energia di rete. Più alta: continua a caricare anche con poco sole. |
| Salita di corrente (export) | 1200 W | Surplus oltre il quale la corrente passa al valore alto. | Abbassala per usare più sole disponibile. |
| Ritardo timer di stop | 60 min | Quanto deve durare il prelievo oltre la soglia prima di fermarsi. | Più lungo: più tollerante con le nuvole. Più corto: reagisce prima. |
| Pausa dopo uno stop | 0 min | Attesa minima prima di un nuovo avvio. | Usala se vedi troppi avvii e stop ravvicinati. |
| Corrente solare base / alta | 6 A / 7 A | Corrente di partenza e corrente con molto surplus. | 6 A è il minimo di quasi tutte le wallbox. |
| Batteria minima notte | 45 % | Sotto questo livello si pianifica la notte; a questo livello si ferma. | |
| Corrente notte | 10 A | Corrente della ricarica notturna. | |
| Margine notte | 30 min | Margine di sicurezza sull'ora di fine. | |
| Capacità batteria auto | 40 kWh | Capacità utile, per calcolare la durata. | |
| Batteria di sicurezza | 0 % | Sotto questo livello la notte si carica anche se domani l'auto non serve (0 = mai). | Mettila al minimo che vuoi avere sempre, ad esempio 30 %. |
| Ora predefinita auto pronta | 07:30 | Ora entro cui l'auto deve essere pronta, se il giorno non ha un'ora sua. | Vedi la programmazione settimanale. |
| Consumo minimo casa | 90 W | Solo per lo schema non direzionale: consumo base sotto il quale non si ritiene possibile l'export. | Mettici il consumo di casa a luci spente. |
| Corrente manuale | 10 A | Corrente del modo manuale. | |

### Programmazione settimanale

La ricarica notturna segue una programmazione per giorno della settimana, tutta nella sezione
*Configurazione* del dispositivo:

| Entità | Cosa fa |
|---|---|
| *Auto pronta il lunedì* … *Auto pronta la domenica* (7 interruttori) | Il giorno è in programma: la sera prima si pianifica la ricarica notturna. Di default acceso da lunedì a venerdì. |
| *Ora auto pronta il lunedì* … *Ora auto pronta la domenica* (7 orari) | A che ora l'auto deve essere pronta quel giorno. Mostra l'ora predefinita finché non ne scegli una tua. |
| *Ora predefinita auto pronta* | L'ora per tutti i giorni senza un'ora propria (07:30). |
| *Prossima auto pronta* | Il prossimo istante in cui l'auto deve essere pronta, secondo la programmazione. |

Esempio: ufficio da lunedì a venerdì, ma il venerdì esci prima. Lascia i cinque giorni accesi, imposta
l'ora predefinita alle 07:30 e *Ora auto pronta il venerdì* alle 07:00. Se ti serve anche il sabato
mattina, accendi *Auto pronta il sabato*.

**Domani serve l'auto.** L'interruttore dice se il prossimo mattino (attributo `giorno`) serve
l'auto e perché (attributo `motivo`: giorno in programma, giorno non in programma, ferie, telelavoro,
scelta a mano). Segue la programmazione da solo; se lo cambi, la tua scelta vale solo per quel
mattino, poi torna a seguire la programmazione. Vince su tutto, anche su
ferie e telelavoro: puoi chiedere l'auto pronta per un sabato fuori programma.

**Ferie.** Con *In ferie* acceso la notte non si pianifica fino al giorno prima di *Rientro dalle
ferie*; il giorno del rientro vale di nuovo la programmazione e le ferie si spengono da sole. Senza
data di rientro restano accese finché non le spegni.

**Scelta per domani decisiva** è acceso quando la batteria è tra la soglia di sicurezza e il livello
minimo, cioè quando la risposta a «domani serve l'auto?» decide se caricare stanotte. Serve per una
notifica che chieda solo quando conta: vedi `examples/notifications/automazioni_solar_surplus.yaml`.

Il **calendario del telelavoro** è un'esclusione in più: se domani ha un evento, la notte non si
pianifica anche se il giorno è in programma. Si guarda al massimo il giorno dopo, perché la
pianificazione si rifà ogni sera con la batteria aggiornata. Per riportare la programmazione ai valori
del YAML (o a quelli predefiniti) usa *Ripristina impostazioni da YAML*.

**Perché può partire più tardi (o meno spesso) dei vecchi script.** Le soglie di Solar Surplus si
confrontano con il **surplus reale**. I vecchi template `export_rete` e `prelievo_rete`, con un
contatore senza segno, non misuravano il surplus ma un numero diverso (di giorno, vicino al consumo
della casa), quindi i valori «che funzionavano» erano tarati su quel numero. Sui dati reali di un
impianto, i vecchi script partivano con un surplus vero di circa 170 W (il loro segnale diceva 530 W),
mentre la soglia predefinita di 300 W aspetta di averne di più: con poco sole (inverno, mattina) la
differenza si vede. Non è un malfunzionamento: va riportata la soglia al surplus reale a cui vuoi
partire. Come:

1. guarda *Stato avvio solare*, *Surplus lordo* e *Export al punto di consegna* nel momento in cui il
   vecchio sistema è partito;
2. abbassa *Avvio solare (export)* (per esempio a 150 W) e osserva qualche giorno in dry-run;
3. oppure prova le soglie sui dati storici con il [replay](#replay-tarare-le-soglie-sui-dati-storici),
   senza aspettare il sole.

Attenzione: partire con poco surplus significa prendere dalla rete la differenza fino a che il sole
sale; è il timer di stop (e la *Stop solare (import)*) a decidere quanto lo tolleri.

Una regola pratica: **non cambiare più di una soglia alla volta** e osserva qualche giorno in dry-run.
Il pulsante *Ripristina impostazioni da YAML* riporta tutto ai valori di partenza.

## Dry-run: provare senza rischi

L'interruttore **Dry-run** è acceso all'installazione. In dry-run l'integrazione:

- legge sensori e wallbox;
- decide come farebbe sempre;
- scrive nel registro ogni decisione con la dicitura `[DRY-RUN]`;
- **non invia nessun comando alla wallbox**.

Come valutarla:

- guarda il **registro** nella dashboard: quando avrebbe avviato, alzato la corrente, fermato, e confrontalo
  con quello che è successo davvero;
- *Decisione allineata alla wallbox* è acceso quando il controllore e la ricarica reale concordano
  (differenze brevi dopo un comando sono normali);
- *Problema* segnala sorgenti mancanti o cloud irraggiungibile.

**Passaggio ad Attivo.** Se un altro sistema controlla già la wallbox, spegnilo prima: due controllori
attivi insieme si ostacolano. Poi spegni *Dry-run*. Se la wallbox sta già caricando, la sessione viene
adottata come solare. I comandi sono sempre registrati come `[ESEGUITO]`. Per tornare indietro,
riaccendi il dry-run. La guida di passaggio da un sistema precedente è in
[docs/CUTOVER.md](docs/CUTOVER.md).

Il **primo test dei comandi** fallo guardando l'auto, con il dry-run spento: imposta la *Corrente
manuale*, premi *Avvia ricarica* e verifica che parta (può servire un paio di minuti: la wallbox si
riavvia prima di partire), poi premi *Ferma ricarica*.

## Entità

Tutte appartengono al dispositivo *Solar Surplus*.

**Sensori**

| Entità | Cosa mostra |
|---|---|
| Stato wallbox | Stato di debug riportato dalla wallbox. |
| Potenza wallbox, Tensione wallbox, Corrente reale, Corrente impostata | Misure e impostazione della wallbox. |
| Modalità attiva | `idle`, `solar`, `night` o `manual`. |
| Ultima decisione | Ultimo evento; l'attributo `log` contiene le ultime 20 decisioni. |
| Consumo casa stimato, Surplus lordo | Stime dello schema di misura. |
| Stato avvio solare | **Perché la ricarica solare parte o non parte**, in una frase (per esempio «In attesa: export 250 W, servono più di 300 W»). L'attributo `categoria` dice il motivo: `export_low`, `not_connected`, `charging`, `night`, `low_forecast`, `pause`, `ready`, `active`, `off`. |
| Export al punto di consegna, Import al punto di consegna | Quanto immetti o prelevi con l'auto. |
| Scadenza timer di stop, Prossimo avvio notte, Prossima auto pronta | Istanti pianificati. |
| Energia sessione da solare / da rete | Energia della sessione in corso, divisa per provenienza. |

**Sensori binari:** Auto collegata, In carica, Timer di stop attivo, Domani telelavoro,
Scelta per domani decisiva, Decisione allineata alla wallbox, Problema (con il dettaglio negli
attributi).

**Comandi manuali** (tra i controlli principali del dispositivo):

| Entità | Cosa fa |
|---|---|
| *Modo di controllo* | **Automatico**: decide il sistema. **Manuale**: ricarica alla corrente manuale finché non cambi modo. **Spento**: ferma la ricarica e sospende la gestione automatica. |
| *Corrente manuale* (cursore, 6-16 A) | Corrente del modo manuale. Se sei già in manuale e muovi il cursore, la corrente cambia subito. |
| *Avvia ricarica* (pulsante) | Scorciatoia: passa a *Manuale* e avvia la ricarica alla corrente manuale. |
| *Ferma ricarica* (pulsante) | Scorciatoia: ferma la ricarica e passa a *Spento*. Per ripartire in automatico scegli *Automatico*. |

In dry-run questi comandi vengono solo registrati (`[DRY-RUN]`), senza toccare la wallbox.

**Altri controlli:** Dry-run, Salta la notte di stasera, Domani serve l'auto, In ferie e Rientro
dalle ferie, Riavvio prima dell'avvio, i pulsanti *Riavvia
wallbox* e *Ripristina impostazioni da YAML*, gli interruttori e gli orari della [programmazione
settimanale](#programmazione-settimanale) e tutte le soglie della tabella.

Le soglie, l'orario e gli interruttori di configurazione sono nella sezione *Configurazione* della
pagina del dispositivo e sono **persistenti**.

## Dashboard

`examples/dashboard.yaml` è una dashboard pronta con soli elementi standard di Home Assistant:

1. *Impostazioni → Dashboard → Aggiungi dashboard*, con **Mostra nella barra laterale** attivo.
2. Apri la dashboard, menu in alto a destra → **Modifica** → menu → **Editor di configurazione grezzo**.
3. Incolla il contenuto del file e salva.

Le schede sono *Stato* (controlli e comandi manuali, valori in tempo reale, grafico, ultime decisioni,
registro),
*Soglie*, *Settimana* (giorni e orari della ricarica notturna) e *Diagnostica*.

## Eventi e notifiche

Ogni decisione genera l'evento `solar_surplus_event` con `code`, `message`, `level`, `dry_run` e
`mode`, e una riga nel logbook sull'entità *Modalità attiva*. Così puoi costruire le notifiche con
le tue automazioni, ad esempio:

```yaml
automation:
  - alias: Avviso ricarica solare
    triggers:
      - trigger: event
        event_type: solar_surplus_event
        event_data:
          code: solar_started
    conditions:
      - condition: template
        value_template: "{{ not trigger.event.data.dry_run }}"
    actions:
      - action: script.notifica
        data:
          target: user
          title: Ricarica solare
          message: "{{ trigger.event.data.message }}"
```

### Script di notifica unico (Android)

In `examples/notifications/` trovi tre file pronti:

- `notify_groups.yaml`: crea i gruppi `notify.admin` e `notify.user` (cambia il nome del servizio `mobile_app_...` con il tuo telefono);
- `script_notifica.yaml`: lo script `script.notifica`, con destinatari `admin`, `user` o `both` e tutti i campi della Companion app Android (tag, canale, importanza, ttl, sticky, avanzamento, colore, icona, immagine, url, azioni, cancellazione per tag, copia in HA, dati extra). Se manca un gruppo l'altro riceve comunque la notifica; parametri non validi producono una notifica persistente in HA e nessun invio;
- `automazioni_solar_surplus.yaml`: smista gli eventi dell'integrazione (problemi all'admin anche in dry-run, eventi normali all'utente solo fuori dal dry-run).

iOS non è supportato.

Codici principali: `night_not_needed`, `solar_started`, `current_changed`, `stop_timer_started`, `stop_timer_cancelled`,
`stop_timer`, `sunset`, `night_planned`, `night_started`, `night_done`, `night_skipped`,
`unauthorized_charge`, `disconnected`, `disabled`, `start_failed`, `command_failed`, `stop_fallback`, `stop_held`,
`cloud_unreachable`, `cloud_restored`, `source_unavailable`, `source_restored`.

## File YAML facoltativo

L'integrazione funziona **senza** nessun file. Un file YAML serve solo se vuoi cambiare in blocco i
valori predefiniti (le soglie, gli intervalli di lettura, il consumo minimo, la tensione...) o definire
le sorgenti a mano. Parti da `examples/solar_surplus.yaml`, copialo nella cartella di configurazione di
Home Assistant e indica il nome del file nel passo *Altre informazioni* (o in *Configura*). Se esiste,
ha la precedenza su quanto scelto nel config flow. Dopo ogni modifica, ricarica l'integrazione.

Sezioni: `sources` (sorgenti, con `scale` per forzare l'unità), `driver` (intervalli di lettura:
`poll_idle_s` 300, `poll_active_s` 60, `evaluate_s` 60), `estimator`, `solar`, `night`, `wallbox`.
Nella sezione `night` la programmazione si scrive così:

```yaml
night:
  ready_time: "07:30"             # ora predefinita
  days: [mon, tue, wed, thu, fri] # giorni in cui serve l'auto pronta (mon..sun)
  day_ready_time:                 # ore diverse per singoli giorni
    fri: "07:00"
```
Il pulsante *Ripristina impostazioni da YAML* riporta le entità ai valori del file.

**Quote Tuya.** Il cloud Tuya limita il numero di chiamate: i valori predefiniti leggono la wallbox
ogni 5 minuti a riposo e ogni minuto durante una sessione. Se la quota è stretta, alza gli intervalli.

## Replay: tarare le soglie sui dati storici

La logica di decisione sta in un **core puro**, senza dipendenze da Home Assistant: si può rieseguire
sulla cronologia esportata e provare soglie diverse in pochi secondi, senza aspettare il sole.

Esporta dalla cronologia i sensori necessari (colonne `entity_id`, `state`, `last_changed`), mettili
in `data/` e, per il confronto, aggiungi la potenza reale della wallbox.

```bash
python tools/replay.py data/*.csv --config examples/config.replay.yaml
python tools/replay.py data/*.csv --set solar.start_export_w=500
python tools/replay.py data/*.csv --sweep solar.start_export_w=200,300,500,800
python tools/replay.py data/giorno.csv --timeline out/giorno.csv
```

Il rapporto mostra gli eventi simulati e indicatori (energia dell'auto, quota solare stimata,
minuti con prelievo oltre soglia, avvii e stop). Il file di configurazione contiene lo schema di
misura, le entità del CSV, alba, tramonto e le finestre in cui l'auto è collegata. Ogni CSV è simulato
come una giornata a sé.

## Controllo in rete locale (facoltativo)

In *Impostazioni › Dispositivi e servizi › Solar Surplus › Configura › Controllo in rete locale* inserisci
l'IP della wallbox (meglio con un lease statico), la **local key** e la versione del protocollo (la dé usa
la **3.5**). Da quel momento l'integrazione legge e comanda la wallbox direttamente in LAN e usa il cloud
solo come riserva. La local key si ricava una volta dal cloud, per esempio con `python -m tinytuya wizard`
e le credenziali del progetto Tuya; non viene mai scritta nel registro. Lascia vuoto l'IP per tornare al
solo cloud.

| DP | Proprietà | Uso |
|---|---|---|
| 101 | `x_work_state` | stato (100 offline, 101 non collegata, 200 collegata, 300 in carica, 4xx/5xx protezioni) |
| 102 | `x_metrics` | tensione, corrente, potenza |
| 109 | `x_work_st_debug` | stato testuale (SLEEP, IDLE, WORKING…) |
| 140 | `x_do_charge` | avvio/stop |
| 142 | `x_do_reboot` | riavvio |
| 150 | `x_charge_current` | corrente impostata |

Il DP 141 è il reset di fabbrica: l'integrazione non lo scrive mai.

## Risoluzione dei problemi

**Il form dice «impossibile raggiungere la wallbox».** Controlla regione e ID del dispositivo, e che
il progetto Tuya abbia i servizi API abilitati (di solito *IoT Core* e *Authorization Token
Management*; se la wallbox è già collegata a un altro sistema li hai). Il log (*Impostazioni → Sistema
→ Log*, cerca `solar_surplus`) riporta la risposta di Tuya.

**«Credenziali Tuya rifiutate».** Access ID o Access Secret errati, o secret rigenerato. Attenzione agli
spazi copiati insieme al testo.

**La ricarica notturna non viene pianificata.** Guarda il registro alle 21:00: `night_not_needed` dice
perché. Le cause più comuni: manca il sensore della batteria dell'auto, domani non è un giorno in
programma (controlla gli interruttori *Auto pronta il…*), c'è un evento nel calendario del telelavoro,
la batteria è già sopra il livello minimo, o *Salta la notte di stasera* è acceso.

**Il sensore *Problema* è acceso.** L'attributo *dettaglio* dice quali sorgenti mancano (produzione,
contatore, sole, wallbox). Controlla che i sensori scelti esistano e non siano `unavailable`.

**La ricarica non parte.** Guarda prima il sensore **Stato avvio solare**: dice in una frase cosa manca
(e la stessa frase compare nel registro come `solar_waiting` quando il motivo cambia). Poi, in ordine: dry-run acceso? *Modo di controllo*
su Automatico (non su Spento)? Auto collegata e non già in carica? Sole sopra l'orizzonte? Surplus lordo e export sopra la soglia di
avvio (*Avvio solare*)? Per un avvio mancato vedi anche `start_failed` nel registro.

**«Wallbox offline nel cloud Tuya».** La wallbox non è collegata al cloud (Wi-Fi, router, alimentazione):
nessun comando può arrivare, mentre le letture mostrano l'ultimo stato salvato nel cloud. Controlla
la connessione della wallbox; l'app Tuya/Smart Life la mostra offline allo stesso modo.

**«Comando stop non riuscito: Comando rifiutato da Tuya: {'code': 501 …}».** Il cloud Tuya a volte
rifiuta `x_do_charge: false`. L'integrazione ripete lo stop dopo 10 s e, se è ancora rifiutato, riavvia
la wallbox per interrompere la ricarica (nel registro: `stop_fallback`). Se lo vedi spesso, guarda
*Stato wallbox* nel momento dell'errore: dice in che stato si trovava la wallbox. Il messaggio resta
solo se anche il riavvio viene rifiutato o se un riavvio di emergenza c'è già stato negli ultimi
30 minuti.

**Parte e si ferma di continuo.** Aumenta *Ritardo timer di stop* o *Pausa dopo uno stop*, o alza *Avvio
solare*. Prova le modifiche con il [replay](#replay-tarare-le-soglie-sui-dati-storici).

**I valori sono strani con il contatore non direzionale.** È il limite descritto negli schemi di
misura. Controlla il *Consumo minimo casa* e confronta il *Consumo casa stimato* con la realtà.

**Più log.** In `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.solar_surplus: debug
```

## Limiti noti e prossimi passi

- Un solo modello di wallbox (Tuya cloud) e una wallbox per installazione.
- Gli **elettrodomestici** (avvio automatico con il surplus, code e priorità) sono previsti per la
  prossima fase.
- Non testata con altri impianti e altre versioni di wallbox: gli schemi di misura diversi da quello
  non direzionale sono coperti da test su dati sintetici.
- Il comando della wallbox passa dal cloud Tuya e ha un ritardo: l'avvio può richiedere un paio di minuti.

## Sviluppo

```bash
pip install -e ".[dev]"      # test del core e del replay
pip install -e ".[dev,ha]"   # anche i test dell'integrazione (Home Assistant 2025.1.4)
pytest
ruff check .
```

Struttura: `custom_components/solar_surplus/core` (logica pura), `drivers` (un modulo per modello di
wallbox), `manager.py` (collega il core a Home Assistant), le piattaforme delle entità, `tools/replay.py`.
Il documento di design è in [docs/DESIGN.md](docs/DESIGN.md). I workflow GitHub (Hassfest e validazione
HACS) sono in `.github/workflows`, una cartella nascosta che alcuni caricamenti dall'interfaccia web
saltano: usa `git`. Partono solo a mano.

## Licenza

MIT
