"""Generated text and fake fields. No Tk windows, focus, devices or application startup."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.studio_composer import Composer, Draft


class Value:
    def __init__(self):
        self.text=""
        self.writes=[]

    def trace_add(self,what,callback):
        assert what=="write"
        self.writes.append(callback)

    def set(self,value):
        self.text=value
        for callback in self.writes:
            callback()

    def get(self):
        return self.text


class Field:
    def __init__(self, value):
        self.value=value
        self.cursor=0
        self.selection=None
        self.state="normal"
        self.bindings={}
        self.pending=[]

    def bind(self,event,action,add=None):
        self.bindings[event]=action

    def trigger(self,event):
        return self.bindings[event](None)

    def get(self):
        return self.value.get()

    def index(self,key):
        if key=="insert":
            return self.cursor
        return self.selection[int(key=="sel.last")]

    def cget(self,key):
        assert key=="state"
        return self.state

    def winfo_exists(self):
        return True

    def selection_present(self):
        return self.selection is not None

    def selection_clear(self):
        self.selection=None

    def selection_from(self,i):
        self.anchor=i

    def selection_to(self,j):
        self.selection=tuple(sorted((self.anchor,j)))

    def icursor(self,index):
        self.cursor=index

    def after_idle(self,fn):
        self.pending.append(fn)

    def flush(self):
        pending,self.pending=self.pending,[]
        for fn in pending:
            fn()

    def edit(self, value, cursor=None, event="<KeyPress>", defer=False):
        self.trigger(event)
        self.value.set(value)
        self.cursor=len(value) if cursor is None else cursor
        self.selection=None
        if not defer:
            self.flush()


class ComposerTests(unittest.TestCase):
    def setUp(self):
        self.tick=0.
        self.value=Value()
        self.editor=Composer(self.value,clock=lambda:self.tick)
        self.main,self.bar=Field(self.value),Field(self.value)
        self.editor.attach(self.main)
        self.editor.attach(self.bar)

    def test_grouping_and_cross_view_undo(self):
        f=self.main
        for text in ("H","He","Hel","Hell","Hello"):
            f.edit(text)
            self.tick+=.1
        self.tick+=.9
        f.edit("Hello!")
        f.trigger("<FocusOut>")
        self.bar.icursor(6)
        self.assertEqual(self.bar.trigger("<Control-z>"),"break")
        self.assertEqual((f.get(),self.bar.cursor),("Hello",5))
        self.bar.trigger("<<Undo>>")
        self.assertEqual(f.get(),"")
        self.bar.trigger("<Control-y>")
        self.assertEqual(f.get(),"Hello")
        self.bar.trigger("<Control-Shift-Z>")
        self.assertEqual(f.get(),"Hello!")
        self.assertNotIn("Hello",repr(Draft.read(f)))

    def test_atomic_selection_and_redo_branch(self):
        f=self.main
        self.value.set("One Two Three")
        f.selection=(4,7)
        f.cursor=4
        f.edit("One Ää Three",6,event="<<Paste>>")
        f.trigger("<<Undo>>")
        self.assertEqual(Draft.read(f),Draft("One Two Three",4,(4,7)))
        self.assertEqual(f.anchor,7)
        f.edit("One Three",4,event="<<Cut>>")
        f.trigger("<<Redo>>")
        self.assertEqual(f.get(),"One Three")

    def test_forward_and_backward_deletion_are_separate_groups(self):
        f=self.main
        self.value.set("abcdef")
        f.cursor=3
        f.edit("abdef",2)
        f.edit("adef",1)
        f.edit("aef",1)
        f.edit("af",1)
        f.trigger("<<Undo>>")
        self.assertEqual(Draft.read(f),Draft("adef",1))
        f.trigger("<<Undo>>")
        self.assertEqual(Draft.read(f),Draft("abcdef",3))

    def test_programmatic_change_or_submit_erases_history_even_with_queued_idle(self):
        f=self.main
        f.edit("Previous")
        f.edit("Submitted",defer=True)
        self.editor.clear()
        self.value.set("")
        f.flush()
        self.bar.trigger("<<Undo>>")
        self.assertEqual(f.get(),"")
        f.edit("Private fixture")
        self.value.set("Replacement")
        self.bar.trigger("<<Undo>>")
        self.assertEqual(f.get(),"Replacement")
        self.assertEqual(len(self.editor._previous),0)
        self.assertEqual(len(self.editor._next),0)

    def test_bounded_edits_and_inactive_field(self):
        f=self.main
        for i in range(75):
            f.edit("Entry "+str(i),event="<<Paste>>")
        self.assertEqual(len(self.editor._previous),64)
        f.state="disabled"
        f.trigger("<<Undo>>")
        self.assertEqual(f.get(),"Entry 74")
        f.state="normal"
        f.edit("a"*1025)
        self.assertFalse(self.editor._previous)
        f.trigger("<<Undo>>")
        self.assertEqual(len(f.get()),1025)


if __name__=="__main__":
    unittest.main()
