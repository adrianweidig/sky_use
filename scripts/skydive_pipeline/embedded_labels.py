"""Narrow equality checks for a pinned, embedded WebView2 application.

The private client continues to drop other processes from its action table.
This projection is local to draft verification and observation. It is never
installed as an action table or eligible for an accessibility press.
"""
from types import SimpleNamespace
from .background_actions import Refused, UIA_ROLES, named, projected_box


class EmbeddedLabels:
    def __init__(self, client, window, bounds, recipient):
        self.client, self.bounds = client, bounds
        self.window, self.recipient = window, recipient
        self.provider = None

    def project(self, table, step):
        if (not self.recipient or not getattr(self.client, "window_pin", None)
                or step["action"] not in ("verify_delivery", "draft")):
            return table
        keys = ("label",) if step["action"] == "draft" else ("message", "link", "file", "progress")
        labels = list(dict.fromkeys([self.recipient["label"], *(step[k] for k in keys)]))
        if any(named(table, name) for name in labels):
            if self.provider:
                raise Refused("provider_changed")
            return table
        if table.truncated:
            raise Refused("incomplete_controls")
        # No scope expansion on a partial or mixed match. The OS must attest
        # to a single live child, same window, process ancestry and runtime.
        import engine
        hwnd, pid = map(int, self.window.split("."))
        result = engine.native("hosted_labels", hwnd=hwnd, pid=pid, names=labels)
        provider = result.get("provider")
        if not provider and not self.provider:
            return table
        if not provider or (self.provider and self.provider != provider):
            raise Refused("provider_changed")
        self.provider = provider
        frame = self.client.session.ring.newest()
        rows = {}
        for n, hit in enumerate(result["matches"], 1):
            role = hit["role"]
            role = "document" if role == "multiline" else UIA_ROLES.get(role, role)
            rect = projected_box(hit["box"], self.bounds, frame, table)
            rows[n] = dict(role=role, title=labels[hit["index"]], enabled=hit["enabled"],
                           **dict(zip("xywh", rect)))
        return SimpleNamespace(width=table.width, height=table.height, frame_seq=table.frame_seq,
                               elements=rows, truncated=False)
