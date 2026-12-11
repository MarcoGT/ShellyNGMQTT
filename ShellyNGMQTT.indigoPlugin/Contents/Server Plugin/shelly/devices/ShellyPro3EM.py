import indigo

from .Shelly import Shelly
from ..components.functional.em import EnergyMeter
from ..components.system.system import System
from ..components.system.wifi import WiFi
from ..components.system.ethernet import Ethernet
from ..components.system.ble import BLE
from ..components.system.mqtt import MQTT


class ShellyPro3EM(Shelly):
    """
    Shelly Pro 3EM (three-phase profile): one energy meter component (em:0 + emdata:0).
    The monophase profile (em1:0..2) is not supported.
    """

    display_name = "Shelly Pro 3 EM"

    def __init__(self, device_id):
        super(ShellyPro3EM, self).__init__(device_id)

        self.system_components = {
            'system': System(self),
            'wifi': WiFi(self),
            'ethernet': Ethernet(self),
            'ble': BLE(self),
            'mqtt': MQTT(self)
        }

        self.em_0 = self.register_component(EnergyMeter, "Energy Meter", comp_id=0, props={
            "SupportsStatusRequest": "true",
            "SupportsOnState": "false",
            "SupportsSensorValue": "true",
            "SupportsEnergyMeter": "true",
            "SupportsEnergyMeterCurPower": "true"
        })
        # Ora che il componente e' registrato, rigenera la lista stati del dispositivo figlio
        self.em_0.device.stateListOrDisplayStateIdChanged()

    def handle_notify_status(self, component_type, instance_id, status):
        # emdata:0 carries the accumulated energy: not a separate Indigo device, handled by the EM component
        if component_type == "emdata":
            if (instance_id or 0) == self.em_0.comp_id:
                self.em_0.process_emdata_status(status)
            return
        super(ShellyPro3EM, self).handle_notify_status(component_type, instance_id, status)

    def handle_notify_event(self, component_type, instance_id, event):
        # emdata:0 periodically sends a "data" event with historical samples: not used
        if component_type == "emdata":
            return
        super(ShellyPro3EM, self).handle_notify_event(component_type, instance_id, event)

    def handle_action(self, action):
        super(ShellyPro3EM, self).handle_action(action)
