"""Report only acknowledged stages of a drag, never a user's cursor position."""


class Drag:
    def __init__(self):
        self.phase=None
        self.last=None
        self.moves=0

    def begin(self):
        # If the system call fails the host cannot prove the button state.
        self.phase="press_requested"

    def pressed(self,point):
        self.phase="pressed"
        self.last=list(point)

    def moved(self,point):
        self.phase="moving"
        self.moves+=1
        self.last=list(point)

    def released(self):
        self.phase="released"

    def error(self):
        if not self.phase or self.phase=="released":return {}
        record=dict(action="drag",phase=self.phase,moves=self.moves)
        if self.last is not None:record["last_sent_point"]=self.last
        return dict(partial_input=record,check_effect_before_retry=True)
