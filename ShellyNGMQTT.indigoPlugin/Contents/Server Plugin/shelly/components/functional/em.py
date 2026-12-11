# coding=utf-8
import time

import indigo

from ..component import Component

# (stato Indigo, chiave Shelly in EM.GetStatus / em:0, etichetta, unita')
EM_FIELDS = [
    ("power_total", "total_act_power", "Total Active Power", "W"),
    ("apparent_total", "total_aprt_power", "Total Apparent Power", "VA"),
    ("current_total", "total_current", "Total Current", "A"),
    ("power_a", "a_act_power", "Active Power Phase A", "W"),
    ("power_b", "b_act_power", "Active Power Phase B", "W"),
    ("power_c", "c_act_power", "Active Power Phase C", "W"),
    ("voltage_a", "a_voltage", "Voltage Phase A", "V"),
    ("voltage_b", "b_voltage", "Voltage Phase B", "V"),
    ("voltage_c", "c_voltage", "Voltage Phase C", "V"),
    ("current_a", "a_current", "Current Phase A", "A"),
    ("current_b", "b_current", "Current Phase B", "A"),
    ("current_c", "c_current", "Current Phase C", "A"),
    ("frequency", "a_freq", "Frequency", "Hz"),
]

# Il Pro 3EM notifica ogni ~secondo: per non riempire il database storico si scrivono gli stati
# al massimo ogni MIN_INTERVAL secondi, o subito se la potenza totale cambia di almeno BIG_STEP W.
MIN_INTERVAL = 10
BIG_STEP = 300


class EnergyMeter(Component):
    """
    The EM component of the Shelly Pro 3EM (three-phase profile: em:0 + emdata:0).
    """

    component_type = "em"
    device_type_id = "component-em"

    def __init__(self, shelly, device_id, comp_id=0):
        super(EnergyMeter, self).__init__(shelly, device_id, comp_id)
        self._pending = {}
        self._last_flush = 0
        self._last_power = None

    def get_device_state_list(self):
        states = super(EnergyMeter, self).get_device_state_list()
        for key, _, label, _ in EM_FIELDS:
            states.append(indigo.activePlugin.getDeviceStateDictForNumberType(key, label, label))
        states.extend([
            indigo.activePlugin.getDeviceStateDictForNumberType("energy_total_kwh", "Total Active Energy (kWh)", "Total Active Energy (kWh)"),
            indigo.activePlugin.getDeviceStateDictForNumberType("energy_returned_kwh", "Total Returned Energy (kWh)", "Total Returned Energy (kWh)"),
            indigo.activePlugin.getDeviceStateDictForStringType("errors", "Errors", "Errors"),
        ])
        return states

    def _states_ready(self):
        """Appena creato, il dispositivo Indigo puo' non avere ancora la lista stati del plugin (il componente non era registrato
        quando e' stata richiesta): la si fa rigenerare e si salta questo aggiornamento."""
        if "power_total" in self.device.states:
            return True
        self.device.stateListOrDisplayStateIdChanged()
        return False

    def update_state_image(self):
        self.device.updateStateImageOnServer(indigo.kStateImageSel.EnergyMeterOn)

    def handle_action(self, action):
        if action.deviceAction == indigo.kDeviceAction.RequestStatus:
            self.get_status()

    def handle_notify_event(self, event):
        super(EnergyMeter, self).handle_notify_event(event)

    def handle_notify_status(self, status):
        self.process_status(status)

    #
    # Config
    #

    def get_config(self):
        self.shelly.publish_rpc("EM.GetConfig", {'id': self.comp_id}, callback=self.process_config)

    def process_config(self, config, error=None):
        if error:
            self.logger.error(error)
            return
        self.latest_config = {'name': config.get("name", "") or ""}
        props = self.device.pluginProps
        props.update(self.latest_config)
        self.device.replacePluginPropsOnServer(props)

    def set_config(self, config):
        self.shelly.publish_rpc("EM.SetConfig", {'id': self.comp_id, 'config': config}, callback=self.process_set_config)

    def process_set_config(self, status, error=None):
        if error:
            self.logger.error("Error writing energy meter configuration: {}".format(error.get("message", "<Unknown>")))

    #
    # Status
    #

    def get_status(self):
        self.shelly.publish_rpc("EM.GetStatus", {'id': self.comp_id}, callback=self._first_status)
        self.shelly.publish_rpc("EMData.GetStatus", {'id': self.comp_id}, callback=self.process_emdata_status)

    def _first_status(self, status, error=None):
        if error:
            self.logger.error(error)
            return
        self._last_flush = 0          # la prima risposta viene sempre scritta
        self.process_status(status)

    def process_status(self, status, error=None):
        """em:0 / EM.GetStatus: merge dei campi (le notifiche contengono solo i campi cambiati) e scrittura con limite di frequenza."""
        if error or not isinstance(status, dict):
            return
        if not self._states_ready():
            return
        for _, key, _, _ in EM_FIELDS:
            if status.get(key) is not None:
                self._pending[key] = status[key]
        if "errors" in status:
            self._pending["errors"] = status.get("errors")

        power = self._pending.get("total_act_power")
        now = time.time()
        big = (power is not None and self._last_power is not None and abs(power - self._last_power) >= BIG_STEP)
        if (now - self._last_flush) < MIN_INTERVAL and not big:
            return
        self._flush(now)

    def _flush(self, now):
        updated = []
        for key_state, key, _, unit in EM_FIELDS:
            val = self._pending.get(key)
            if val is not None:
                updated.append({'key': key_state, 'value': val, 'uiValue': "{} {}".format(round(val, 1), unit), 'decimalPlaces': 1})
        power = self._pending.get("total_act_power")
        if power is not None:
            self._last_power = power
            updated.append({'key': "sensorValue", 'value': power, 'uiValue': "{} W".format(int(round(power))), 'decimalPlaces': 0})
            if "curEnergyLevel" in self.device.states:
                updated.append({'key': "curEnergyLevel", 'value': power, 'uiValue': "{} W".format(int(round(power)))})
        if "errors" in self._pending:
            errs = self._pending["errors"]
            updated.append({'key': "errors", 'value': ",".join(errs) if isinstance(errs, (list, tuple)) else str(errs or "")})
        if updated:
            self.device.updateStatesOnServer(updated)
            self.update_state_image()
        self._last_flush = now

    def process_emdata_status(self, status, error=None):
        """emdata:0 / EMData.GetStatus: energia accumulata in Wh -> kWh."""
        if error or not isinstance(status, dict):
            return
        if not self._states_ready():
            return
        updated = []
        act = status.get("total_act")
        if act is not None:
            kwh = act / 1000.0
            updated.append({'key': "energy_total_kwh", 'value': kwh, 'uiValue': "{:.3f} kWh".format(kwh), 'decimalPlaces': 3})
            if "accumEnergyTotal" in self.device.states:
                updated.append({'key': "accumEnergyTotal", 'value': kwh, 'uiValue': "{:.3f} kWh".format(kwh)})
        ret = status.get("total_act_ret")
        if ret is not None:
            updated.append({'key': "energy_returned_kwh", 'value': ret / 1000.0, 'uiValue': "{:.3f} kWh".format(ret / 1000.0), 'decimalPlaces': 3})
        if updated:
            self.device.updateStatesOnServer(updated)
