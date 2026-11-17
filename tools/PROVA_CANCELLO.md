# Prova dal vivo del cancello (da fare con Marco presente)

Dispositivo SwapProof **"Cancello"**: `cover.cancello` + `button.cancello_apertura_parziale`, `button.cancello_segna_come_chiuso`, `button.cancello_segna_come_aperto`.
Comando principale `switch.apertura`, pedonale `switch.pedonale`. L'impulso (1 s) lo produce lo Shelly: SwapProof accende lo switch e basta (`pulse_time` = 0).
Tempi **provvisori**: apertura 20 s, pausa 30 s, chiusura 20 s, pedonale 8 s / 8 s. Servono le misure vere.

## Prima di cominciare
- Marco e' fisicamente davanti al cancello e lo vede. Area libera (auto, persone, animali).
- Cronometro da telefono: `tools/cronometro_cancello.html` (inviato in chat).
- Claude annuncia ogni impulso PRIMA di darlo e aspetta il "vai" di Marco. Un solo impulso alla volta.
- Se qualcosa non va: Marco usa il telecomando o il pulsante fisico. Poi "Segna come chiuso/aperto" per riallineare la stima.

## Ordine delle prove
1. **Misura del ciclo completo** (cancello chiuso): Claude dà `cover.open_cover`; Marco cronometra apertura, pausa, chiusura. Prendere nota.
2. **Pedonale**: `button.cancello_apertura_parziale`; cronometrare apertura parziale, pausa e chiusura.
3. **Blocco in pausa**: durante la pausa Claude dà `cover.stop_cover` (un impulso): il cancello deve fermarsi aperto e NON richiudersi. Poi `cover.close_cover` (un altro impulso): deve chiudersi.
4. **Arresto a meta'**: durante l'apertura `cover.stop_cover`; poi `cover.close_cover` (il cancello deve tornare indietro).
5. **Apri mentre chiude**: `cover.open_cover` durante la chiusura: due impulsi (ferma e riparti) → deve riaprire. (Verificare che la pausa tra i due impulsi basti per il cancello.)
6. Riallineamento: premere "Segna come aperto/chiuso" senza impulsi.
7. Con i tempi misurati: impostarli in Impostazioni del dispositivo e ripetere il punto 1 confrontando la stima con la realta'.

## Cose da guardare
- La stima in HA (`phase`: opening, pause, closing, closed, open_blocked, stopped) coincide con quello che fa il cancello?
- Un impulso in pausa blocca davvero la chiusura automatica del TUO cancello? (e' il comportamento descritto da Marco)
- Le fotocellule: oggi non ci sono segnali, quindi niente congelamento dei tempi.
- Dopo ogni prova: nota dei tempi in HANDOFF.md.
