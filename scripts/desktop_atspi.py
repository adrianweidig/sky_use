"""AT-SPI names and keyboard roles for one process and one visible window."""
from time import perf_counter as clock


class Accessibility:
    def __init__(self):
        try:
            import gi
            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi
        except (ImportError, ValueError):
            raise RuntimeError("AT-SPI fehlt. python3-gi und gir1.2-atspi-2.0 einrichten.") from None
        self.api = Atspi
        Atspi.init()
        Atspi.set_timeout(200, 400)

    @staticmethod
    def children(node):
        for i in range(node.get_child_count()):
            child = node.get_child_at_index(i)
            if child is not None:
                yield child

    def read(self, window, focus):
        api = self.api
        end = clock() + (.5 if focus else 1.2)
        roots = []
        for app in self.children(api.get_desktop(0)):
            if app.get_process_id() != window.pid:
                continue
            for top in self.children(app):
                if top.get_name() == window.title and top.get_state_set().contains(api.StateType.SHOWING):
                    roots.append(top)
        if len(roots) != 1:
            raise RuntimeError("Kein eindeutiges AT-SPI-Fenster. Für Beschriftungen OCR verwenden.")
        pending, rows = [roots[0]], []
        x, y = window.bounds[:2]
        count = 0
        while pending:
            count += 1
            if count > 900 or clock() > end:
                raise RuntimeError("AT-SPI-Suche unvollständig. OCR verwenden.")
            node = pending.pop()
            node.clear_cache()
            flags = node.get_state_set()
            role = node.get_role()
            if flags.contains(api.StateType.DEFUNCT):
                continue
            editable = flags.contains(api.StateType.EDITABLE) or role in (
                api.Role.ENTRY, api.Role.COMBO_BOX, api.Role.SPIN_BUTTON)
            private = role == api.Role.PASSWORD_TEXT
            if focus and flags.contains(api.StateType.FOCUSED):
                if not flags.contains(api.StateType.SHOWING) or not flags.contains(api.StateType.ENABLED):
                    raise RuntimeError("Tastaturziel nicht prüfbar. Eingabe angehalten.")
                kind = "private" if private else "edit" if editable else "control"
                return kind, (node.get_process_id(), node.path)
            if private or not flags.contains(api.StateType.SHOWING):
                continue
            if not focus and not editable and count != 1:
                name = node.get_name()
                if name and len(name) <= 250 and node.get_component_iface():
                    r = node.get_extents(api.CoordType.SCREEN)
                    rows.append(dict(label=name, role=node.get_role_name(),
                                     box=[r.x-x, r.y-y, r.width, r.height]))
            pending.extend(self.children(node))
        if focus:
            raise RuntimeError("Tastaturziel nicht prüfbar. Eingabe angehalten.")
        return rows
