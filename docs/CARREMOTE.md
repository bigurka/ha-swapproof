# CarRemote in SwapProof (v0.8)

Il dispositivo **CarRemote** riceve dall'app Android *CarRemote* i nomi e gli ID dei suoi pulsanti,
**solo per poterli copiare** nelle automazioni di Home Assistant (trigger "Webhook"). Non comanda
nulla e non registra webhook funzionanti: le automazioni restano quelle che scrivi tu.

## Installare e creare il dispositivo

1. Impostazioni → Dispositivi e servizi → SwapProof → **Aggiungi**.
2. Dai un nome (es. "CarRemote") e come tipo scegli **CarRemote**.
3. Il passo successivo mostra l'**ID di sincronizzazione**. Scrivilo nell'app, una volta sola:
   Impostazioni → *Sincronizzazione con Home Assistant* → "ID del webhook di sincronizzazione".
   (L'app usa anche il campo *Server*, già impostato.)
   Per rivederlo o cambiarlo: Riconfigura → *Impostazioni del dispositivo* → spunta "Rigenera".

### Con il QR code (v0.9)

Il dispositivo ha un'immagine **QR di sincronizzazione**. Aprila da HA (scheda del dispositivo → immagine)
e, nell'app CarRemote 0.7, tocca il tasto del **QR** accanto a Sincronizza e inquadrala: ID (e server, se
HA conosce il suo indirizzo esterno) vengono compilati dopo una conferma. Anche la fotocamera normale del
telefono, che apre il link `carremote://sync?...`, porta all'app (se le impostazioni non sono protette).
Il QR contiene l'ID di sincronizzazione: non condividerne gli screenshot.

## Sincronizzare

1. In HA premi **Sincronizza** sul dispositivo CarRemote. Il sensore **In attesa degli ID** si accende
   per **10 minuti**.
2. Nell'app: Impostazioni → **Sincronizza con Home Assistant** → conferma.
3. Compaiono nel dispositivo un sensore per ogni pulsante dell'app. Il **nome** è quello del pulsante e lo
   **stato è l'ID** da copiare (l'attributo `webhook_path` ha il percorso completo, `/api/webhook/ID`).
   Il sensore **Ultima sincronizzazione** segna data e ora.
4. La finestra si chiude da sola alla prima sincronizzazione riuscita, o dopo 10 minuti.

## Quanto restano gli ID

- **1 ora** dopo la sincronizzazione, oppure fino al **riavvio di Home Assistant** (o alla ricarica
  dell'integrazione): poi i sensori spariscono dal registro.
- Gli ID **non sono mai scritti nella configurazione** di SwapProof: stanno solo in memoria.
- Quando spariscono SwapProof chiede al *recorder* di cancellare anche la **cronologia** di quei sensori
  (servizio `recorder.purge_entities`), altrimenti gli ID resterebbero nel database. Se il recorder non è
  attivo non c'è nessuna cronologia da cancellare.
- Finché sono visibili, gli ID si vedono da chiunque abbia un account in Home Assistant: copiali e lascia
  scadere.

## Cosa risponde il webhook di sincronizzazione

- Fuori dall'attesa non esiste: HA risponde `200` con corpo vuoto (è il comportamento di HA per qualsiasi
  webhook non registrato). L'app lo riconosce perché manca `{"carremote": "ok"}` e dice
  "Home Assistant non è in attesa".
- In attesa e JSON valido: `200` `{"carremote": "ok", "received": N}`.
- In attesa ma JSON non valido: `400` `{"carremote": "error", "reason": "..."}`; l'attesa resta aperta.

Formato inviato dall'app (mai il PIN né altre impostazioni):

```json
{"app": "carremote", "version": "0.5.0", "sent": "2026-11-16T10:00:00Z",
 "buttons": [{"name": "Cancello casa", "id": "…", "icon": "gate"}]}
```

Limiti: 1–50 pulsanti, nome fino a 60 caratteri (doppioni numerati: "Luce", "Luce 2"), ID senza spazi fino a
300 caratteri. Un ID che inizia con `http://` o `https://` è un pulsante su un altro server e resta com'è.

## Non provato su HA reale

Scritto e testato con HA di test (`tests/test_carremote.py`). Da provare dal vivo: creazione dal wizard,
tasto Sincronizza, arrivo degli ID dall'app, scadenza di 1 ora, cancellazione della cronologia, riavvio.
