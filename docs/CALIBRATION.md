# Calibration

SwapProof can measure the times of a valve, a gate or a sectional door for you, and write them
into the device settings. Everything happens inside Home Assistant; there is nothing to install.

Where to find it: **Settings → Devices & services → SwapProof → your device**. The calibration
entities are in the *Configuration* section (buttons) and *Diagnostic* section (status sensor).
You can also add them to a dashboard card, for example on your phone next to the gate.

| Entity | What it does |
|---|---|
| **Calibration: start** | Starts a measurement. For a gate or door it sends the first pulse. |
| **Calibration: start pedestrian** | Same, for the pedestrian (partial) opening. Only if you set a pedestrian switch. |
| **Calibration: mark** | Gate and door only. Press it at each event (see below). |
| **Calibration: cancel** | Drops the running or finished session. Nothing is changed. |
| **Calibration: apply** | Writes the measured times into the device settings. |
| **Calibration** (sensor) | Says what to do next, and shows the measured times (`measured`) and what Apply will write (`to_apply`). |

## Gate (with automatic closing)

1. Make sure the gate is closed and SwapProof knows it (use *Mark as closed* if needed). Stand where you can see it, and keep the area clear.
2. Press **Calibration: start**. The gate receives one pulse and starts opening.
3. Press **Calibration: mark** when the gate has finished opening.
4. Press **mark** when it starts closing by itself (this measures the pause).
5. Press **mark** when it has finished closing. The status becomes *Complete*.
6. Press **Calibration: apply**. The device reloads with the new times.

For the pedestrian opening use **start pedestrian** and the same steps. Apply writes only the
pedestrian times (the pause belongs to the full cycle).

## Sectional door (no automatic closing)

Same as the gate, with one difference: after the door has finished opening, **mark** sends the
closing pulse itself, then you press **mark** again when it has finished closing. The pause is not measured.

## Valve

A valve with open/closed sensors is measured automatically: **start** opens it (or closes it, if it
is open), times how long the sensors take to confirm, then moves it back and times that too. The
alarm limits that **apply** writes are the measured time x 1.5, and at least 10 seconds more. The
valve alarm is suspended while a calibration runs. A step that gets no answer within 10 minutes
ends in an error.

## Notes

- Only one calibration can run at a time per device. A forgotten session cancels itself after 10 minutes.
- A gate without sensors can only be measured with the Mark button, so keep your eyes on the gate.
- Prefer a stopwatch on your phone? Open [tools/gate_stopwatch.html](../tools/gate_stopwatch.html) and type the times in the device settings.

# Alarm for gates and doors

If you give a gate or door at least one **open** or **closed** sensor, the device also gets a
**Problem** entity. At the end of the estimated travel the sensor must confirm the position (with a
5 second tolerance). If it does not, Problem turns on, with `reason` = `not_opened` or `not_closed`.
It clears when the sensor confirms, or at the next command. With a pedestrian opening only the
*closed* sensor is checked (the open sensor is for the full opening). The alarm is suspended while
a calibration runs.
