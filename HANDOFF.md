# SwapProof — stato del lavoro (2026-11-12)

Integrazione custom HA (HACS) di Marco: dispositivi astratti con entità stabili che specchiano
quelle fisiche, per sostituire l'hardware senza toccare automazioni/script/template/dashboard.
Nome scelto da Marco: **SwapProof** (dominio `swapproof`). Aegis scartato (esiste "Aegis for Ajax" in HACS).

## Decisioni di Marco
- Funzione gestibile tutta dentro HA (wizard), non uno script esterno.
- Ordine: prima sensor, binary_sensor, switch, button; poi light/valve/cover (ecc.); poi media_player e climate
  (le funzioni si ereditano dall'hardware, niente tabelle di mappatura).
- Ruoli di due tipi: *specchio* (1:1) e *composito* (ricetta da più entità). Compositi richiesti:
  - **valvola**: switch che alimenta il solenoide + ingresso "aperta" (anche di un altro Shelly) + tempo massimo
    + binary_sensor di allarme se non apre/chiude in tempo;
  - **cancello / portone sezionale**: stesso motore "attuatore con feedback", preset diversi (impulso, 2 relè...);
  - **luce composita**: 1 switch di alimentazione + N lampade smart (dimmerabili, Kelvin) -> una sola `light`;
    allo spegnimento lo switch **toglie corrente** (risposta di Marco: sì).
- Adottare gli entity ID esistenti deve essere possibile (le automazioni esistenti non si toccano).
- Trigger/azioni "del dispositivo" sul dispositivo astratto: sì (verificato nei test: HA li genera).

## Fatto (v0.1.0)
Vedi README. File: `custom_components/swapproof/` (`source.py` risoluzione/abbinamento, `roles.py`,
`adoption.py`, `entity.py` base specchio, `sensor/binary_sensor/switch/button.py`, `config_flow.py`,
`translations/en|it.json`). Test in `tests/` su HA vero (pytest-homeassistant-custom-component).

## v0.1.1 (2026-11-12, dopo la prima prova di Marco sul suo HA)
- Corretto "UNCLOSED_TAG": nelle traduzioni mai usare `<id>` (HA lo legge come tag HTML).
- Entità principale (`name=None`): prende il nome del dispositivo (`switch.tavolo`); scelta in automatico
  (luce, poi switch, poi la prima), cambiabile da Riconfigura → Aggiungi o togli entità.
- Interruttore o luce scelto nel wizard (passo `types`) e da Riconfigura → "Interruttore o luce": `light.py`
  inoltra on/off allo switch; ruolo con chiave `as`; adozione non vale per le luci.
- Entità dell'hardware nascoste (hidden_by=USER): tutte quelle del dispositivo scelto + le sorgenti; la
  lista di quelle nascoste da noi è in `entry.data["hidden"]` (ripristino solo di quelle; anche in
  rimozione e sostituzione). Opzione `hide` nel wizard e nel passo di conferma.
- 22 test OK. Copiato su `\\homeassistant\config` (Marco: eliminare la prova "Tavolo" e ricrearla).
- Icona (2026-11-12): scelta la v15 (casa + anello di scambio + albero HA a tre nodi). Sorgenti SVG in `brand/`
  (`icon_v15.svg` normale, `icon_v15_small.svg` per dimensioni piccole), PNG in `brand/png/` e copiati in
  `custom_components/swapproof/brand/` (icon.png/icon@2x.png dalla versione piccola, logo.png/logo@2x.png dalla
  normale; dark_* ripiegano su icon). Copiati su `\\homeassistant\config`; servono riavvio HA e svuotare cache browser.
  Resa PNG: `msedge --headless=new --screenshot` su un HTML che incorpora l'SVG (nessun cairo su Windows).
  Non c'e' ancora un'icona nel repository GitHub (non creato).

## v0.1.2 (2026-11-12): altri tipi per gli switch + prova nel browser interno su HA reale
- Switch -> light/fan/lock/siren/valve/cover (`fan.py`, `lock.py`, `siren.py`, `valve.py`, `cover.py`; `EXPOSURE_TYPES`
  in const). Semplici: acceso = aperta/sbloccata, spento = chiusa/bloccata, niente feedback (arriva in v0.2).
  Nel passo dei tipi la riga e' "Nome (entita' fisica)". 28 test OK.
- Provato su HA reale (riavviato da Claude con permesso di Marco): versione 0.1.2 caricata, entry Multipresa/Tavolo
  "loaded", icona visibile, wizard di creazione OK (testi senza UNCLOSED_TAG), sette opzioni nel menu tipi,
  entita' principale = nome dispositivo (`valve.zz_prova`), cambio tipo valve->cover OK (vecchia entita' rimossa),
  rimozione OK. Prova "ZZ Prova" creata su `switch.p2s_..._abilita_fotocamera` (senza nascondere ne' adottare) e poi eliminata.
- Comandi reali provati (con ok di Marco) su `switch.shellyplus1_441793d01d40` "Luce Ufficio": per switch, light,
  fan, siren, lock, valve e cover lo stato iniziale, l'accensione/apertura e lo spegnimento/chiusura hanno seguito lo
  switch fisico (7/7 OK); luce riportata spenta, prova eliminata (nessun avanzo nel registro).
- Non provato su HA reale: nascondi hardware, adozione, sostituzione dispositivo,
  interfaccia in italiano (il profilo era in inglese). L'icona della valvola copia quella della sorgente (mdi:video): da valutare.
- Nel pannello del browser interno i clic sui menu a tendina di HA sono inaffidabili: usare `javascript_tool` con
  `hass.callApi('POST','config/config_entries/flow',{handler:'swapproof',entry_id,source:'reconfigure'})`.

## Piano v0.2 (concordato con Marco 2026-11-12) e requisiti raccolti
Fasi: 0.2.0 motore + valvola con feedback/allarme; 0.2.1 cancello e portone; 0.2.2 luce composita; 0.2.3 specchi
light/cover/valve/number/select/event; 0.2.4 offset contatori energia. Una fase alla volta, con test, copia e prova su HA.
Struttura scelta: le "ricette" stanno in `entry.data["recipes"]` (i `roles` restano solo specchi); un controller per ricetta
(`actuator.py`) segue le sorgenti, ha i timer e alimenta le entita'; entita' valve + binary_sensor problema.

**0.2.0 fatta (2026-11-12): valvola con feedback.** `actuator.py` (`ValveController`: stato aperta/chiusa/in apertura/in
chiusura/sconosciuta da switch di comando + sensori "aperta"/"chiusa" facoltativi, timer `async_call_later`, allarme con
motivo `not_opened`/`not_closed`, un nuovo comando azzera l'allarme), `valve.py` (`FeedbackValve`), `binary_sensor.py`
(`ValveProblem`, device_class problem), wizard: nel primo passo scelta "Cosa vuoi creare?" (copia / valvola), passo `valve`,
Riconfigura -> "Impostazioni della valvola" (`recipe_settings`; il menu dipende da cosa contiene il dispositivo).
36 test OK (8 nuovi con orologio finto). Copiata su `\\homeassistant\config` ma **HA non ancora riavviato ne' provato**.
Idee rimaste fuori: stop esplicito, reset manuale dell'allarme, avviso in Riparazioni (domanda 2 del piano senza risposta).
Prova reale (con ok di Marco) su `switch.valvolaacquasanitaria` + `binary_sensor.valvola_acs_ingresso` (on = aperta, nessun
sensore "chiusa"): dopo riavvio HA 0.2.0 caricata, stato iniziale chiusa (off/off), apertura **~60 s** (59,9), chiusura
**~269 s** (4 min 29: valvola a ritorno a molla?). Tempi consigliati con margine 50%: apertura 90 s, chiusura 400 s.
Una sola misura. Allarme NON scattato in reale (nessun tempo superato), provato solo nei test. Il test ha rivelato che
ripetere lo stesso comando in corsa faceva ripartire il conto del tempo: corretto (ora riparte solo con comando diverso
o dopo un allarme; test dedicato). Fix copiato su HA ma HA non riavviato dopo. Prova "ZZ Valvola" eliminata, valvola
lasciata chiusa (off/off).
Creato su richiesta di Marco il dispositivo definitivo **"Valvola ACS"** (comando `switch.valvolaacquasanitaria`, sensore
"aperta" `binary_sensor.valvola_acs_ingresso`, 90 s apertura / 400 s chiusura, hide on): entita' `valve.valvola_acs_2` e
`binary_sensor.valvola_acs_problema`. L'ID ha il `_2` perche' `valve.valvola_acs` e' gia' un helper `switch_as_x` che avvolge
lo stesso switch (Marco lo usa nelle sue automazioni). Manca l'**adozione** per le ricette (il motore non puo' ancora
prendersi l'entity ID esistente e spostare l'helper in `_hw`): proposta a Marco come prossimo passo.
**0.2.1 (2026-11-12): adozione per le ricette.** `adoption.py` (`async_adopt_recipe`/`async_unadopt_recipe`), campo
`adopt_entity` (valvola esistente) nel passo `valve` e in `recipe_settings` (solo se non gia' adottata), restituzione
dell'ID alla rimozione con ripristino; incluso anche il fix del conto del tempo. 38 test OK. Su HA reale (riavviato con ok
di Marco): `valve.valvola_acs` ora e' SwapProof (closed), l'helper `switch_as_x` e' diventato `valve.valvola_acs_hw`,
allarme spento, valvola fisica non comandata (off/off). Il helper `_hw` resta attivo e visibile (decidere se nasconderlo).
Prova reale dell'allarme (con ok di Marco), tempi temporanei 5/5 s: apertura -> allarme `not_opened` dopo 5,0 s con valvola
"unknown", sensore "aperta" a 60,0 s dopo il comando -> allarme spento e valvola "open"; chiusura -> allarme `not_closed`
dopo 5,0 s, sensore spento dopo 9,1 s -> allarme spento e valvola "closed". Tempi poi rimessi a 90/400 s (verificato).
NOTA sui tempi: la chiusura reale e' stata **269 s** nel primo ciclo (valvola accesa ~114 s) e **9 s** nel secondo (accesa
~71 s): molta variabilita', ipotesi attuatore termico o altro; 400 s resta un limite prudente. Misurare ancora prima di
stringere. Apertura sempre ~60 s (59,9 e 60,0).
**Serie di 4 cicli reali (2026-11-12, tempi 90/400, attesa da aperta 54/10/120/0 s):** apertura 60, 94, 95, 95 s;
chiusura 9, 9, 11, 10 s. L'attesa da aperta NON influisce sulla chiusura. La chiusura da 269 s del primo ciclo non si e'
ripetuta (outlier: primo movimento dopo lungo inutilizzo?). L'apertura e' passata da ~60 s a ~95 s dal secondo ciclo
della serie (causa ignota). Il limite di 90 s era troppo stretto (falso allarme): impostati **apertura 150 s, chiusura 300 s**
(verificato). Valvola lasciata chiusa (off/off), allarme spento.

**0.2.2 (2026-11-13): cancello e portone a impulso senza feedback — scritta e testata, NON ancora provata su HA reale.**
Risposte di Marco: oggi nessun segnale di fotocellule/aperto/chiuso ma **ingressi predisposti** (sensori facoltativi che
correggono la stima; il piu' probabile in futuro sara' il "chiuso"); impulso in corsa = si ferma; pulsanti di
risincronizzazione sì; pedonale con tempo proprio. Implementato in `timed_cover.py` (`TimedCoverController`: stima
posizione dai tempi; gate = apertura -> pausa -> chiusura automatica fatta dal cancello, un impulso in pausa blocca e un
altro chiude; door = apre e resta aperto; impulso = switch acceso e spento dopo `pulse_time`; fotocellule interrotte
congelano pausa e chiusura; sensori aperto/chiuso forzano la stima; dopo riavvio parte da chiuso), entita': `cover`
(device_class gate/garage, assumed_state, attributi `phase`/`estimated`), pulsanti "Apertura parziale", "Segna come
chiuso", "Segna come aperto". Wizard: primo passo con quattro ricette (copia, valvola, cancello, portone), passi `gate`/`door`,
`recipe_settings` generico per tipo, adozione di un `cover` esistente. 50 test OK (orologio finto `freezer`).
Bug trovato dai test: due metodi `async_stop` nello stesso controller (lo scarico non fermava i timer): il comando e'
ora `async_stop_motion`. Attenzione ai test con `freezer`: `asyncio.sleep` non termina mai (`_pause_between_pulses` si
sostituisce con un no-op), e a fine prova vanno scaricate le entry (fixture autouse).
Provato su HA reale (riavviato da Claude con ok di Marco, 2026-11-13): 0.2.2 caricata, passo `gate` con tutti i campi, cancello
di prova creato su `switch.shellyplus1_441793d01d40` SENZA dare impulsi (cover gate `assumed_state`, `phase`/`estimated`,
pulsanti "Segna come chiuso/aperto" funzionanti), poi eliminato. Impulsi reali, fotocellule, pedonale e portone NON provati.
Da fare con Marco: scegliere gli switch reali (NIENTE comandi reali al cancello
senza ok esplicito (candidati: `switch.pedonale`, `switch.apertura`, `toggle_sud`, `partial_opening_sud`, ...).

**0.2.3 (2026-11-13):** `pulse_time` = 0 significa "l'impulso (1 s) lo produce gia' lo Shelly": SwapProof accende lo switch e non
lo spegne (gap tra due impulsi = max(pulse_time,1)+0,5 s). 51 test OK. HA riavviato con ok di Marco; creato il dispositivo
**"Cancello"** (`cover.cancello`, `button.cancello_apertura_parziale`, `..._segna_come_chiuso`, `..._segna_come_aperto`):
comando `switch.apertura`, pedonale `switch.pedonale`, `pulse_time` 0, tempi PROVVISORI apertura 20 / pausa 30 / chiusura 20 /
pedonale 8-8 s, hide off, nessuna adozione (non esistono altri cover). NESSUN impulso ancora dato. Per la prova dal vivo (Marco
a casa la sera del 2026-11-13): `tools/PROVA_CANCELLO.md` (procedura) e `tools/cronometro_cancello.html` (cronometro da telefono).
Claude annuncia ogni impulso e aspetta il "vai" di Marco.

**0.2.4 (2026-11-13):** `set_cover_position` sulla cover del cancello (solo se c'e' lo switch del pedonale): 0 = chiudi,
1..`partial_position` (default 50, configurabile) = pedonale (una sola anta), oltre = apertura completa; `current_position`
stimata 0 / partial_position / 100 (None se fermo a meta'). Icone dei pulsanti: `mdi:walk` (apertura parziale),
`mdi:gate` e `mdi:gate-open` (segna chiuso/aperto). Le cover non hanno i preset in HA (verificato in `CoverEntityFeature`).
54 test OK, copiata su `\\homeassistant\config`, MA HA NON riavviato: il riavvio e' stato negato dal sistema di permessi
(servira' il via libera di Marco o un riavvio fatto da lui). Il dispositivo "Cancello" esistente usa il default 50 senza modifiche.

**0.2.5 (2026-11-13): solo testi.** Su richiesta di Marco il passo `recipe_settings` e la voce di menu sono ora "Impostazioni del
dispositivo / Device settings" (prima "Impostazioni della valvola": il passo e' comune a valvola, cancello e portone); testo del
passo generico (i tempi della valvola sono limiti dell'allarme, quelli di cancello/portone sono tempi di movimento); adozione del
cancello/portone parla di "cover" (prima "valvola"); `same_entity` generico; descrizione del cancello cita lo slider di
posizione; tolte le etichette `pause_time`/`photocell` dal portone. Copiata su HA, serve riavvio per vedere i testi nuovi.
Regola per il futuro: i passi condivisi tra ricette (come `recipe_settings`) devono avere testi generici.

**Tempi del Cancello impostati (2026-11-13, dal cronometro di Marco):** apertura 20,8 s, pausa 28,5 s (misure 28,3 e 28,6),
chiusura 20,9 s; pedonale apertura 16,2 s, chiusura 16,9 s (`partial_position` 50 resta nominale: il pedonale apre una sola
anta e impiega 16,2 s contro 20,8). Impostati dal reconfigure via flow API; nessun impulso dato da Claude.

**0.3.0 (2026-11-13): calibrazione dentro HA + allarme per cancello/portone. 69 test OK. Copiata su HA solo se indicato sotto.**
- `calibration.py`: `GateCalibration` (cancello/portone: a ogni evento l'utente preme "Calibrazione: segna"; il portone da'
  da solo l'impulso di chiusura al secondo "segna"; sessione "full" o "partial" col pedonale) e `ValveCalibration` (misura
  automatica con i sensori: ciclo completo, parte dal lato opposto allo stato attuale; limiti di allarme proposti = misura x 1,5,
  minimo +10 s). Stati (opzioni del sensore): idle, wait_open, wait_pause_end, wait_close_command, wait_closed,
  measuring_open, measuring_close, complete, error. Timeout sessione 600 s, per tratto della valvola 600 s.
  `Applica` scrive i `params` della ricetta e fa `async_schedule_reload` (la entry riparte coi tempi nuovi). Il pedonale
  applica solo i tempi parziali (non la pausa). Durante la calibrazione l'allarme e' sospeso (`controller.calibrating`).
- Entita' (per ricetta): pulsanti `calibration_start`, `calibration_start_partial` (se c'e' il pedonale), `calibration_mark`
  (non per la valvola), `calibration_cancel`, `calibration_apply` (categoria CONFIG) e sensore enum `calibration`
  (DIAGNOSTIC; attributi `kind`, `error`, `measured`, `to_apply`). unique_id `{entry}_{key}_cal_{kind}` / `_calibration`.
- Allarme cancello/portone (`ProblemSensor`, ex `ValveProblem`, chiave di traduzione ora `problem`): solo se c'e' almeno un
  sensore aperto/chiuso. A fine corsa stimata il sensore deve confermare entro `ALARM_MARGIN` = 5 s, altrimenti allarme
  `not_opened`/`not_closed`; rientra quando il sensore conferma o al comando successivo. Col pedonale si controlla solo il
  "chiuso". Nessun sensore = nessuna entita' di allarme.
- In inglese: `tools/gate_stopwatch.html` (cronometro da telefono) e `docs/CALIBRATION.md` (guida). Il cronometro in
  italiano resta in `tools/`. README aggiornato.
- Non fatto: con i sensori presenti la calibrazione del cancello potrebbe segnare gli eventi da sola; ora resta a mano.
  Non provata su HA reale (serve riavvio con ok di Marco, poi prova della sola parte "valvola": e' automatica ma muove la valvola).

**0.4.0 (2026-11-13): luce composita. 83 test OK, copiata su HA, NON ancora riavviata ne' provata su HA reale.**
Decisioni di Marco: caso 1 = uno switch di alimentazione + 1..N lampade dimmerabili, modo uniforme (stessa % su tutte) o a
cascata (la % e' sul totale, le lampade si accendono una dopo l'altra); caso 2 = 2..N lampade on/off che diventano una luce
dimmerabile a gradini (N lampade = N gradini da 100/N). Scelte mie confermate col "procedi": pesi facoltativi per lampada
(default uguali), niente colore/temperatura, accensione = switch -> attesa lampade disponibili (max `power_timeout` 15 s) ->
luminosita', spegnimento = solo togliere corrente; lo switch di alimentazione e' ammesso in tutti i modi.
- `composite_light.py`: funzioni pure `cascade_levels`, `steps_on_count`, `dim_percent` e `CompositeLightController`.
  Stato letto = media pesata dei livelli delle lampade; `is_on` = (switch acceso, se c'e') e almeno una lampada accesa,
  oppure sequenza di accensione in corso; ricorda l'ultima luminosita' (`last_percent`, default 100); turn_on senza valore
  a luce gia' accesa = nessun comando. Percentuali intere, minimo 1% per lampade accese (Shelly RGBW2: `brightness: 1`
  su 255 diventa 0% ma risulta "acceso").
- Ricetta `light_composite` (`RECIPE_LIGHT`), parametri `light_mode` (uniform/cascade/steps), `power_switch`, `lamps` (lista di
  ID interni), `weights` (salvati solo se diversi tra loro), `power_timeout`. Wizard: passo `light` e `recipe_settings`
  (testi generici); errori `no_lamps`, `lamps_need_lights`, `steps_need_two`, `weights_mismatch`, `same_entity`. Adozione
  dell'entity ID di una `light` esistente e nascondere le lampade fisiche funzionano come per le altre ricette.
- Entita': `CompositeLight` in `light.py` (color mode BRIGHTNESS, attributi `mode` e `lamp_levels`).
- Misure su `light.strip1..4` (Shelly RGBW2 in bianco, 2026-11-13, comandate con ok di Marco): risposta 40-160 ms con stato
  immediato; `turn_on` senza valore ripristina l'ultimo livello; comandi paralleli sulle 4 strisce senza sfasamento; cascata e
  uniforme tornano (media = totale). I sensori `strip*_power`/`energy` sono disabilitati: la potenza reale non e' stata misurata.
- Provata su HA reale (riavviato con ok di Marco, 2026-11-13 ~18:00): creato il dispositivo **"Strisce"** (`light.strisce`,
  cascata sulle 4 strisce, originali NON nascoste, `power_timeout` 15). 60% -> 100/100/40/0; 26% -> 100/4/0/0; 10% -> 41/0/0/0
  (10% diventa 26/255 = 10,2%); 100% -> tutte; spegni/riaccendi senza valore ricorda l'ultimo livello (anche 30% -> 100/19/0/0).
  Comandi in 50-170 ms, stato della composita = percentuale chiesta. Strisce rimesse spente. Non provato: switch di
  alimentazione con lampade reali (le strisce non ne hanno), modo a gradini su hardware vero, pesi. Il dispositivo "Strisce" e'
  ancora li': Marco decide se tenerlo o eliminarlo.

**0.5.0 (2026-11-13 sera): eventi esposti + effetti Alba/Tramonto/Avviso. 104 test OK; copiata su `\\homeassistant\config` (PowerShell robocopy, exit 3 = ok), NON riavviata (serve ok di Marco).**
Richieste di Marco: (1) dal pulsante del Shelly "Luce camera" (`event.luce_camera`, Shelly 1 `BCDDC27718C0`, ingresso
`momentary_on_release`: il click breve chiude/apre il relè da solo, il lungo non fa nulla in locale; gli eventi sono solo
`single` e `long`, niente "rilascio") voleva gestire il click lungo dalle automazioni -> SwapProof espone gli eventi, le
automazioni le fa lui. (2) effetti sulle luci (Alba per svegliarsi). (3) bianco caldo/freddo: vuole la temperatura colore nella
composita (v0.6): le luci originali (es. "Lampadario Ufficio") hanno lo slider della temperatura, la composita no.
- Eventi: `event.py` (`MirrorEvent`, specchio come gli altri `roles`, `Platform.EVENT` in `MIRROR_PLATFORMS`). Ripete solo gli scatti
  con orario piu' recente dell'ultimo visto: all'avvio e al ritorno da "non disponibile" lo stato vecchio NON e' uno scatto
  (visto dal vero: dopo il riavvio del Shelly `event.luce_camera` ricompare con l'orario del click vecchio). Nome ruolo di default
  dal device_class (button -> "Pulsante"). Gli eventi non sono mai l'entita' principale (`ensure_main` li salta, cosi' la luce
  composita non perde il nome). Wizard: voce "Eventi esposti" nel menu Riconfigura per tutti i dispositivi (`async_step_events`:
  elenco a spunta degli eventi dei dispositivi fisici usati + scelta libera; toglierne uno elimina l'entita'), e passo
  `new_events` alla fine della creazione di una ricetta se i dispositivi usati hanno eventi (default vuoto).
  `change_types` si mostra solo se c'e' uno switch tra i ruoli.
- Effetti (`composite_light.py`): `effect_list` = Alba/Tramonto/Avviso, attributo `effect` = in corso. Task in background
  (`async_create_background_task`; nei test `async_block_till_done` NON lo aspetta: usare `asyncio.sleep(0)` + freezer + `async_fire_time_changed`).
  Attese via `async_call_later` (segue l'orologio finto). Alba: 1% -> livello finale (param `sunrise_level` o `brightness`
  della chiamata) in `sunrise_minutes`, passi di almeno 2 s, passa `transition` alle lampade (HA lo ignora se non supportato);
  Tramonto: dal livello attuale a 1% poi spegne, `last_percent` resta quello di prima; Avviso: `alert_flashes` volte 100%/0 (0,4 s
  l'uno) poi ripristina il livello o spegne (con switch: lo accende e lo toglie). Qualsiasi turn_on con valore / turn_off ferma
  l'effetto (turn_on senza valore a luce accesa no); lo switch spento o lampade non disponibili lo ferma da solo. Parametri
  nuovi: `sunrise_minutes`(15) `sunrise_level`(100) `sunset_minutes`(15) `alert_flashes`(3), nel passo `light` e `recipe_settings`.
- Riavviata HA con ok di Marco (2026-11-13 ~19:35): 7 voci caricate, nessun errore nel registro, effetti visibili.
  PROVATO dal vero con Marco presente: (1) evento esposto `event.lampadario_pulsante_camera_da_letto` (da `event.luce_camera`):
  il click lungo di Marco e' arrivato come `long` con lo stesso orario dell'originale; allo start lo stato era `unknown`
  (il vecchio click delle 18:15 non e' stato ripetuto). (2) Alba da 1 minuto (durata messa temporaneamente a 1, poi rimessa a 15):
  partita a ~19:46:02 dal livello 29%, 80% a :47, 90% a :52, 97% a :57, 100% a 19:47:02, attributo `effect` tornato `None`,
  luce rimasta accesa al 100% (era al 29%). Non provati dal vero: Tramonto, Avviso, interruzione manuale, perdita di corrente.
  L'ultimo clic dello Shelly puo' tagliare corrente e fermare l'effetto (voluto).
- Il dispositivo "Lampadario" di Marco (`light.lampadario_camera_da_letto`): cascata/uniforme sulle 4 strisce con switch di
  alimentazione `switch.lucecamera`. L'automazione "Gestione Camera" comanda ancora `light.lampadario_camera` (non esiste piu':
  non fa nulla); la sistema Marco, che usera' gli eventi.
- Prossimi: v0.7 effetti colorati (alba colorata, arcobaleno, fuoco...) e Respiro/Candela/Onda/Via di notte.

*(2026-11-13 notte: Marco ha gia' cancellato il dispositivo di prova "Strisce" e non serve piu' `cancello2`; verificato: nessuna entita'
`light.strisce` nel registro. La voce "Lampadario" camera e' quella che era "Strisce", rinominata e in uso.)*

**0.7.0 (2026-11-13 notte): una sola ricetta `pulse_cover` al posto di cancello e portone. 119 test OK. Copiata su HA, NON riavviata
(il consenso al riavvio di Marco valeva solo per la 0.6.0: chiedere di nuovo).**
Decisione di Marco: fase A del piano "cover a impulso unica" fatta; la fase B (tapparelle/tende con motore a posizione) rimandata:
non ha tapparelle/tende motorizzate domotizzate, quando ci saranno si provera' (con Shelly in modalita' tapparella basta uno
specchio di `cover`).
- `const.py`: `RECIPE_PULSE_COVER = "pulse_cover"`, `TIMED_RECIPES = (pulse_cover,)`, `P_AUTO_CLOSE` (secondi da aperto, 0 = nessuna
  chiusura automatica: sceglie il comportamento gate/door del motore, `TimedCoverController.mode`), `P_COVER_CLASS` (gate, garage,
  door, window, shutter, awning, blind, curtain; `DEFAULT_COVER_CLASS` gate), `CONFIG_VERSION = 2`. `RECIPE_GATE`/`RECIPE_DOOR`/
  `P_PAUSE_TIME` restano solo per la migrazione.
- `migrate.py` (`migrate_recipe`) e `async_migrate_entry` in `__init__.py` (versione 1 -> 2; versioni piu' nuove: rifiutate, dati
  intatti): `gate_timed` -> `pulse_cover` con `auto_close = pause_time`, classe `gate`; `door_timed` -> `auto_close 0`, classe `garage`.
  Chiave della ricetta e `unique_id` non cambiano, quindi gli entity ID restano. Il Cancello di Marco avra' `auto_close` 28,5 s.
- Wizard: un passo `pulse_cover` (sostituisce `gate`/`door`), selettore `cover_class`, fotocellule per tutti; le impostazioni
  (Riconfigura) hanno gli stessi campi. Calibrazione: la pausa misurata si salva in `auto_close` e la sequenza gate/door dipende da `auto_close`.
- Backup prima del riavvio: copia di `\\homeassistant\config\.storage\core.config_entries` come `core.config_entries.pre-0.7.0`
  (stessa cartella, NON metterla nel progetto: contiene i token di tutta HA).
- Riavviata HA con ok di Marco (2026-11-13 notte): 7 voci caricate, nessun errore SwapProof nel registro; tutte a versione 2;
  Cancello = `pulse_cover`, `auto_close` 28,5, classe gate, `pause_time` sparito, open 20,8 / close 20,9 / pedonale 16,2; stessi
  10 entity ID (`cover.cancello`, pulsanti, `sensor.cancello_calibrazione`), cover `closed`, fase `closed`. Nessun impulso dato.
- Da fare: la prova dal vivo del cancello con Marco presente (tools/PROVA_CANCELLO.md).

**0.6.0 (2026-11-13 sera): temperatura e colore nella luce composita. 113 test OK. Marco ha gia' dato il consenso al riavvio.**
Richiesta di Marco dopo aver visto che `light.lampadario_ufficio` (composita, 1 lampada + switch) non ha lo slider della
temperatura che ha l'originale `light.lampario_ufficio` (Shelly, 2700-6500 K): "anche bianco caldo e freddo", e colore.
- Nessuna impostazione nel wizard: la composita offre cio' che hanno in comune TUTTE le lampade (`Capabilities` in
  `composite_light.py`): `color_temp` se tutte hanno `color_temp` (campo = max dei minimi .. min dei massimi; se non si
  sovrappongono niente temperatura), `hs` se tutte hanno un modo colore (hs/rgb/rgbw/rgbww/xy); altrimenti `brightness`.
  Gli switch (modo gradini) non hanno colore.
- Le capacita' di ogni lampada si ricordano (`_lamp_caps`) anche quando non risponde, e `CompositeLight` ora e' `RestoreEntity`:
  all'avvio con lo switch spento (lampade non disponibili) riprende `supported_color_modes` e min/max kelvin dall'ultimo stato
  (`restore_capabilities`). Nei test lo stato salvato va messo in `last_states_by_entity_registry_id` (non `mock_restore_cache`).
- Comandi: `async_turn_on(percent, color)` con `color = ("ct", K)` o `("hs", h, s)`; solo colore a luce accesa = luminosita'
  invariata e lampade spente non toccate; una lampada che si accende prende il colore chiesto o l'ultimo (`last_color`, ricordato dalla
  prima lampada accesa); dopo aver dato corrente con lo switch si rimanda l'ultimo colore a tutte (le lampade ripartono dal default).
  Anche Alba/Avviso dopo la corrente rimettono l'ultimo colore. `color_mode`/`color_temp_kelvin`/`hs_color` letti dalla prima lampada accesa.
- Riavviata HA (consenso di Marco, ~20:15): 7 voci caricate; `light.lampadario_ufficio` mostra `color_temp` 2700-6500 K (ripreso
  dalla lampada reale, `light.lampario_ufficio`), camera e faretti restano a sola luminosita' (strisce senza temperatura).
  PROVATO dal vero con Marco presente (ok esplicito, un comando alla volta): la luce era SPENTA, `turn_on color_temp_kelvin=4500`
  dalla composita l'ha accesa (switch -> lampada -> luminosita' 145/255) con 4500 K su composita e originale in ~2,5 s;
  poi 6000 K e 2700 K, luminosita' invariata e originale sempre uguale alla composita. La luce e' rimasta accesa a 2700 K, 145/255
  (prima era spenta). Non provati dal vero: colore RGB (nessuna lampada a colori collegata), ripristino del colore dopo stacco
  di corrente, effetti con la temperatura.

Requisiti cancello/portone (Marco), per la 0.2.1:
- Cancello: nessun contatto di feedback. Un impulso comanda l'apertura; dopo N s e' aperto, pausa N s, poi riparte da solo la
  chiusura. Se le fotocellule vengono interrotte i tempi si allungano. Un impulso durante una sequenza in corso (es. in
  pausa) **blocca** l'azione (resta com'e'); per farlo chiudere serve un altro impulso.
- Portone sezionale: un impulso apre e resta aperto, un altro impulso chiude. Il tempo di apertura e' molto minore di
  quello di chiusura. Nessuna fotocellula.
- Da chiarire prima di scrivere: come arriva l'info delle fotocellule (un ingresso Shelly?), cosa significa "blocca"
  (l'impulso viene ignorato oppure ferma il cancello?), se serve un'opzione "apertura consentita" (domanda 1 e 2 del piano
  senza risposta). Candidati reali visti in HA: `switch.pedonale`, `switch.apertura`, `switch.toggle_sud`,
  `switch.partial_opening_sud`, `switch.toggle_ovest`/`partial_opening_ovest` (Shelly Uni): NON comandare senza ok di Marco.

**0.8.0 (2026-11-16): dispositivo CarRemote. 28 test nuovi in `tests/test_carremote.py` (147 in tutto: 146 passano, 1 vecchio fallisce per la versione di HA, vedi sotto), NON copiata su `\\homeassistant`, NON provata su HA reale.**
Richiesta di Marco: l'app Android CarRemote (cartella `carremote-app/` della stessa repository, v0.5.0) manda a HA nomi e ID dei suoi pulsanti, solo da copiare nelle
automazioni; niente webhook funzionanti registrati da SwapProof. Decisioni di Marco: HA si mette in attesa 10 minuti con un pulsante; poi si preme
Sincronizza nell'app; gli ID si vedono nell'area collegata del dispositivo per 1 ora o fino al riavvio; sensore dell'ultima sincronizzazione.
- Ricetta `carremote` (`RECIPE_CARREMOTE`, parametro `sync_id` = 48 caratteri esadecimali generati dal wizard e mostrati nel passo `carremote`;
  Riconfigura -> Impostazioni del dispositivo -> `carremote_settings` mostra l'ID e permette di rigenerarlo). `carremote.py`: `parse_payload`
  (1-50 pulsanti, nome <= 60 con doppioni numerati, ID senza spazi <= 300, icona `[a-z0-9-]` -> `mdi:`) e `CarRemoteController`.
- Il webhook di sincronizzazione esiste **solo durante l'attesa** (`webhook.async_register` al pulsante, `async_unregister` alla prima
  sincronizzazione riuscita o dopo 600 s). Fuori attesa HA risponde 200 a corpo vuoto (comportamento di HA per i webhook non registrati):
  l'app riconosce "in attesa" solo da `{"carremote":"ok","received":N}`. Payload non valido: 400, l'attesa resta aperta.
- Entita': `button` Sincronizza, `binary_sensor` In attesa degli ID (attributo `until`), `sensor` Ultima sincronizzazione (timestamp, `RestoreEntity`;
  attributi `buttons`, `ids_expire_at`) e un `sensor` per pulsante (`CapturedButtonSensor`: nome = pulsante, **stato = ID**, attributo
  `webhook_path`). Unique id `{entry}_{key}_btn_{generazione}_{indice}`: la generazione cambia a ogni sincronizzazione, cosi' vecchi e nuovi sensori non si incontrano;
  i vecchi vengono tolti (entita' + registro) prima di aggiungere i nuovi, e l'entity ID resta pulito (niente `_2`).
- Scadenza 3600 s (`async_call_later`), scarico della entry e avvio (`async_start` toglie dal registro i sensori rimasti): in tutti i casi si chiama
  `recorder.purge_entities` (`keep_days` 0) sugli entity ID tolti, se il servizio esiste, tramite `async_at_started`. Gli ID NON finiscono mai in `entry.data`.
- `manifest.json`: `dependencies: ["webhook"]`, versione 0.8.0. Traduzioni en/it per wizard, entita' e opzione "CarRemote".
- Guida: `docs/CARREMOTE.md`.
- **Ambiente di test**: il venv `fuori progetto` non c'era piu'; rifatto nella cartella temporanea della sessione con
  `pytest-homeassistant-custom-component==0.13.375` e **HA 2026.10.4** (quella che il plugin installa da solo). Per usare 2026.11.1 come da README
  serve anche `httpx2==2.14.0` (richiesto dai metadati di HA 2026.11.1) e l'installazione di quel pacchetto non e' stata autorizzata: non fatta. Con 2026.10.4
  fallisce un solo vecchio test (`test_capabilities_survive_a_restart_with_the_lamps_without_power`: `StoredState.__init__()` ha un argomento in meno), cioe'
  e' una differenza di versione di HA, non del codice nuovo. Da riprovare con 2026.11.1.
- Provato che i test sanno fallire: tolta la chiusura dell'attesa -> fallisce; scadenza di 1 ora allungata -> fallisce.
- Da fare con Marco, solo con il suo ok: copiare su `\\homeassistant\config` (PowerShell robocopy), riavviare HA, creare il dispositivo CarRemote,
  scrivere l'ID di sincronizzazione nell'app e provare una sincronizzazione vera (nessun comando a dispositivi reali).
- 2026-11-16: 0.8.0 copiata su `\\homeassistant` e dispositivo creato da Marco; il wizard non mostrava l'ID perche' il browser aveva le traduzioni
  vecchie in cache (serve Ctrl+F5 dopo aver aggiornato l'integrazione).

**0.9.0 (2026-11-17): QR di sincronizzazione. 4 test nuovi (151 in tutto: 150 passano, stesso vecchio fallimento), NON ancora copiata su HA.**
- `image.py` (nuova piattaforma `Platform.IMAGE` in `const.PLATFORMS`): entita' `CarRemoteQr` ("QR di sincronizzazione", unique_id `{entry}_{key}_qr`), PNG generato
  una volta con `segno` in un executor (`carremote.render_qr_png`); testo `carremote://sync?id=<ID>[&server=<url esterno>]` (`carremote.qr_text`). Il server c'e' solo
  se HA ne conosce uno esterno (`get_url(allow_internal=False, allow_ip=False)`), altrimenti solo l'ID. Il QR cambia quando si rigenera l'ID (la entry si ricarica).
- `manifest.json`: `requirements: ["segno==1.6.6"]` (solo Python, HA lo installa al riavvio), versione 0.9.0. Traduzioni en/it della entita' immagine.
- Il QR contiene l'ID di sincronizzazione, che gia' si legge in Riconfigura: stessa riservatezza. L'immagine e' visibile a chi ha accesso a HA.
- App CarRemote 0.7.0: tasto "Inquadra il QR" (ZXing, `IntentIntegrator`) nelle impostazioni + link `carremote://sync` aperto dalla fotocamera (`SyncLinkActivity`).
- Per attivarla: copiare, riavviare HA (installa segno), Ctrl+F5 nel browser.

## Stato al 2026-11-18 (risposte di Marco al riepilogo dei punti aperti)
- SwapProof 0.9.0 e' su `\\homeassistant\config` (verificato) e in uso; tutte le voci a versione 2.
- **Cover a impulso (Cancello): provata dal vivo da Marco, funziona tutto, calibrazione compresa.** Le fotocellule le deve ancora
  verificare lui (fattibilita' elettrica): finche' non ci sono, nessuna prova.
- **Tramonto e Avviso: "sembrano funzionare"** (Marco fara' altri test). Colore RGB: solo test, le lampade a colori arriveranno.
- Backup `core.config_entries.pre-0.7.0` su HA: cancellato (Marco, 2026-11-18). `valve.valvola_acs_hw`: Marco vuole che sia **nascosta**.
- Automazione "Gestione Camera": Marco aveva detto "vai", ma il 2026-11-18 l'ha gia' riscritta lui (trigger sul pulsante, azioni ancora
  vuote): NON toccata, per non sovrascrivere il suo lavoro. Click lungo = "luce notturna" (scelta di Marco, 2026-11-18): creata un'automazione
  SEPARATA `automation.camera_luce_notturna_click_lungo` (id 1795028656372): al `long` di `event.lampadario_pulsante_camera_da_letto`
  (non da unavailable/unknown) accende `light.lampadario_camera_da_letto` a `input_number.bedroomnightlight` (1%). PROVATA dal vivo
  (2026-11-18 ~19:05, click di Marco): click breve = il Shelly ha dato corrente e le strisce sono tornate al 3% di prima; click lungo ->
  l'automazione e' partita in 2 ms e ha portato le 4 strisce all'1%; secondo click lungo = stesso risultato. `valve.valvola_acs_hw` nascosta il 2026-11-18 (registro entita', hidden_by user).
- Test: ora **151 test OK con HA 2026.11.1** (il test che falliva sulla 2026.10.4 era solo una differenza di versione di HA; serve anche
  `segno==1.6.6` nel venv di prova). Venv di prova: nella cartella temporanea della sessione, fuori progetto.
- Repository GitHub: Marco ha detto "vai" (un solo repo con SwapProof e `carremote-app`), creato **privato** `bigurka/ha-swapproof`
  (nome gia' nei link del manifest); renderlo pubblico e' una scelta a parte (prima togliere gli indirizzi IP dagli esempi e rileggere
  HANDOFF). hassfest e validazione HACS girano su GitHub (workflow inclusi).
- **App CarRemote: chiusa** (Marco, 2026-11-18: "tutto ok", salvo nuove funzionalita').

## Non fatto / non verificato
- Fotocellule del cancello: da verificare l'elettrica (Marco). Colore RGB e effetti colorati (alba colorata, arcobaleno, fuoco...),
  poi Respiro/Candela/Onda/Via di notte: in programma, nessuna data.
- Specchi light/cover/valve/number/select, compensazione contatori energetici (offset), media_player, climate: in programma.
  Tapparelle/tende: rimandate (nessun hardware da provare; con Shelly in modalita' tapparella basta uno specchio di cover).
- Nessuna icona/brand ancora oltre a quella gia' scelta (v15).

## Note tecniche
- Il collegamento sorgente usa l'ID interno del registro entità (sopravvive ai rinomini).
- Adozione: la fisica viene rinominata `<id>_hw`, poi la logica prende l'ID; poi attesa che lo stato sia libero.
- Nessun listener di aggiornamento sulla config entry: i flussi usano `async_update_reload_and_abort`.
- Test: `python run_tests.py` (stub Windows + HA importato prima di pytest); ambiente: plugin 0.13.375 + HA 2026.11.1 `--no-deps`. 104 test OK (2026-11-13; `-p no:sugar`).
- HA 2026.11: `device_registry.async_get_device` è deprecato (errore nei test): usare `async_get_device_by_identifier(identifier, config_entry_id)`.

## 0.9.1 (2026-11-25): pulsanti grigi dopo il riavvio
- Bug visto da Marco su Cancello Ovest: i pulsanti (calibrazione, parziale, segna aperto/chiuso; anche valvola) restavano
  `unavailable` se il rele' di comando arrivava dopo l'avvio di HA. `TimedButton` e `CalibrationButton` non ascoltavano il
  controller. Corretto in `button.py`; test `test_recipe_buttons_follow_command_that_arrives_late` (gate e valvola). 153 test OK.
- Venv di prova ricreato (la pulizia dei temporanei aveva svuotato i vecchi): servono anche `httpx2==2.14.0` e `pyserial==3.5`.

## 0.9.2 (2026-12-02): ritardo prima di togliere corrente
- Richiesta di Marco: dove un relè alimenta una lampada smart, la riconnessione e' lenta, quindi un timeout prima di aprire il relè.
  Impostazione `power_off_delay` della luce composita, **in minuti** (0 = subito, come prima; max 1440; Marco pensa a valori come 500).
- Con ritardo e switch: lo spegnimento spegne le lampade e la luce risulta spenta subito; il relè si apre dopo il ritardo
  (`CompositeLightController.sync_power_cut`, timer con `async_call_later`). Riaccendere prima annulla il taglio e non c'e' attesa
  di riconnessione. Lampada accesa a mano = nessun taglio. Vale anche per Tramonto/Avviso (fine effetto).
- Orario del taglio nell'attributo `power_off_at` della luce, riletto al riavvio di HA (se gia' scaduto taglia subito).
- 159 test OK (6 nuovi); controllato che falliscono con il ritardo azzerato.
