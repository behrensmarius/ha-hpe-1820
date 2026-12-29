"""Client for the web interface of HPE OfficeConnect 1820 switches."""

from __future__ import annotations

import asyncio
from html import unescape
import json
import re

import aiohttp

from .models import Port, SwitchAuthError, SwitchData, SwitchError

_TIMEOUT = aiohttp.ClientTimeout(total=30)
_BASE = "htdocs/pages/base/"
_SWITCHING = "htdocs/pages/switching/"


class _LoginNeeded(Exception):
    """The session has expired."""


class SwitchClient:
    """Reads and changes a switch through its web pages."""

    NEEDS_SAVE = True
    NEEDS_MEMBER = False
    hint = ""

    def __init__(self, host: str, username: str, password: str) -> None:
        """Initialize."""
        self._base = f"http://{host}"
        self._credentials = {"username": username, "password": password}
        self._session: aiohttp.ClientSession | None = None
        self._logged_in = False
        self.vlan_page: str | None = None

    async def close(self) -> None:
        """Log out, because the switch allows only a few sessions."""
        if self._session is None:
            return
        if self._logged_in:
            try:
                await self._raw("htdocs/pages/main/logout.lsp")
            except (SwitchError, _LoginNeeded):
                pass
        self._logged_in = False
        await self._session.close()
        self._session = None

    async def _raw(
        self,
        path: str,
        data: list[tuple[str, str]] | dict[str, str] | None = None,
        *,
        login: bool = False,
    ) -> str:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                cookie_jar=aiohttp.CookieJar(unsafe=True, quote_cookie=False),
                timeout=_TIMEOUT,
            )
        try:
            async with self._session.request(
                "GET" if data is None else "POST",
                f"{self._base}/{path}",
                data=data,
                headers={"Referer": f"{self._base}/htdocs/pages/main/main.lsp"},
                allow_redirects=False,
            ) as response:
                body = (await response.read()).decode("utf-8", "replace")
                if login:
                    return body
                if response.status in (301, 302, 303, 307, 401, 403):
                    raise _LoginNeeded
                if response.status != 200:
                    raise SwitchError(f"{path}: HTTP {response.status}")
                return body
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SwitchError(f"{path}: {err or type(err).__name__}") from err

    async def _login(self) -> None:
        self._logged_in = False
        if self._session:
            self._session.cookie_jar.clear()
        await self._raw("htdocs/login/login.lsp", login=True)
        answer = await self._raw(
            "htdocs/login/login.lua", self._credentials, login=True
        )
        try:
            result = json.loads(answer)
        except ValueError as err:
            raise SwitchError("login: unexpected answer") from err
        if error := result.get("error"):
            # Anything that is not about the credentials passes by itself.
            if re.search(r"session|maximum|busy|timeout", str(error), re.I):
                raise SwitchError(f"login: {error}")
            raise SwitchAuthError(f"login: {error}")
        if not result.get("redirect"):
            raise SwitchError("login: unexpected answer")
        self._logged_in = True

    async def _page(
        self, path: str, data: list[tuple[str, str]] | dict[str, str] | None = None
    ) -> str:
        """Load a page and log in when needed."""
        if self._logged_in:
            try:
                return await self._raw(path, data)
            except _LoginNeeded:
                pass
        await self._login()
        try:
            return await self._raw(path, data)
        except _LoginNeeded as err:
            raise SwitchError("the session was closed right after the login") from err

    async def fetch(self, *, vlans: bool) -> SwitchData:
        """Read the switch."""
        data = parse_dashboard(await self._page(f"{_BASE}dashboard.lsp"))
        parse_ports(await self._page(f"{_BASE}port_summary.lsp"), data)
        if vlans:
            self.vlan_page = await self._page(f"{_SWITCHING}vlan_status.lsp")
            data.vlans = parse_vlan_names(self.vlan_page)
            for vlan in data.vlans:
                page = await self._page(f"{_SWITCHING}vlan_per_port.lsp?vlan={vlan}")
                parse_members(page, vlan, data)
        return data

    async def _set_member(self, vlan: int, number: int, mode: str) -> None:
        await self._page(
            f"{_SWITCHING}vlan_per_port_modal.lsp",
            {
                "part_tagg_sel[]": mode,
                "vlan": str(vlan),
                "intfStr": str(number),
                "part_exclude": "yes",
                "parentQStr": f"?vlan={vlan}",
                "b_modal1_clicked": "b_modal1_submit",
            },
        )

    async def set_port_vlan(
        self, port: Port, untagged: int, tagged: frozenset[int]
    ) -> None:
        """Change the memberships that differ.

        The switch removes the port from its old untagged VLAN by itself. New
        memberships come first, because a port must always be in one VLAN.
        """
        if port.untagged_vlan != untagged:
            await self._set_member(untagged, port.number, "untagged")
        for vlan in sorted(tagged - port.tagged_vlans):
            await self._set_member(vlan, port.number, "tagged")
        for vlan in sorted(port.tagged_vlans - tagged - {untagged}):
            await self._set_member(vlan, port.number, "exclude")

    async def create_vlan(
        self, vlan_id: int, name: str, ports: frozenset[int]
    ) -> None:
        """Create a VLAN and name it."""
        await self._page(
            f"{_SWITCHING}vlan_status_modal.lsp",
            {
                "vlan_id_range": str(vlan_id),
                "vlancount": "1",
                "b_modal1_clicked": "b_modal1_submit",
            },
        )
        if name:
            await self._page(
                f"{_SWITCHING}vlan_status_edit_modal.lsp",
                {
                    "vlan_name": name[:32],
                    "vlan": str(vlan_id),
                    "b_modal1_clicked": "b_modal1_submit",
                },
            )

    async def delete_vlan(self, vlan_id: int) -> None:
        """Delete a VLAN."""
        await self._page(
            f"{_SWITCHING}vlan_status.lsp",
            {
                "chkrow[]": str(vlan_id),
                "b_form1_dt_remove": "Remove",
                "b_form1_clicked": "b_form1_dt_remove",
            },
        )

    async def set_poe(self, number: int, on: bool) -> None:
        """Not offered: the PoE models have not been tested."""
        raise SwitchError("PoE is not supported")

    async def save(self) -> None:
        """Store the running configuration."""
        await self._page("htdocs/lua/ajax/save_cfg.lua?save=1", {})


def _table(page: str) -> list[list[str]]:
    """Return the rows of the JavaScript table that every page contains."""
    match = re.search(r"var aDataSet = \[(.*?)\n\];", page, re.S)
    if match is None:
        raise SwitchError("page without table")
    return [
        [
            unescape(cell.replace("\\'", "'"))
            for cell in re.findall(r"'((?:[^'\\]|\\.)*)'", line)
        ]
        for line in match[1].splitlines()
        if line.startswith("[")
    ]


def parse_dashboard(page: str) -> SwitchData:
    """Parse ``dashboard.lsp``."""

    def text(key: str) -> str:
        match = re.search(rf'id="{key}"[^>]*>\s*([^<]*)', page)
        return unescape(match[1]).strip() if match else ""

    def percent(key: str) -> float | None:
        match = re.match(r"\d+", text(f"{key}_prog_bar_val"))
        return float(match[0]) if match else None

    serial = text("serial_number")
    if not serial:
        raise SwitchError("dashboard.lsp has an unknown layout")
    name = re.search(r'id="sys_name"[^>]*value="([^"]*)"', page)
    uptime = {
        unit: int(count)
        for count, unit in re.findall(r"(\d+) (day|hour|min|sec)", text("sys_up_time"))
    }
    return SwitchData(
        unique_id=serial.lower(),
        serial=serial,
        name=unescape(name[1]) if name else "",
        model=text("sys_descr").split(",")[0] or "HPE OfficeConnect 1820",
        firmware=text("sw_version") or None,
        uptime=(
            uptime.get("day", 0) * 86400
            + uptime.get("hour", 0) * 3600
            + uptime.get("min", 0) * 60
            + uptime.get("sec", 0)
        )
        if uptime
        else None,
        cpu=percent("cpu_util"),
        memory=percent("mem_util"),
    )


def parse_ports(page: str, data: SwitchData) -> None:
    """Parse ``port_summary.lsp``; trunk groups are left out."""
    for row in _table(page):
        if len(row) < 8 or not row[1].isdigit():
            continue
        speed = re.match(r"(\d+) ([MG])bps", row[7])
        data.ports[int(row[1])] = Port(
            number=int(row[1]),
            description=row[2],
            enabled=row[3] == "Enabled",
            link=row[5] == "Link Up",
            speed=int(speed[1]) * (1000 if speed[2] == "G" else 1) if speed else None,
            full_duplex="Half" not in row[7] if speed else None,
        )
    if not data.ports:
        raise SwitchError("port_summary.lsp lists no ports")


def parse_vlan_names(page: str) -> dict[int, str]:
    """Parse ``vlan_status.lsp``."""
    return {int(row[1]): row[2] for row in _table(page) if row[1].isdigit()}


def parse_members(page: str, vlan: int, data: SwitchData) -> None:
    """Parse ``vlan_per_port.lsp`` of one VLAN."""
    if not re.search(rf'<option[^>]*value="{vlan}" selected', page):
        raise SwitchError(f"the switch did not show VLAN {vlan}")
    for row in _table(page):
        port = data.ports.get(int(row[1])) if row[1].isdigit() else None
        if port and row[2] == "Untagged":
            port.untagged_vlan = vlan
        elif port and row[2] == "Tagged":
            port.tagged_vlans |= {vlan}
