# SwapProof

**Swap the hardware. Not the automations.**
*Cambia l'hardware, non le automazioni.*

SwapProof è un'integrazione custom per Home Assistant (HACS) che crea **dispositivi astratti**:
ogni dispositivo contiene entità "stabili" che specchiano in tempo reale entità fisiche
(un relè Shelly, un sensore, un pulsante...). Automazioni, script, template e dashboard usano
le entità stabili: il loro `entity_id` e il `device_id` del dispositivo astratto **non cambiano mai**.
Quando sostituisci l'hardware, cambi la sorgente dalle impostazioni del dispositivo astratto
e tutto il resto continua a funzionare.

Stato: **v0.9.2** (ritardo prima di togliere corrente alla luce composita; v0.9.1: pulsanti di valvola e cover non più grigi dopo il riavvio di HA; dispositivo CarRemote con QR di sincronizzazione, scritto e testato ma non ancora provato su HA reale). Provata su un HA reale: specchi, valvola con allarme, calibrazione della valvola, luce composita, eventi esposti, effetto Alba e temperatura. Cover a impulso (ex cancello e portone): scritta, testata e con migrazione dei dati, da provare dal vivo (vedi HANDOFF.md). Colore RGB: solo test.

## Cosa fa la v0.1

Domini supportati (specchi): `sensor`, `binary_sensor`, `switch`, `button`, `event`.

- **Specchio**: stato, attributi, unità, `device_class`, `state_class` e disponibilità
  sono copiati dalla sorgente. Per `switch` e `button` i comandi vengono inoltrati alla sorgente.
- **Collegamento tramite ID interno** del registro entità: se rinomini l'entità fisica il
  legame resta valido. Se la sorgente sparisce, l'entità stabile diventa `unavailable` e
  compare un avviso in *Repairs*.
- **Wizard senza codice** (Impostazioni → Dispositivi e servizi → SwapProof):
  - *Crea*: scegli un dispositivo fisico, SwapProof propone le sue entità; puoi aggiungerne
    di altri dispositivi.
  - *Riconfigura → Sostituisci il dispositivo fisico*: scegli il nuovo dispositivo, SwapProof
    abbina le entità per tipo e unità, ti mostra l'anteprima prima/dopo con gli avvisi sulle
    differenze (⚠), poi applica.
  - *Riconfigura → Cambia singole sorgenti*, *Aggiungi o togli entità*.
  - *Adotta gli entity ID*: l'entità stabile prende l'`entity_id` di quella fisica (che diventa
    `<id>_hw`), così le automazioni esistenti continuano a funzionare senza modifiche.
  - *Rimuovi*: restituisce, se vuoi, gli `entity_id` originali alle entità fisiche.
- Trigger, condizioni e azioni "del dispositivo" sono generati da HA per le entità stabili,
  quindi anche il selettore dispositivo resta valido dopo una sostituzione.

## Valvola, cancello e portone (ricette)

- **Valvola con feedback e allarme**: switch di comando + sensori aperta/chiusa; l'allarme
  (`Problema`) scatta se non arriva la conferma entro il tempo massimo.
- **Cover a impulso** (v0.7, cancello, portone, garage...): una sola ricetta, senza feedback;
  la posizione è una stima dai tempi; pedonale con slider di posizione, pulsanti di
  risincronizzazione, fotocellule. Con almeno un sensore aperto/chiuso c'è anche l'allarme
  `Problema` e la stima si corregge da sola. La **chiusura automatica** (secondi da aperto,
  0 = nessuna) decide il comportamento: con la pausa si richiude da sola come un cancello,
  senza resta aperta finché un altro impulso la chiude come un portone sezionale. Il **tipo di
  cover** (cancello, garage, porta, finestra, tapparella, tenda da sole, veneziana, tenda) dice a
  HA e agli assistenti vocali cos'è. Le voci create con la v0.1-0.6 (`gate_timed`, `door_timed`)
  si migrano da sole al primo avvio: stessi tempi, stessi entity ID.
- **Calibrazione dentro HA** (v0.3): nella scheda del dispositivo, sezione Configurazione,
  i pulsanti *Calibrazione: avvia / segna / annulla / applica* e il sensore *Calibrazione*
  che dice cosa fare. La valvola misura da sola; per cancello e portone si preme *segna* a
  ogni evento. *Applica* scrive i tempi nelle impostazioni. Guida: [docs/CALIBRATION.md](docs/CALIBRATION.md);
  cronometro da telefono: [tools/gate_stopwatch.html](tools/gate_stopwatch.html) (inglese) e
  [tools/cronometro_cancello.html](tools/cronometro_cancello.html) (italiano).

## Luce composita (v0.4)

Una sola `light` che comanda più lampade, con un eventuale switch di alimentazione.

- **Uniforme**: la stessa percentuale su tutte le lampade dimmerabili.
- **A cascata**: la percentuale è sul totale e le lampade si accendono una dopo l'altra
  (4 lampade: 0-25% porta la prima da 0 a 100%, 25-50% la seconda...). La media delle lampade
  è sempre la percentuale chiesta.
- **A gradini**: lampade solo on/off (light o switch) che diventano una luce dimmerabile
  (2 lampade: 0, 50, 100%; 4 lampade: 0, 25, 50, 75, 100%).
- **Pesi** facoltativi per lampade di potenza diversa (es. `1 1 2`).
- **Switch di alimentazione**: all'accensione dà corrente, aspetta che le lampade tornino
  disponibili (massimo 15 s) e poi applica la luminosità; per spegnere toglie corrente.
- **Ritardo prima di togliere corrente** (v0.9.2, minuti, 0 = subito come prima): spegnendo, la luce risulta subito
  spenta e le lampade si spengono, ma il relè resta chiuso per il ritardo. Se riaccendi prima, le lampade sono già
  collegate e rispondono subito, senza aspettare che si riconnettano. L'orario del taglio è nell'attributo
  `power_off_at` della luce e si ricorda anche se HA si riavvia nel frattempo. Una lampada accesa a mano nel
  frattempo non perde la corrente.
- La luce ricorda l'ultima luminosità; lo stato letto segue anche le lampade cambiate a mano.
- Le lampade dimmerabili ricevono percentuali intere, mai sotto l'1% se devono restare accese.

### Temperatura e colore (v0.6)

La composita offre quello che **tutte** le lampade hanno in comune, senza impostazioni:

- **Bianco caldo/freddo** se tutte le lampade lo hanno: lo slider va da dove tutte arrivano
  (il più caldo tra i minimi, il più freddo tra i massimi).
- **Colore** se tutte le lampade sono a colori. Con lampade che hanno entrambi i modi la scheda
  mostra tutti e due.
- La stessa temperatura o lo stesso colore va a tutte le lampade, anche a quelle che si
  accendono dopo (cascata, gradini). Cambiare solo il colore non cambia la luminosità né accende
  altre lampade.
- Il colore si ricorda: dopo aver tolto corrente con lo switch di alimentazione, SwapProof lo
  rimette alle lampade (che altrimenti ripartono dal loro colore di default). Anche le
  capacità si ricordano tra un riavvio e l'altro, perché senza corrente le lampade non rispondono.
- Se una lampada non ha la temperatura (o il colore) la composita resta a sola luminosità.

### Effetti della luce composita (v0.5)

Nel menu *effetto* della luce (o `light.turn_on` con `effect: Alba`):

- **Alba**: parte dall'1% e sale piano fino al livello finale (di default 15 minuti, 100%).
  La luminosità indicata nella chiamata vale come livello finale. Con la cascata si accende
  una lampada dopo l'altra.
- **Tramonto**: scende piano dal livello attuale e alla fine spegne (di default 15 minuti).
  Dopo, la luce si riaccende al livello di prima.
- **Avviso**: lampeggia N volte (di default 3) e torna com'era, anche spenta (con lo switch di
  alimentazione lo dà e lo toglie da solo).
- Un comando manuale ferma l'effetto e lascia la luce com'è. Se qualcuno toglie corrente (il
  pulsante del Shelly) l'effetto si ferma da solo. Durata, livello e lampeggi sono nelle
  impostazioni del dispositivo.

## CarRemote (v0.8)

Dispositivo che riceve dall'app Android *CarRemote* (cartella [`carremote-app/`](carremote-app/) di questa repository) nomi e ID dei suoi pulsanti,
per copiarli nelle automazioni senza passare file o appunti. Nel wizard scegli **CarRemote**; il passo
finale mostra l'ID di sincronizzazione da scrivere una volta nell'app.

- Pulsante **Sincronizza**: HA resta in attesa 10 minuti (sensore **In attesa degli ID** acceso).
- Dall'app, **Sincronizza con Home Assistant**: per ogni pulsante nasce un sensore con il nome del pulsante
  e **l'ID come stato**; il sensore **Ultima sincronizzazione** segna l'ora.
- Gli ID restano visibili **1 ora** o fino al riavvio di HA, mai scritti nella configurazione; alla scadenza
  si cancella anche la loro cronologia (`recorder.purge_entities`).

Dalla v0.9 il dispositivo ha anche un'immagine **QR di sincronizzazione** da inquadrare dall'app CarRemote (richiede il pacchetto `segno`, che HA installa da solo al riavvio).

Dettagli, formato del JSON e risposte del webhook: [docs/CARREMOTE.md](docs/CARREMOTE.md).

## Eventi esposti (v0.5)

I pulsanti dei dispositivi fisici (per esempio l'ingresso di uno Shelly) compaiono come entità
`event`. *Riconfigura → Eventi esposti* mostra gli eventi dei dispositivi usati dal dispositivo
SwapProof (e la scelta libera di altri): quelli spuntati diventano eventi stabili con gli stessi
tipi (`single`, `long`, ...). Cambiando hardware si sceglie il nuovo evento e l'entity ID resta lo
stesso. Alla creazione di una ricetta lo stesso elenco compare come ultimo passo (vuoto per
default). Gli scatti vecchi che tornano dopo un riavvio del dispositivo non vengono ripetuti.

## Non ancora (in programma)

- `light`/`cover`/`valve`/`number`/`select` come specchi, compensazione contatori
  energetici.
- **v0.8**: effetti colorati (alba colorata dal rosso al bianco freddo, arcobaleno, fuoco, ...);
  poi Respiro, Candela, Onda, Via di notte.
- Tapparelle e tende: per quelle con Shelly in modalità tapparella basterà lo specchio di
  `cover`; un motore a posizione proporzionale per due relè nudi si farà solo quando ci sarà
  hardware per provarlo.
- `media_player`, `climate`.

## Installazione

HACS → menu ⋮ → *Repository personalizzati* → URL del repository, categoria *Integrazione*.
Oppure copia `custom_components/swapproof` in `config/custom_components/` e riavvia HA.

## Test

Test su un Home Assistant vero (pytest-homeassistant-custom-component), 159 test.

```
python -m venv venv
venv\Scripts\pip install pytest-homeassistant-custom-component==0.13.375
venv\Scripts\pip install homeassistant==2026.11.1 --no-deps
venv\Scripts\python run_tests.py -q -p no:sugar
```

Con `--no-deps` possono mancare dipendenze nuove di HA 2026.11.1: `pip install httpx2==2.14.0 pyserial==3.5 segno==1.6.6`.

`run_tests.py` importa HA prima di pytest e aggiunge gli stub Windows (`fcntl`, `resource`,
`_clear_logger_overwrites`); il plugin 0.13.375 è fermo a HA 2026.10.4, per questo HA 2026.11.1
si installa sopra con `--no-deps`. hassfest e la validazione HACS girano su GitHub (workflow inclusi).

## English summary

SwapProof creates abstract devices whose entities mirror physical ones. Automations point to the
stable entities; when you replace the hardware you just remap the source in the abstract device's
*Reconfigure* menu. Entity IDs, device ID, and history stay the same. v0.1 mirrors `sensor`,
`binary_sensor`, `switch` and `button`; it can also *adopt* the current entity IDs so existing
automations keep working untouched.

**Valves, gates and doors.** v0.3 adds recipes with their own logic: a valve with open/closed
feedback and an alarm; a timed gate or sectional door driven by a pulse (position estimated from
times, pedestrian opening, optional open/closed sensors with an alarm). A built-in
**calibration** (buttons and a status sensor on the device) measures the times for you; see
[docs/CALIBRATION.md](docs/CALIBRATION.md). v0.4 adds a **composite light**: one light driving several lamps (uniform, cascade or on/off steps, optional weights and power switch). A phone stopwatch is in
[tools/gate_stopwatch.html](tools/gate_stopwatch.html).
