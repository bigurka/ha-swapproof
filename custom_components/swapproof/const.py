"""Costanti di SwapProof."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "swapproof"

# Dati salvati nella config entry
CONF_ROLES = "roles"
CONF_DEVICE = "device"
CONF_ENTITIES = "entities"
CONF_EXTRA = "extra"
CONF_ADOPT = "adopt"
CONF_HIDE = "hide"  # nascondere le entita' dell'hardware (bool)
CONF_HIDDEN = "hidden"  # ID di registro delle entita' nascoste da SwapProof
CONF_MAIN = "main"
CONF_RECIPES = "recipes"  # ricette (motori con logica propria); i "roles" restano solo specchi

# Chiavi di una ricetta (dizionario dentro CONF_RECIPES)
RECIPE_KEY = "key"
RECIPE_TYPE = "type"
RECIPE_NAME = "name"
RECIPE_PARAMS = "params"
RECIPE_ADOPTED = "adopted"  # None oppure {"entity_id", "physical"}: ID preso a un'entita' esistente
RECIPE_ADOPT_TARGET = "adopt_target"  # ID di registro dell'entita' di cui prendere l'entity_id
RECIPE_ADOPT_PENDING = "adopt_pending"  # adozione da eseguire al prossimo avvio
CONF_ADOPT_ENTITY = "adopt_entity"  # campo del modulo: entita' di cui prendere l'ID
RECIPE_VALVE = "valve_feedback"  # valvola con switch di comando e feedback facoltativo
RECIPE_PULSE_COVER = "pulse_cover"  # cover a impulso (cancello, portone...): chiusura automatica facoltativa
TIMED_RECIPES = (RECIPE_PULSE_COVER,)
# Tipi della v0.1-0.6: oggi esiste solo pulse_cover, questi servono per migrare le voci salvate.
RECIPE_GATE = "gate_timed"  # = pulse_cover con chiusura automatica, classe "gate"
RECIPE_DOOR = "door_timed"  # = pulse_cover senza chiusura automatica, classe "garage"
CONFIG_VERSION = 2  # versione dei dati salvati (2 = pulse_cover al posto di gate/door)
RECIPE_LIGHT = "light_composite"  # una luce che comanda piu' lampade (e uno switch di alimentazione)
RECIPE_CARREMOTE = "carremote"  # riceve da CarRemote (app Android) nomi e ID dei webhook, solo per copiarli

# CarRemote: parametro e tempi
P_SYNC_ID = "sync_id"  # ID del webhook di sincronizzazione (aperto solo durante l'attesa)
CARREMOTE_WAIT_SECONDS = 600  # attesa della sincronizzazione dall'app (10 minuti)
CARREMOTE_KEEP_SECONDS = 3600  # gli ID catturati restano visibili 1 ora (o fino al riavvio)
CARREMOTE_MAX_BUTTONS = 50

# Parametri della ricetta valvola
P_COMMAND = "command"  # switch: acceso = aperta
P_OPEN_SENSOR = "open_sensor"  # binary_sensor: acceso = completamente aperta (facoltativo)
P_CLOSED_SENSOR = "closed_sensor"  # binary_sensor: acceso = chiusa (facoltativo)
P_OPEN_TIME = "open_time"  # secondi massimi per aprire
P_CLOSE_TIME = "close_time"  # secondi massimi per chiudere
# Parametri di cancello/portone a impulso
P_PULSE_TIME = "pulse_time"  # durata dell'impulso (s)
P_PAUSE_TIME = "pause_time"  # (vecchio nome di P_AUTO_CLOSE, solo per la migrazione)
P_AUTO_CLOSE = "auto_close"  # secondi da aperto prima della chiusura automatica (0 = nessuna)
P_COVER_CLASS = "cover_class"  # tipo di cover mostrato da HA (gate, garage, door...)
COVER_CLASSES = ["gate", "garage", "door", "window", "shutter", "awning", "blind", "curtain"]
DEFAULT_COVER_CLASS = "gate"
P_PARTIAL_COMMAND = "partial_command"  # switch a impulso dell'apertura parziale (pedonale)
P_PARTIAL_OPEN_TIME = "partial_open_time"
P_PARTIAL_CLOSE_TIME = "partial_close_time"
P_PARTIAL_POSITION = "partial_position"  # posizione stimata (%) con una sola anta aperta
P_PHOTOCELL = "photocell"  # binary_sensor: acceso = fotocellule interrotte (facoltativo)

# Parametri della luce composita
P_LIGHT_MODE = "light_mode"  # uniform | cascade | steps
P_POWER_SWITCH = "power_switch"  # switch di alimentazione (facoltativo)
P_LAMPS = "lamps"  # elenco delle lampade (ID interni del registro)
P_WEIGHTS = "weights"  # peso di ogni lampada (facoltativo, default tutte uguali)
P_POWER_TIMEOUT = "power_timeout"  # secondi di attesa che le lampade tornino disponibili
P_POWER_OFF_DELAY = "power_off_delay"  # minuti prima di togliere corrente dopo lo spegnimento (0 = subito)
LIGHT_UNIFORM = "uniform"  # stessa percentuale su tutte le lampade
LIGHT_CASCADE = "cascade"  # la percentuale e' sul totale: le lampade si accendono una dopo l'altra
LIGHT_STEPS = "steps"  # lampade on/off: ogni lampada e' un gradino
LIGHT_MODES = [LIGHT_UNIFORM, LIGHT_CASCADE, LIGHT_STEPS]
# Effetti della luce composita
P_SUNRISE_MINUTES = "sunrise_minutes"  # durata dell'effetto Alba (minuti)
P_SUNRISE_LEVEL = "sunrise_level"  # luminosita' finale dell'Alba (%)
P_SUNSET_MINUTES = "sunset_minutes"  # durata dell'effetto Tramonto (minuti)
P_ALERT_FLASHES = "alert_flashes"  # numero di lampeggi dell'effetto Avviso
EFFECT_SUNRISE = "Alba"
EFFECT_SUNSET = "Tramonto"
EFFECT_ALERT = "Avviso"
EFFECTS = [EFFECT_SUNRISE, EFFECT_SUNSET, EFFECT_ALERT]
DEFAULT_SUNRISE_MINUTES = 15
DEFAULT_SUNRISE_LEVEL = 100
DEFAULT_SUNSET_MINUTES = 15
DEFAULT_ALERT_FLASHES = 3

# Chiavi di un ruolo (dizionario dentro CONF_ROLES)
ROLE_KEY = "key"  # identificativo interno stabile (r1, r2, ...)
ROLE_DOMAIN = "domain"  # dominio dell'entita' logica (switch, sensor, ...)
ROLE_SOURCE = "source"  # ID interno del registro entita' (o entity_id se manca)
ROLE_NAME = "name"  # nome dell'entita' logica (unico nel dispositivo astratto)
ROLE_FP = "fp"  # "impronta" della sorgente, usata per riabbinare un nuovo hardware
ROLE_ADOPTED = "adopted"  # None oppure {"entity_id", "physical"}
ROLE_ADOPT_PENDING = "adopt_pending"  # adozione da eseguire al prossimo avvio
ROLE_AS = "as"  # dominio mostrato: se manca e' uguale a ROLE_DOMAIN (switch -> light)
ROLE_MAIN = "main"  # entita' principale del dispositivo (senza nome proprio)

# Domini che SwapProof sa "specchiare" nella v0.1
MIRROR_PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.SENSOR,
    Platform.SWITCH,
]
MIRROR_DOMAINS: list[str] = [str(p) for p in MIRROR_PLATFORMS]  # domini delle sorgenti
# Tipi che un interruttore fisico puo' avere come entita' logica ("Mostra come").
EXPOSURE_TYPES: list[str] = ["switch", "light", "fan", "lock", "siren", "valve", "cover"]
PLATFORMS: list[Platform] = [
    *MIRROR_PLATFORMS,
    Platform.LIGHT,
    Platform.FAN,
    Platform.LOCK,
    Platform.SIREN,
    Platform.VALVE,
    Platform.COVER,
    Platform.IMAGE,
]  # piattaforme create


def logical_domain(role: dict) -> str:
    """Dominio dell'entita' logica di un ruolo (puo' differire da quello della sorgente)."""
    return role.get(ROLE_AS) or role[ROLE_DOMAIN]

ISSUE_SOURCE_MISSING = "source_missing"
