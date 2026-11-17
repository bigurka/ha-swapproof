# CarRemote - passaggio di consegne (2026-11-16, v0.5.0)

Da leggere in una nuova chat per continuare il lavoro. Cartella: `carremote-app/` dentro la repository di SwapProof (`D:\claude\Domotica\SwapProof`).
Lingua con Marco: italiano. Regole: mostra il piano e aspetta "procedi" prima di eseguire; niente comandi
su dispositivi reali (cancelli, luci) senza il suo ok esplicito, uno alla volta e annunciato.

## Perche' esiste

Marco ha un'autoradio Android 11 della **JF Sound**: HA Companion si installa ma non parte (probabili cause:
WebView vecchio/assente, niente servizi Google, versione "full", app uccisa per la RAM). Gli bastano
**cancelli, portoni e qualche luce**, con **al massimo 2 tap** mentre guida; usa l'app anche sul telefono.
Il suo HA e' esposto con **reverse proxy diretto** (dominio DuckDNS, non VPN/Nabu Casa). Soluzione: app
nativa con pulsanti che lanciano **webhook** di HA (niente WebView).

## Stato

- v0.1.0 provata sul telefono di Marco (schermata e impostazioni si vedevano; webhook non ancora verificato dal vivo).
- v0.2.2 (questa): scritta, compila, 15 test JVM OK. **Mai vista su uno schermo.** Marco l'ha chiesta dopo aver
  visto la v0.1: grafica minimale bianco/nero con icone MDI, server unico + ID, ID generabile **e modificabile a mano**
  (se rompe il telefono reinserisce gli attuali), conferma con impronta/volto/PIN del telefono, griglia con
  righe/colonne/orientamento. Ha **rifiutato** il tasto "Copia automazione" (YAML): non rifarlo.

## Struttura (`app/src/main/kotlin/com/bigurka/carremote/`)

- `ButtonConfig.kt`: `ButtonConfig(name,id,icon,wide,security)`, `AppConfig`, `GridSpec`, `Security`, `Orientation`,
  `UrlBuilder` (server + `/api/webhook/` + id; un id che inizia con http e' un indirizzo completo), `ConfigCodec`
  (JSON v2; **migra la v1** con indirizzi completi: il server e' il prefisso comune, un altro server resta come id completo).
- `ConfigStore.kt`: SharedPreferences privato (chiave `config`, legge anche la vecchia `buttons`) + PIN (sale + SHA-256).
- `GridPlanner.kt`: dispone i pulsanti in righe (un largo occupa 2 colonne, se non entra va alla riga dopo).
- `PinHasher.kt`: hash del PIN, ID casuale (SecureRandom, 32 byte = 64 hex).
- `DeviceAuth.kt`: finestra di sicurezza di Android (framework `BiometricPrompt`, API 30: BIOMETRIC_WEAK|DEVICE_CREDENTIAL;
  API 29: device credential; API 28: non disponibile -> secondo tap).
- `MainActivity.kt`: tema, griglia (altezza righe = viewport/righe visibili, scorre se di piu'), orientamento
  (`requestedOrientation`), overlay conferma/invio/esito, tastierino PIN.
- `SettingsActivity.kt`: server, orientamento, colonne/righe, PIN, schede pulsante (icona a griglia, ID con Genera/Copia
  e anteprima dell'indirizzo, sicurezza, largo, su/giu/elimina), copia/incolla config. Salva in `onPause`.
- `Webhook.kt`: POST `{}`, timeout 4/5 s, un retry solo su rete/5xx, messaggi in italiano.
- `Ui.kt`, `IconNames.kt` + `res/drawable/ic_mdi_*.xml` (generate da `@mdi/svg` 7.4.47; 38 scelte + 4 di sistema),
  `res/values(-night)/colors.xml` e `themes.xml` (tema chiaro/scuro).
- Test: `app/src/test/.../CarRemoteTest.kt` (server HTTP finto, codec, migrazione, UrlBuilder, GridPlanner, PinHasher).
- Build: Gradle 9.1 (wrapper copiato da ShellyMobile), AGP 9.0.1, JDK di Android Studio. `gradlew testDebugUnitTest assembleDebug`.
  APK in `dist\CarRemote-0.2.2-debug.apk`.

## Aggiunte dopo la prima 0.2 (v0.2.1 e v0.4.0)

- `AppConfig.showNames` (default vero): se falso il riquadro ha solo l'icona; casella nelle impostazioni, sezione Disposizione.
- `SettingsLock` (none/device/pin) in `ConfigStore` (NON nella configurazione copiata/incollata): `MainActivity.openSettings()`
  chiede impronta/volto/PIN del telefono o il PIN dell'app prima di aprire le impostazioni (ingranaggio e pulsanti
  "IMPOSTAZIONI" dei messaggi). Il tastierino PIN ora e' generico: `showPinPad(titolo) { azione }`.

## v0.5.0 (2026-11-16)

- **Icone**: +22 in `IconNames.kt` e `res/drawable` (cucina: silverware-fork-knife, stove, fridge-outline, microwave, pot-steam,
  coffee, faucet, chef-hat; salotto: sofa, television, television-ambient-light, curtains, curtains-closed, fireplace, speaker,
  air-conditioner; uscire/rientrare: exit-run, logout, home-export-outline, login, home-import-outline, home-map-marker).
  Generate da `@mdi/svg` 7.4.47 (`range-hood` non esiste: al suo posto `pot-steam`). Un test controlla che ogni icona abbia il drawable.
- **Sincronizzazione con HA** (`Sync.kt`, `AppConfig.syncId`, sezione in `SettingsActivity`): POST al webhook di sincronizzazione
  con `{"app","version","sent","buttons":[{name,id,icon}]}`; solo i pulsanti con ID; mai PIN/server/syncId. `Webhook.send` ora
  restituisce anche il corpo: HA risponde **200 anche a un webhook non registrato** (corpo vuoto), quindi "in attesa" si riconosce solo da
  `{"carremote":"ok"}` (`Sync.isAck`). Conferma con finestra prima dell'invio.
- Lato HA: **SwapProof v0.8.0**, dispositivo CarRemote (`../docs/CARREMOTE.md`).
- Non provato dal vivo: sincronizzazione vera app -> HA; aspetto delle icone nuove nella griglia di scelta.

## v0.7.1 (2026-11-17)

- Marco: toccando il tasto QR l'app tornava alla schermata principale. Causa non verificata (nessun logcat: nessun dispositivo collegato); sospetto l'attivita' `CaptureActivity` di zxing-android-embedded (manifest con `clearTaskOnLaunch`, `sensorLandscape`, `stateNotNeeded`). Sostituita con `QrScanActivity` (vista `DecoratedBarcodeView` della libreria, permesso fotocamera chiesto da noi, orientamento libero, tasto annulla); `CaptureActivity` rimossa dal manifest con `tools:node="remove"`. Se tornasse a fallire serve il logcat (`adb logcat -s AndroidRuntime` col telefono collegato).

## v0.7.0 (2026-11-17): QR di sincronizzazione

- `SyncLink.kt` (parser puro di `carremote://sync?id=..&server=..`, 4 test), `SyncLinkActivity` (apertura dal link della fotocamera, non salva se le impostazioni sono protette), tasto `qrcode-scan` in `SettingsActivity` (`IntentIntegrator` di zxing-android-embedded 4.3.0, `onQrScanned` con conferma, risultato gestito in `onActivityResult`); nascosto senza `FEATURE_CAMERA_ANY`. Permesso CAMERA e `uses-feature` non obbligatorie nel manifest. 28 test.
- Lato HA: SwapProof 0.9.0 (immagine QR, `segno`). Non provata su dispositivo ne' su HA reale: scansione, permesso fotocamera, link dalla fotocamera di sistema.

## v0.6.0 (2026-11-17)

- `AppConfig.showSettings` / `showClose` (default vero, nella config esportata): `MainActivity.refreshHeader()` costruisce la barra in alto senza titolo con X (`finishAndRemoveTask`) e ingranaggio; pressione prolungata sulla barra (o sulla X se l'ingranaggio e' nascosto) apre le impostazioni; senza pulsanti l'ingranaggio e' forzato. Il listener di layout dello scroll ricalcola le righe se la barra cambia altezza.
- UI solo icona: `Context.iconButton` (Ui.kt), `FormActivity.action(icona, descrizione)` e `iconRow`. Condividi+Salva = `askExport()` (dialogo con due voci).
- Riordino: `SettingsActivity.startDrag/moveDrag/endDrag` (maniglia `drag-vertical` o long-press; le altre righe si spostano con `translationY`, l'ordine si salva al rilascio; NON togliere/rimettere la riga durante il gesto: Android annulla il tocco). `ButtonActivity` non ha piu' su/giu'.
- +13 drawable (dishwasher e icone dell'interfaccia) da `@mdi/svg` 7.4.47. 24 test.
- **Non provato su schermo**: trascinamento (scorrimento automatico ai bordi incluso), barra in alto e tasto chiudi, aspetto delle icone nelle impostazioni.

## v0.4.0

Impostazioni divise: `SettingsActivity` (globali) + `ButtonActivity` (un pulsante, salva in onPause), base `FormActivity` con barra fissa in basso. `ShareProvider` (ContentProvider, serve solo il file in cache) per allegare il file; `ImportActivity` per i .txt ricevuti.

## v0.3.0

Esporta/importa la configurazione in file `carremote-config.txt` (SAF: ACTION_CREATE_DOCUMENT / OPEN_DOCUMENT, text/plain). Corretto anche un difetto: Incolla veniva sovrascritto da onPause (ora `applyConfig` con `skipSave`). Sulla radio JF Sound il selettore file potrebbe mancare: resta Incolla.

## Non verificato (serve guardare lo schermo)

- Layout/tema chiaro e scuro, altezza delle righe con scorrimento, orientamento forzato, icone nei riquadri e nella griglia di scelta.
- Finestra impronta/volto/PIN del telefono (e il ripiego sul secondo tap), tastierino PIN, blocco dopo 5 errori.
- Copia ID/configurazione (flag "sensibile" Android 13+), Genera ID con conferma, incolla.
- Installazione sulla radio JF Sound (origini sconosciute, Android 11): impronta/volto li' non esistono, il PIN del telefono
  vale solo con un blocco schermo; per la radio e' pensato il **PIN dell'app**.
- Nessuna automazione creata su HA; mai lanciato un webhook vero da quest'app.

## Idee non ancora chieste

Feedback di stato (serve l'API REST con token), widget, apertura per geofence, un solo webhook con `trigger.json.action`
(Marco ha chiesto come si fa: servirebbe un campo "azione" per pulsante; proposto, non implementato), icona adattiva.

## Sicurezza (decisioni)

- Un webhook per azione, ID lungo e casuale; l'app non ha altro accesso a HA. Se la radio si perde si rigenerano gli ID.
- Gli ID stanno solo nella memoria privata dell'app; la copia della configurazione e' testo in chiaro negli appunti.
- Il PIN dell'app e' una comodita' locale (4-6 cifre, SHA-256 con sale): protegge dal tocco accidentale, non da chi ha il dispositivo sbloccato e rooted.
