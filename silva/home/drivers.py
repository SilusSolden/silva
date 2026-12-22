"""Drivers: how the home hub talks to each kind of device.

Every driver has the same four parts:
  find(budget)        -> devices of this kind on your network (only when you ask)
  connect(found)      -> a device record, with everything it could learn about it
  status(device)      -> {"online": bool, "on": bool|None, "brightness": int|None}
  act(device, what, value) -> "" when it worked, otherwise what went wrong

Built in:
  monster     your Monster LED strips (through Silva's existing light control)
  pc          PC gear Silva uses: mic, headphones, camera, screens, screen-light sync (status only)
  wiz         WiZ bulbs and strips (local network, no account)
  govee       Govee lights with "LAN Control" switched on in the Govee app
  kasa        TP-Link Kasa plugs, switches and bulbs (older local protocol; newer Tapo/KLAP
              models need the python-kasa package and your TP-Link login)
  hue         Philips Hue bridge (press the button on the bridge when connecting)
  homeassistant  a Home Assistant server: everything it controls shows up here
  network     anything else found on your network (cameras, TVs, printers, machines):
              shown with its name and model; control needs a driver for that kind of device

Everything is network talk with short time limits: almost no processor, no graphics card.
"""

from __future__ import annotations

import json
import socket
import struct
import threading
import time
import urllib.request
from xml.etree import ElementTree

TIMEOUT = 3.0


def _http(method: str, url: str, body=None, headers: dict | None = None, timeout: float = TIMEOUT):
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode("utf-8"))
    request = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (local devices the user connected)
        raw = response.read()
    try:
        return json.loads(raw.decode("utf-8") or "null")
    except ValueError:
        return raw.decode("utf-8", errors="replace")


def _local_ip() -> str:
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("10.255.255.255", 1))
        ip = probe.getsockname()[0]
        probe.close()
        return ip
    except OSError:
        return "0.0.0.0"


def _udp_ask(message: bytes, port: int, *, budget: float, target: str = "255.255.255.255",
             listen_port: int = 0, multicast: bool = False) -> list[tuple[bytes, str]]:
    """Send one UDP question and collect the answers for `budget` seconds."""
    replies: list[tuple[bytes, str]] = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        if multicast:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        sock.bind(("", listen_port))
        sock.settimeout(0.3)
        sock.sendto(message, (target, port))
        end = time.time() + budget
        while time.time() < end:
            try:
                data, (ip, _p) = sock.recvfrom(65535)
                replies.append((data, ip))
            except socket.timeout:
                continue
            except OSError:
                break
    except OSError:
        pass
    finally:
        sock.close()
    return replies


class Driver:
    name = "base"
    label = "Device"
    built_in = False

    def find(self, budget: float) -> list[dict]:
        return []

    def connect(self, found: dict, **extra) -> dict:
        return dict(found)

    def status(self, device: dict) -> dict:
        return {"online": None, "on": None, "brightness": None}

    def act(self, device: dict, what: str, value=None) -> str:
        return f"I can't control {device.get('name')} yet: there's no driver for that kind of device."


# ---------------------------------------------------------------- Monster LED strips

class MonsterDriver(Driver):
    name, label, built_in = "monster", "Monster LED strip", True

    def find(self, budget: float) -> list[dict]:
        try:
            from silva.lights.match import load_profile, strip_marker
        except Exception:
            return []
        found = []
        for strip in load_profile():
            marker = strip_marker(strip)
            if not marker:
                continue
            found.append({
                "id": f"monster-{marker}", "name": str(strip.get("name") or "LED strip"), "kind": "light",
                "driver": self.name, "address": str(strip.get("ip") or ""), "marker": marker,
                "can": ["power"], "info": {k: strip.get(k) for k in ("name", "model", "device_id", "ip", "ic_count") if strip.get(k)},
            })
        return found

    def connect(self, found: dict, **extra) -> dict:
        return dict(found)

    def status(self, device: dict) -> dict:
        try:
            from silva.lights.match import held_off_ids, lights_held_off

            on = not lights_held_off() and device.get("marker") not in held_off_ids()
            return {"online": True, "on": on, "brightness": None}
        except Exception:
            return {"online": None, "on": None, "brightness": None}

    def act(self, device: dict, what: str, value=None) -> str:
        if what not in {"on", "off"}:
            return "The LED strips take on and off here; colors come from the screen sync."
        try:
            from silva.lights.match import hold_one

            hold_one(device.get("marker", ""), what == "off")
            return ""
        except Exception as exc:
            return f"The strip didn't take it ({exc})."


# ---------------------------------------------------------------- PC gear (status only)

class PCDriver(Driver):
    name, label, built_in = "pc", "PC gear", True

    def find(self, budget: float) -> list[dict]:
        rows = []
        try:
            from silva.media.devices import peek_input_device

            _index, mic = peek_input_device()
            if mic:
                rows.append({"id": "pc-mic", "name": "Microphone", "kind": "pc", "driver": self.name,
                             "info": {"device": mic}, "can": []})
        except Exception:
            pass
        try:
            from silva.media.devices import current_output_device

            _index, speakers = current_output_device()
            rows.append({"id": "pc-speakers", "name": "Headphones / speakers", "kind": "pc", "driver": self.name,
                         "info": {"device": speakers}, "can": []})
        except Exception:
            pass
        try:
            from silva.config import load_config

            camera = load_config().get("saved_camera_name")
            if camera:
                rows.append({"id": "pc-camera", "name": "Camera", "kind": "camera", "driver": self.name,
                             "info": {"device": camera}, "can": []})
        except Exception:
            pass
        try:
            from silva.gui.monitors import list_monitors

            screens = list_monitors()
            rows.append({"id": "pc-screens", "name": "Screens", "kind": "pc", "driver": self.name,
                         "info": {"count": len(screens)}, "can": []})
        except Exception:
            pass
        rows.append({"id": "pc-screen-lights", "name": "Screen light sync", "kind": "pc", "driver": self.name,
                     "info": {"what": "LED strips follow the screen colors"}, "can": ["power"]})
        return rows

    def status(self, device: dict) -> dict:
        if device.get("id") == "pc-screen-lights":
            try:
                from silva.lights.stay_on import _alive, _is_python, _read_pid

                pid = _read_pid()
                return {"online": True, "on": bool(pid and _alive(pid) and _is_python(pid)), "brightness": None}
            except Exception:
                return {"online": None, "on": None, "brightness": None}
        return {"online": True, "on": None, "brightness": None}

    def act(self, device: dict, what: str, value=None) -> str:
        if device.get("id") != "pc-screen-lights" or what not in {"on", "off"}:
            return f"{device.get('name')} is shown here for status only."
        try:
            from silva.lights import stay_on

            if what == "on":
                stay_on.start_with_silva()
            else:
                pid = stay_on._read_pid()
                if pid and stay_on._alive(pid) and stay_on._is_python(pid):
                    stay_on._end_process(pid)  # Silva starts it again next time she starts
            return ""
        except Exception as exc:
            return f"Couldn't change the screen sync ({exc})."


# ---------------------------------------------------------------- WiZ

class WizDriver(Driver):
    name, label = "wiz", "WiZ light"
    PORT = 38899

    def _ask(self, ip: str, method: str, params: dict | None = None) -> dict:
        replies = _udp_ask(json.dumps({"method": method, "params": params or {}}).encode(), self.PORT, budget=1.0, target=ip)
        for data, _ip in replies:
            try:
                return json.loads(data.decode())
            except ValueError:
                continue
        return {}

    def find(self, budget: float) -> list[dict]:
        found = []
        for data, ip in _udp_ask(b'{"method":"getSystemConfig","params":{}}', self.PORT, budget=budget):
            try:
                result = json.loads(data.decode()).get("result") or {}
            except ValueError:
                continue
            found.append({"id": f"wiz-{result.get('mac') or ip}", "name": f"WiZ {result.get('moduleName') or 'light'}",
                          "kind": "light", "driver": self.name, "address": ip, "can": ["power", "brightness", "color"],
                          "info": result})
        return found

    def status(self, device: dict) -> dict:
        result = self._ask(device.get("address", ""), "getPilot").get("result") or {}
        if not result:
            return {"online": False, "on": None, "brightness": None}
        return {"online": True, "on": bool(result.get("state")), "brightness": result.get("dimming")}

    def act(self, device: dict, what: str, value=None) -> str:
        params: dict = {}
        if what in {"on", "off"}:
            params["state"] = what == "on"
        elif what == "brightness":
            params = {"state": True, "dimming": max(10, min(100, int(value)))}
        elif what == "color":
            r, g, b = _rgb(value)
            params = {"state": True, "r": r, "g": g, "b": b}
        reply = self._ask(device.get("address", ""), "setPilot", params)
        return "" if reply.get("result", {}).get("success") else "The WiZ light didn't answer."


def _rgb(value) -> tuple[int, int, int]:
    text = str(value or "#ffffff").lstrip("#")
    try:
        return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except ValueError:
        return 255, 255, 255


# ---------------------------------------------------------------- Govee (LAN control)

class GoveeDriver(Driver):
    name, label = "govee", "Govee light"

    def find(self, budget: float) -> list[dict]:
        listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        found = []
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("", 4002))
            listener.settimeout(0.3)
            asker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            asker.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            asker.sendto(json.dumps({"msg": {"cmd": "scan", "data": {"account_topic": "reserve"}}}).encode(), ("239.255.255.250", 4001))
            asker.close()
            end = time.time() + budget
            while time.time() < end:
                try:
                    data, (ip, _p) = listener.recvfrom(65535)
                except socket.timeout:
                    continue
                try:
                    info = json.loads(data.decode()).get("msg", {}).get("data", {})
                except ValueError:
                    continue
                found.append({"id": f"govee-{info.get('device') or ip}", "name": f"Govee {info.get('sku') or 'light'}",
                              "kind": "light", "driver": self.name, "address": info.get("ip") or ip,
                              "can": ["power", "brightness", "color"], "info": info})
        except OSError:
            pass
        finally:
            listener.close()
        return found

    def _send(self, ip: str, cmd: str, data: dict) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.sendto(json.dumps({"msg": {"cmd": cmd, "data": data}}).encode(), (ip, 4003))
        finally:
            sock.close()

    def act(self, device: dict, what: str, value=None) -> str:
        ip = device.get("address", "")
        try:
            if what in {"on", "off"}:
                self._send(ip, "turn", {"value": 1 if what == "on" else 0})
            elif what == "brightness":
                self._send(ip, "brightness", {"value": max(1, min(100, int(value)))})
            elif what == "color":
                r, g, b = _rgb(value)
                self._send(ip, "colorwc", {"color": {"r": r, "g": g, "b": b}, "colorTemInKelvin": 0})
            return ""
        except OSError as exc:
            return f"The Govee light didn't take it ({exc})."

    def status(self, device: dict) -> dict:
        ip = device.get("address", "")
        listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("", 4002))
            listener.settimeout(1.2)
            self._send(ip, "devStatus", {})
            data, _addr = listener.recvfrom(65535)
            info = json.loads(data.decode()).get("msg", {}).get("data", {})
            return {"online": True, "on": bool(info.get("onOff")), "brightness": info.get("brightness")}
        except (OSError, ValueError):
            return {"online": False, "on": None, "brightness": None}
        finally:
            listener.close()


# ---------------------------------------------------------------- TP-Link Kasa (older local protocol)

def _kasa_encrypt(text: str) -> bytes:
    key, out = 171, bytearray()
    for char in text.encode():
        key = key ^ char
        out.append(key)
    return bytes(out)


def _kasa_decrypt(data: bytes) -> str:
    key, out = 171, bytearray()
    for byte in data:
        out.append(key ^ byte)
        key = byte
    return out.decode(errors="replace")


class KasaDriver(Driver):
    name, label = "kasa", "TP-Link Kasa"

    def find(self, budget: float) -> list[dict]:
        found = []
        for data, ip in _udp_ask(_kasa_encrypt('{"system":{"get_sysinfo":{}}}'), 9999, budget=budget):
            try:
                info = json.loads(_kasa_decrypt(data)).get("system", {}).get("get_sysinfo", {})
            except ValueError:
                continue
            dimmable = "brightness" in json.dumps(info) or bool(info.get("is_dimmable"))
            kind = "light" if "bulb" in str(info.get("mic_type", info.get("type", ""))).lower() else "plug"
            found.append({"id": f"kasa-{info.get('mac') or info.get('deviceId') or ip}", "name": info.get("alias") or "Kasa plug",
                          "kind": kind, "driver": self.name, "address": ip,
                          "can": ["power"] + (["brightness"] if dimmable else []), "info": info})
        return found

    def _tcp(self, ip: str, command: dict) -> dict:
        payload = _kasa_encrypt(json.dumps(command))
        with socket.create_connection((ip, 9999), timeout=TIMEOUT) as sock:
            sock.sendall(struct.pack(">I", len(payload)) + payload)
            header = sock.recv(4)
            length = struct.unpack(">I", header)[0] if len(header) == 4 else 0
            data = b""
            while len(data) < length:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
        return json.loads(_kasa_decrypt(data) or "{}")

    def status(self, device: dict) -> dict:
        try:
            info = self._tcp(device.get("address", ""), {"system": {"get_sysinfo": {}}}).get("system", {}).get("get_sysinfo", {})
            on = info.get("relay_state")
            if on is None:
                on = (info.get("light_state") or {}).get("on_off")
            return {"online": True, "on": bool(on), "brightness": info.get("brightness")}
        except (OSError, ValueError):
            return {"online": False, "on": None, "brightness": None}

    def act(self, device: dict, what: str, value=None) -> str:
        try:
            if what in {"on", "off"}:
                state = 1 if what == "on" else 0
                if device.get("kind") == "light":
                    self._tcp(device["address"], {"smartlife.iot.smartbulb.lightingservice": {"transition_light_state": {"on_off": state}}})
                else:
                    self._tcp(device["address"], {"system": {"set_relay_state": {"state": state}}})
            elif what == "brightness":
                self._tcp(device["address"], {"smartlife.iot.dimmer": {"set_brightness": {"brightness": max(1, min(100, int(value)))}}})
            return ""
        except (OSError, ValueError) as exc:
            return f"The Kasa device didn't answer ({exc}). Newer Tapo models need the python-kasa package."


# ---------------------------------------------------------------- Philips Hue

class HueDriver(Driver):
    name, label = "hue", "Philips Hue"

    def find(self, budget: float) -> list[dict]:
        bridges = {}
        for row in ssdp_search(budget):
            if "ipbridge" in (row.get("server", "") + row.get("hue-bridgeid", "")).lower() or row.get("hue-bridgeid"):
                bridges[row["address"]] = row
        return [{"id": f"hue-bridge-{ip}", "name": "Hue bridge", "kind": "hub", "driver": self.name, "address": ip,
                 "can": [], "info": {"server": row.get("server", ""), "bridge_id": row.get("hue-bridgeid", "")},
                 "needs": "Press the round button on top of the Hue bridge, then connect within 30 seconds."}
                for ip, row in bridges.items()]

    def connect(self, found: dict, **extra) -> dict:
        ip = found.get("address", "")
        reply = _http("POST", f"http://{ip}/api", {"devicetype": "silva#pc"})
        user = ""
        if isinstance(reply, list) and reply and "success" in reply[0]:
            user = reply[0]["success"]["username"]
        if not user:
            raise RuntimeError("Press the button on the Hue bridge first, then connect again.")
        device = dict(found, info={**found.get("info", {}), "user": user})
        device["lights"] = self.bridge_lights(device)
        return device

    def bridge_lights(self, bridge: dict) -> list[dict]:
        ip, user = bridge.get("address", ""), bridge.get("info", {}).get("user", "")
        lights = _http("GET", f"http://{ip}/api/{user}/lights") or {}
        rows = []
        for light_id, light in (lights.items() if isinstance(lights, dict) else []):
            rows.append({"id": f"hue-{ip}-{light_id}", "name": light.get("name") or f"Hue light {light_id}", "kind": "light",
                         "driver": self.name, "address": ip, "light_id": light_id, "can": ["power", "brightness", "color"],
                         "info": {"model": light.get("modelid"), "type": light.get("type"), "user": user}})
        return rows

    def status(self, device: dict) -> dict:
        if not device.get("light_id"):
            return {"online": True, "on": None, "brightness": None}
        try:
            user = device.get("info", {}).get("user", "")
            state = (_http("GET", f"http://{device['address']}/api/{user}/lights/{device['light_id']}") or {}).get("state", {})
            return {"online": bool(state.get("reachable", True)), "on": bool(state.get("on")),
                    "brightness": round(int(state.get("bri", 0)) / 2.54) if "bri" in state else None}
        except Exception:
            return {"online": False, "on": None, "brightness": None}

    def act(self, device: dict, what: str, value=None) -> str:
        if not device.get("light_id"):
            return "That's the Hue bridge itself; its lights are listed on their own."
        body: dict = {}
        if what in {"on", "off"}:
            body["on"] = what == "on"
        elif what == "brightness":
            body = {"on": True, "bri": max(1, min(254, int(int(value) * 2.54)))}
        elif what == "color":
            import colorsys

            r, g, b = _rgb(value)
            hue, sat, _v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
            body = {"on": True, "hue": int(hue * 65535), "sat": int(sat * 254)}
        try:
            user = device.get("info", {}).get("user", "")
            _http("PUT", f"http://{device['address']}/api/{user}/lights/{device['light_id']}/state", body)
            return ""
        except Exception as exc:
            return f"The Hue bridge didn't take it ({exc})."


# ---------------------------------------------------------------- Home Assistant

class HomeAssistantDriver(Driver):
    name, label = "homeassistant", "Home Assistant"
    CONTROL = {"light", "switch", "fan", "cover", "lock", "media_player", "climate", "input_boolean", "scene", "script", "vacuum"}
    SHOW = CONTROL | {"camera", "sensor", "binary_sensor"}

    def connect(self, found: dict, **extra) -> dict:
        url = str(extra.get("url") or found.get("address") or "").rstrip("/")
        token = str(extra.get("token") or found.get("info", {}).get("token") or "")
        states = _http("GET", f"{url}/api/states", headers={"Authorization": f"Bearer {token}"}, timeout=6)
        if not isinstance(states, list):
            raise RuntimeError("Home Assistant didn't answer. Check the address and the long-lived token.")
        server = {"id": f"ha-{url}", "name": "Home Assistant", "kind": "hub", "driver": self.name, "address": url,
                  "can": [], "info": {"token": token, "entities": len(states)}}
        server["entities"] = [self._entity(url, token, row) for row in states
                              if str(row.get("entity_id", "")).split(".")[0] in self.SHOW]
        return server

    def _entity(self, url: str, token: str, row: dict) -> dict:
        domain = str(row.get("entity_id", "")).split(".")[0]
        attrs = row.get("attributes") or {}
        kind = {"light": "light", "switch": "plug", "camera": "camera", "sensor": "sensor", "binary_sensor": "sensor"}.get(domain, domain)
        can = ["power"] if domain in self.CONTROL else []
        if domain == "light":
            can += ["brightness", "color"]
        return {"id": f"ha-{row.get('entity_id')}", "name": attrs.get("friendly_name") or row.get("entity_id"), "kind": kind,
                "driver": self.name, "address": url, "entity": row.get("entity_id"), "can": can,
                "info": {"token": token, "domain": domain, "unit": attrs.get("unit_of_measurement", "")}}

    def status(self, device: dict) -> dict:
        if not device.get("entity"):
            return {"online": True, "on": None, "brightness": None}
        try:
            row = _http("GET", f"{device['address']}/api/states/{device['entity']}",
                        headers={"Authorization": f"Bearer {device['info']['token']}"})
            state = str(row.get("state", ""))
            unit = device["info"].get("unit", "")
            bri = (row.get("attributes") or {}).get("brightness")
            return {"online": state not in {"unavailable", "unknown"}, "on": state == "on" if state in {"on", "off"} else None,
                    "brightness": round(int(bri) / 2.55) if bri else None, "reading": f"{state} {unit}".strip()}
        except Exception:
            return {"online": False, "on": None, "brightness": None}

    def act(self, device: dict, what: str, value=None) -> str:
        domain = device.get("info", {}).get("domain", "")
        if domain not in self.CONTROL:
            return f"{device.get('name')} is something to watch, not switch."
        service, body = ("turn_on" if what != "off" else "turn_off"), {"entity_id": device.get("entity")}
        if domain in {"scene", "script"}:
            service = "turn_on"
        if what == "brightness":
            body["brightness_pct"] = max(1, min(100, int(value)))
        elif what == "color":
            body["rgb_color"] = list(_rgb(value))
        try:
            _http("POST", f"{device['address']}/api/services/{domain}/{service}", body,
                  headers={"Authorization": f"Bearer {device['info']['token']}"})
            return ""
        except Exception as exc:
            return f"Home Assistant didn't take it ({exc})."


# ---------------------------------------------------------------- anything else on the network

def ssdp_search(budget: float) -> list[dict]:
    """Devices that announce themselves (TVs, cameras, bridges, printers, media players...)."""
    message = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\nST: ssdp:all\r\n\r\n").encode()
    rows: dict[str, dict] = {}
    for data, ip in _udp_ask(message, 1900, budget=budget, target="239.255.255.250", multicast=True):
        headers = {}
        for line in data.decode(errors="replace").split("\r\n")[1:]:
            if ":" in line:
                key, _sep, val = line.partition(":")
                headers[key.strip().lower()] = val.strip()
        row = rows.setdefault(ip, {"address": ip})
        for key in ("server", "location", "st", "hue-bridgeid"):
            if headers.get(key) and not row.get(key):
                row[key] = headers[key]
    return list(rows.values())


def _describe(location: str) -> dict:
    """Read a device's own description page (name, maker, model)."""
    try:
        with urllib.request.urlopen(location, timeout=2) as response:  # noqa: S310
            tree = ElementTree.fromstring(response.read())
    except Exception:
        return {}
    out = {}
    for element in tree.iter():
        tag = element.tag.split("}")[-1]
        if tag in {"friendlyName", "manufacturer", "modelName", "modelNumber", "deviceType"} and element.text and tag not in out:
            out[tag] = element.text.strip()
    return out


def onvif_cameras(budget: float) -> list[str]:
    """Network cameras that speak ONVIF (most IP cameras)."""
    probe = (
        '<?xml version="1.0" encoding="UTF-8"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
        'xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><e:Header><w:MessageID>uuid:silva-probe</w:MessageID>'
        '<w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To><w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe'
        '</w:Action></e:Header><e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>'
    ).encode()
    return sorted({ip for _data, ip in _udp_ask(probe, 3702, budget=budget, target="239.255.255.250", multicast=True)})


class NetworkDriver(Driver):
    name, label = "network", "Network device"

    def find(self, budget: float) -> list[dict]:
        found: dict[str, dict] = {}
        threads = []
        rows: list = []
        cams: list = []
        threads.append(threading.Thread(target=lambda: rows.extend(ssdp_search(budget))))
        threads.append(threading.Thread(target=lambda: cams.extend(onvif_cameras(budget))))
        for t in threads:
            t.start()
        for t in threads:
            t.join(budget + 1)
        for row in rows:
            ip = row["address"]
            info = _describe(row["location"]) if row.get("location") else {}
            info.update({k: row[k] for k in ("server", "st") if row.get(k)})
            name = info.get("friendlyName") or info.get("modelName") or info.get("manufacturer") or f"Device at {ip}"
            kind = "camera" if "camera" in json.dumps(info).lower() else "device"
            found[ip] = {"id": f"net-{ip}", "name": name, "kind": kind, "driver": self.name, "address": ip, "can": [], "info": info}
        for ip in cams:
            entry = found.setdefault(ip, {"id": f"net-{ip}", "name": f"Camera at {ip}", "driver": self.name, "address": ip,
                                          "can": [], "info": {}})
            entry["kind"] = "camera"
            entry["info"]["onvif"] = True
        return list(found.values())

    def status(self, device: dict) -> dict:
        ip = device.get("address", "")
        for port in (80, 443, 554, 8080):
            try:
                with socket.create_connection((ip, port), timeout=0.6):
                    return {"online": True, "on": None, "brightness": None}
            except OSError:
                continue
        return {"online": False, "on": None, "brightness": None}


DRIVERS: dict[str, Driver] = {d.name: d for d in (MonsterDriver(), PCDriver(), WizDriver(), GoveeDriver(), KasaDriver(),
                                                   HueDriver(), HomeAssistantDriver(), NetworkDriver())}


def driver_for(device: dict) -> Driver:
    return DRIVERS.get(str(device.get("driver") or ""), Driver())
