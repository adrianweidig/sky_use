"""The optional Freefall session adapter. Core-only commands do not import the companion."""
from freefall.server.session import Session


class WindowSession(Session):
    """The desktop already owns the same process-wide Freefall input lease."""

    def brain(self, *args, **kwargs):
        from skydive_pipeline.studio_bound_planner import build_brain
        brain = build_brain(super().brain, self.cfg, *args, **kwargs)
        self.ws.planner = brain
        brain.hints.append("This is a live crop of one window. Use only visible targets. "
                           "After an action that replaces this view, end the turn and inspect the next image. "
                           "Do not repeat acknowledged actions. Type into a focused field directly.")
        # Completion checks by a text-only service need evidence from the
        # current crop. Never give it other labels from the app's AX tree.
        if getattr(brain.decider, "requires_text_evidence", False):
            brain._app_state = self.ws.read_labels
        if not brain.cfg.dry_run:
            brain.acting = self.ws.borrow_input
            if self.ws.options.provider:
                # Only an observed role enters the gate. The desktop rechecks
                # the retained local identity before any planned typing.
                brain.client_focus = self.ws.client_focus
        return brain
