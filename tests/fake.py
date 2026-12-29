"""Simulated switch with the page layout of a J9979A."""

from aiohttp import web

USER, PASSWORD = "admin", "geheim"


class FakeSwitch:
    """State and pages."""

    UNIQUE_ID = "cn00test00"

    def __init__(self):
        self.password = PASSWORD
        self.sessions = set()
        self.broken = self.ignore_writes = self.saved = False
        self.vlans = {1: "default", 10: "mgmt", 20: "iot", 30: "guest"}
        self.member = {v: {} for v in self.vlans}
        for port, vlan in ((1, 1), (2, 10), (3, 20), (4, 30)):
            self.member[vlan][port] = "Untagged"
        self.member[30][2] = "Tagged"

    def assignment(self):
        return {
            port: (
                next(v for v, m in self.member.items() if m.get(port) == "Untagged"),
                {v for v, m in self.member.items() if m.get(port) == "Tagged"},
            )
            for port in range(1, 5)
        }

    def app(self):
        app = web.Application()
        app.router.add_route("*", "/{path:.+}", self.handle)
        return app

    async def handle(self, request):
        if self.broken:
            return web.Response(status=500)
        page = request.match_info["path"].rsplit("/", 1)[-1]
        form = await request.post()
        html = lambda text: web.Response(text=text, content_type="text/html")
        if page == "login.lsp":
            return html("login")
        if page == "login.lua":
            if (form["username"], form["password"]) != (USER, self.password):
                return web.Response(status=400, text='{"error": "Invalid credentials"}')
            answer = html('{"redirect": "/htdocs/pages/main/main.lsp", "username": "admin"}')
            session = f"s{len(self.sessions)}"
            self.sessions.add(session)
            answer.set_cookie("SID", session)
            return answer
        if request.cookies.get("SID") not in self.sessions:
            return web.Response(status=303, headers={"Location": "/htdocs/login/login.lsp"})
        if page == "logout.lsp":
            self.sessions.discard(request.cookies["SID"])
            return html("")
        if page == "save_cfg.lua":
            self.saved = True
            return html("ok")
        if form and not self.ignore_writes:
            self.write(page, form)
        return html(getattr(self, "p_" + page.split(".")[0], lambda _: "")(request.query))

    def write(self, page, form):
        if page == "vlan_per_port_modal.lsp":
            assert form["b_modal1_clicked"] == "b_modal1_submit"
            vlan, port, mode = int(form["vlan"]), int(form["intfStr"]), form["part_tagg_sel[]"]
            if mode == "untagged":
                for member in self.member.values():
                    if member.get(port) == "Untagged":
                        del member[port]
            if mode == "exclude":
                self.member[vlan].pop(port, None)
            else:
                self.member[vlan][port] = mode.capitalize()
        elif page == "vlan_status_modal.lsp":
            self.vlans[int(form["vlan_id_range"])] = ""
            self.member[int(form["vlan_id_range"])] = {}
        elif page == "vlan_status_edit_modal.lsp":
            self.vlans[int(form["vlan"])] = form["vlan_name"]
        elif page == "vlan_status.lsp":
            assert form["b_form1_clicked"] == "b_form1_dt_remove"
            del self.vlans[int(form["chkrow[]"])], self.member[int(form["chkrow[]"])]

    @staticmethod
    def table(rows):
        box = '<input type="checkbox" class="chkrow" name="chkrow[]" id="chkrow_1" value="1"><label></label>'
        return "\nvar aDataSet = [\n" + "\n,\n".join(
            "[" + ", ".join(f"'{c}'" for c in (box, *row)) + "]" for row in rows
        ) + "\n];\n"

    def p_dashboard(self, _):
        return """<td class="v" id="sys_descr">HPE OfficeConnect Switch 1820 8G J9979A,  PT.02.19,  Linux 3.6.5</td>
<input class="fp_inputfield" type="text" id="sys_name" name="sys_name" size="20" maxlength="64"
value="switch4">
<td class="v" id="sys_up_time">35 days, 5 hours, 57 mins, 44 secs</td>
<td class="v" id="sw_version" colspan="2">PT.02.19</td>
<td class="v" id="serial_number" colspan="2">CN00TEST00</td>
<div class="b" id="cpu_util_prog_bar"></div>
<div class="b" id="cpu_util_prog_bar_val">15 %</div>
<div class="b" id="mem_util_prog_bar_val">36 %</div>"""

    def p_port_summary(self, _):
        return self.table(
            [
                ("1", "Bob\\'s", "Enabled", "Normal", "Link Up", "Auto", "1000 Mbps", "1518"),
                ("2", "", "Disabled", "Normal", "Link Down", "Auto", "", "1518"),
                ("3", "", "Enabled", "Normal", "Link Down", "Auto", "", "1518"),
                ("4", "", "Enabled", "Normal", "Link Up", "Auto", "10 Mbps Half Duplex", "1518"),
                ("TRK1", "", "Enabled", "Normal", "Link Down", "Trunk", "", "1518"),
            ]
        )

    def p_vlan_status(self, _):
        return self.table((str(v), n, "Static") for v, n in self.vlans.items())

    def p_vlan_per_port(self, query):
        vlan = int(query["vlan"])
        options = "".join(
            f'<option id="vlan_sel_{v}" value="{v}"{" selected=" + chr(34) + "selected" + chr(34) if v == vlan else ""}>{v}</option>'
            for v in self.vlans
        )
        names = [*map(str, range(1, 5)), "TRK1"]
        return options + self.table(
            (n, self.member[vlan].get(int(n), "Excluded") if n.isdigit() else "Untagged")
            for n in names
        )
