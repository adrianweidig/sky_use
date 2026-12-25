"""AT-SPI names and keyboard roles for one process and one visible window."""
from time import perf_counter as clock


def element_box(node, window, coord, aligned):
    """Translate a screen extent or an anchored GTK 4 window extent into crop pixels."""
    x, y, width, height = window.bounds
    r = node.get_extents(coord.SCREEN)
    if r.width <= 0 or r.height <= 0:
        return None
    left, top = r.x - x, r.y - y
    if (r.x, r.y) == (0, 0):
        # GTK 4 can report (0,0) for *every* control while WINDOW is
        # accurate. Do not guess shadow insets or apply an assumed DPI scale.
        if not aligned():
            raise RuntimeError("AT-SPI-Fenstermaße nicht eindeutig. OCR verwenden.")
        local = node.get_extents(coord.WINDOW)
        if (local.width, local.height) != (r.width, r.height):
            raise RuntimeError("AT-SPI-Skalierung nicht eindeutig. OCR verwenden.")
        left, top = local.x, local.y
    if left < 0 or top < 0 or left + r.width > width or top + r.height > height:
        return None
    return [left, top, r.width, r.height]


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
        aligned = None

        def aligned_origin():
            nonlocal aligned
            if aligned is None:
                root = roots[0].get_extents(api.CoordType.SCREEN)
                aligned = (root.x, root.y, root.width, root.height) == tuple(window.bounds)
            return aligned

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
                if node.get_process_id() != window.pid or not node.path:
                    raise RuntimeError("Tastaturziel nicht prüfbar. Eingabe angehalten.")
                kind = "private" if private else "edit" if editable else "control"
                if focus == "edit_bounds":
                    if (kind != "edit" or not flags.contains(api.StateType.EDITABLE)
                            or role not in (api.Role.ENTRY, api.Role.TEXT) or not node.get_component_iface()):
                        return kind, None, None
                    extent = element_box(node, window, api.CoordType, aligned_origin)
                    return kind, (window.pid, node.path), extent
                return kind, (window.pid, node.path)
            if private or not flags.contains(api.StateType.SHOWING):
                continue
            if not focus and not editable and count != 1:
                name = node.get_name()
                if name and len(name) <= 250 and node.get_component_iface():
                    try:
                        box = element_box(node, window, api.CoordType, aligned_origin)
                    except Exception:
                        # Do not let an uncertain duplicate make another button
                        # appear unique. Auto lookup can still try local OCR.
                        raise RuntimeError("AT-SPI-Position nicht prüfbar. OCR verwenden.") from None
                    if box is not None:
                        rows.append(dict(label=name, role=node.get_role_name(), box=box))
            pending.extend(self.children(node))
        if focus:
            raise RuntimeError("Tastaturziel nicht prüfbar. Eingabe angehalten.")
        return rows
