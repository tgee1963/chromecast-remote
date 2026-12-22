"""Finds Google TV devices on the local network over mDNS."""
from __future__ import annotations

import threading

from zeroconf import IPVersion, ServiceBrowser, Zeroconf

SERVICE_TYPE = "_androidtvremote2._tcp.local."


class TvDiscovery:
    """on_found(name, host) and on_error(message) are called from a background thread."""

    def __init__(self, on_found, on_error):
        self._on_found = on_found
        self._on_error = on_error
        self._stopped = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._run, name="discovery", daemon=True).start()

    def stop(self) -> None:
        self._stopped.set()

    def _run(self) -> None:
        try:
            zeroconf = Zeroconf(ip_version=IPVersion.V4Only)
        except OSError as e:
            self._on_error(str(e))
            return
        try:
            ServiceBrowser(zeroconf, SERVICE_TYPE, self)
            self._stopped.wait()
        finally:
            zeroconf.close()

    # Called by zeroconf.

    def add_service(self, zeroconf, service_type, name) -> None:
        info = zeroconf.get_service_info(service_type, name)
        if info is None or self._stopped.is_set():
            return
        for host in info.parsed_addresses(IPVersion.V4Only)[:1]:
            self._on_found(name.removesuffix("." + service_type), host)

    update_service = add_service

    def remove_service(self, zeroconf, service_type, name) -> None:
        pass
