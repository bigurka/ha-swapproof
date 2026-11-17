# CarRemote

App Android minimale per **aprire cancello, portone e accendere qualche luce di casa dall'auto o dal
telefono**, con al massimo **due tap**, tramite i **webhook di Home Assistant**.

Nata per un'autoradio Android 11 (JF Sound) dove l'app Companion di HA non gira (servizi Google e
WebView mancanti o vecchi). Usa solo viste Android semplici e richieste HTTP: niente WebView, niente
servizi Google, nessuna libreria esterna. Funziona anche sul telefono.

## Come si usa

- Schermata unica: riquadri con **icona e nome** (icone Material Design Icons, le stesse di HA).
  Tema chiaro (sfondo bianco, icone nere) o scuro (sfondo nero, icone bianche), come il sistema.
- Ogni pulsante ha il suo livello di sicurezza:
  1. nessuna conferma;
  2. **secondo tap** su un grande CONFERMA (vale solo dopo 0,35 s; scade dopo 7 s);
  3. **impronta, volto o PIN/schema del telefono** (finestra di sicurezza di Android); se il
     dispositivo non ha blocco schermo, ripiega sul secondo tap e lo dice;
  4. **PIN dell'app** (tastierino a 4-6 cifre, 5 errori = blocco di 30 s).
- Esito a tutto schermo: verde "Inviato" (si chiude da solo) oppure rosso con **RIPROVA**.

## Impostazioni (ingranaggio in alto a destra)

- **Server**: un solo indirizzo (`https://ha.tuodominio.it`). L'indirizzo di ogni pulsante e' questo
  + `/api/webhook/ID`, e l'app lo mostra sotto il campo ID.
- **ID del webhook** per pulsante: si puo' scrivere a mano (anche per rimettere quelli vecchi se si cambia
  telefono), **generare** (64 caratteri casuali, chiede conferma se ce n'e' gia' uno) e **copiare**. Un ID che
  inizia con `http://` o `https://` e' un indirizzo completo (per un pulsante su un altro server).
- **Icona** (tocca l'icona nella scheda: griglia di 38 icone), nome, sicurezza, "largo 2 colonne".
- **Disposizione**: orientamento Automatico / Verticale / Orizzontale; colonne (1-4) e righe (automatico o
  1-6) separate per verticale e orizzontale. Se i pulsanti superano le righe, la schermata scorre.
- **Mostra i nomi sotto le icone**: se spento i riquadri hanno solo l'icona, piu' grande.
- **Protezione per entrare nelle impostazioni**: nessuna, impronta/volto/PIN del telefono, oppure PIN dell'app
  (si sceglie qui; se il telefono non ha blocco schermo si ripiega sul PIN dell'app, e senza nessuno dei due si entra
  comunque per non restare fuori).
- **PIN dell'app**: imposta/cambia/rimuovi (non e' mai salvato in chiaro: solo SHA-256 con sale).
- **Copia / Incolla la configurazione** (testo JSON con gli ID, senza il PIN) per portarla su un altro dispositivo.
- **Esporta in un file (.txt) / Importa da un file** (selettore file di Android, nessun permesso; il contenuto e' JSON in chiaro, apribile con qualsiasi editor e incollabile a mano). L'importazione chiede conferma. **Condividi come testo** apre la condivisione di Android.
  La configurazione della v0.1 (indirizzi completi) si converte da sola.

## Webhook

L'app manda un `POST` con corpo `{}`; risposta 2xx = ok. Un solo secondo tentativo se la rete o il server
falliscono (mai su un errore 4xx). Usare `https://`; `http://` e' ammesso per la rete di casa. Le
automazioni su HA le crea Marco (trigger "Webhook", `allowed_methods: [POST]`, `local_only: false`).

## Compilare

```
set JAVA_HOME=C:\Program Files\Android\Android Studio\jbr
gradlew testDebugUnitTest assembleDebug
```

APK: `app\build\outputs\apk\debug\app-debug.apk` (copia pronta in `dist\`). minSdk 28, targetSdk 34.
Installazione: copiare l'APK e installarlo dai file, abilitando le origini sconosciute.
Le icone (`res/drawable/ic_mdi_*.xml`) vengono da `@mdi/svg` 7.4.47 (Apache 2.0).

## Impostazioni (v0.4.0)

Il tasto Impostazioni apre solo le impostazioni globali (server, elenco pulsanti, disposizione, PIN, protezione, file); ogni pulsante ha la sua schermata (nome, icona, ID, sicurezza, largo, su/giu, elimina). Barra fissa in basso sempre visibile (Indietro / Elimina). "Condividi come file" allega carremote-config.txt tramite il menu di Android (Bluetooth, app); toccando un .txt ricevuto e scegliendo CarRemote si apre ImportActivity (chiede conferma; non importa se le impostazioni sono protette).

## Sincronizzazione con Home Assistant (v0.5.0)

Per non copiare gli ID uno per uno nelle automazioni, l'app puo' mandarli a Home Assistant tramite
**SwapProof** (dispositivo *CarRemote*, vedi `../docs/CARREMOTE.md`):

1. In HA premi **Sincronizza** sul dispositivo CarRemote (resta in attesa 10 minuti).
2. Nell'app: Impostazioni -> **Sincronizza con Home Assistant**. Vengono inviati nome, ID e icona di
   ogni pulsante (mai il PIN, ne' le altre impostazioni). Se HA non e' in attesa l'app lo dice.
3. In HA compare un sensore per pulsante con l'ID come stato, visibile 1 ora (o fino al riavvio di HA).

Prima volta: scrivi nell'app il **webhook di sincronizzazione** (lo mostra SwapProof alla creazione del
dispositivo). Il campo fa parte della configurazione esportata/copiata.

Icone nuove (cucina, salotto, uscire e rientrare): 22, per un totale di 60.

## Novita' v0.6.0

- **Schermata principale**: via il titolo in alto a sinistra; in alto a destra ci sono il tasto **chiudi l'app** (X, chiude e toglie l'app dai recenti: utile sull'autoradio) e l'ingranaggio. Dalle impostazioni (Disposizione) si possono nascondere entrambi: con l'ingranaggio nascosto si entra nelle impostazioni **tenendo premuta la barra in alto** (o il tasto X). Senza pulsanti l'ingranaggio compare comunque. Se sono nascosti entrambi la barra si riduce a una striscia sottile.
- **Impostazioni solo icona**: tutti i pulsanti hanno solo l'icona (il nome compare tenendola premuta e per i lettori di schermo). Condividi e Salva in file sono **un solo pulsante** che chiede come procedere. PIN, file e appunti sono in riga.
- **Riordino con trascinamento** nell'elenco dei pulsanti (maniglia a destra o pressione prolungata); tolti su/giu' dalla schermata del singolo pulsante.
- Icona nuova: **lavastoviglie** (61 icone in tutto).

## Novita' v0.7.0: QR code per la sincronizzazione

Nelle impostazioni, accanto a Sincronizza, c'e' il tasto del **QR**: apre la fotocamera, inquadri l'immagine
*QR di sincronizzazione* del dispositivo CarRemote in Home Assistant (SwapProof 0.9) e l'app compila ID di
sincronizzazione ed eventualmente server, dopo una conferma. Il tasto manca se il dispositivo non ha la
fotocamera (autoradio): resta il campo a mano. Anche la fotocamera normale del telefono funziona: il QR e' un
link `carremote://sync?id=...&server=...` che apre l'app (non se le impostazioni sono protette).
Lo scanner e' ZXing (nessun servizio Google); l'app passa da circa 2,6 a 3,3 MB e chiede il permesso
fotocamera solo quando usi il tasto.

## Stato (v0.7.0)

Fatto: grafica nuova, server+ID, icone, griglia con orientamento, sicurezza per pulsante, ID generabile,
sincronizzazione con HA (v0.5.0).
23 test su un server HTTP finto e sulla logica (configurazione, migrazione, indirizzi, griglia, PIN).
**Provata dal vivo solo la v0.1 sul telefono di Marco**; la v0.2 (tema, griglia, impronta/PIN) non e' mai stata
vista su uno schermo. Vedi `HANDOFF.md`.
