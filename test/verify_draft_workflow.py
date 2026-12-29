"""Exercise a draft handoff with generated data and two fake Studio entries.

Run with python -I -B test/verify_draft_workflow.py. Only JSON goes to stdout.
The fixture coordinates the task switches explicitly. No Tk root, application,
clipboard, input worker, live connection or persistent workspace is involved.
"""
from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
import sys
from unittest import TestCase

from PIL import Image

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "scripts"),
                str(Path(__file__).resolve().parent)]
from test_studio_composer import Field, Value
from skydive_pipeline.local_events import assemble, parts
from skydive_pipeline.studio_composer import Composer, Draft
from skydive_pipeline.studio_live import request_text
from skydive_pipeline.task_workspace import TaskQueue


def run():
    check = TestCase()
    value = Value()
    composer = Composer(value)
    main, bar = Field(value), Field(value)
    composer.attach(main)
    composer.attach(bar)
    path = "draft/order.txt"
    original = "Büro München\nDeux cartons de café\n配送は金曜日"
    corrected = original.replace("Deux", "Trois")
    separate = "Réunion\nΔευτέρα"
    final = corrected + "\nAbholung bestätigt"

    with closing(TaskQueue()) as tasks:
        tasks.add("supply", "Office supplies")
        tasks.add("calendar", "Schedule")
        tasks.apply(dict(type="activate", taskID="supply"))
        main.edit(original)
        start = original.index("Deux")
        bar.selection = (start, start + 4)
        bar.icursor(start)
        bar.edit(corrected, start + 5)
        main.trigger("<<Undo>>")
        check.assertEqual(Draft.read(main), Draft(original, start, (start, start + 4)))
        bar.trigger("<<Redo>>")
        check.assertEqual(main.get(), corrected)
        with check.assertRaises(ValueError):
            request_text(main.get())
        check.assertEqual(request_text(main.get().splitlines()[0]), "Büro München")

        # A text payload is a note, never an accepted media attachment.
        # The first chunk ends inside the two-byte encoding of ü.
        data = main.get().encode("utf-8")
        text_parts = parts("order", data, size=2)
        with check.assertRaises(UnicodeDecodeError):
            text_parts[0].data.decode("utf-8")
        with check.assertRaisesRegex(ValueError, "^invalid_attachment$"):
            tasks.attach(tasks.active, "user", data)
        tasks.write_parts(tasks.active, path, "order", text_parts,
                          expected_bytes=len(data), revision=tasks.revision)
        check.assertEqual(tasks.read("supply", path), corrected)

        output = BytesIO()
        with Image.new("RGB", (72, 48), "#a5c5d3") as picture:
            picture.paste("#173547", (8, 8, 48, 36))
            picture.save(output, format="JPEG")
        jpeg = output.getvalue()
        seq = tasks.attach(tasks.active, "user", jpeg, caption="Sample")
        image_parts = tasks.attachment(tasks.active, seq, "sample", size=113)
        check.assertGreater(len(image_parts), 2)
        check.assertEqual(tasks.history("supply", kind="image")[0].sequence, seq)
        check.assertEqual(len(tasks.history("supply")), 1)

        # Pause with a pending edit. Clear the editor before loading another task.
        main.edit(corrected + " ?", defer=True)
        composer.clear()
        tasks.pause("supply")
        tasks.apply(dict(type="activate", taskID="calendar"))
        value.set("")
        main.flush()
        bar.trigger("<<Undo>>")
        check.assertEqual(main.get(), "")
        bar.edit(separate)
        tasks.write(tasks.active, path, bar.get(), revision=tasks.revision)
        with check.assertRaisesRegex(ValueError, "^attachment_unavailable$"):
            tasks.attachment(tasks.active, seq, "sample")

        # Reject the previous task's transfer mixed into the current one.
        other = parts("calendar", separate.encode("utf-8"), size=2)
        revision = tasks.revision
        mixed = (other[0], *text_parts[1:])
        with check.assertRaisesRegex(ValueError, "^invalid_part$"):
            tasks.write_parts(tasks.active, path, "order", mixed,
                              expected_bytes=len(data), revision=revision)
        check.assertEqual(tasks.revision, revision)
        check.assertEqual(tasks.read("calendar", path), separate)
        check.assertEqual(tasks.read("supply", path), corrected)

        tasks.pause("calendar")
        tasks.apply(dict(type="activate", taskID="supply"))
        value.set(tasks.read(tasks.active, path))
        main.trigger("<<Undo>>")
        bar.trigger("<<Redo>>")
        check.assertEqual(main.get(), corrected)
        with check.assertRaisesRegex(ValueError, "^invalid_part$"):
            assemble("sample", image_parts[:-1], expected_bytes=len(jpeg))
        with check.assertRaisesRegex(ValueError, "^invalid_part$"):
            assemble("sample", (image_parts[1], image_parts[0], *image_parts[2:]),
                     expected_bytes=len(jpeg))
        check.assertEqual(assemble("sample", image_parts, expected_bytes=len(jpeg)), jpeg)
        main.edit(final)
        tasks.write(tasks.active, path, main.get(), revision=tasks.revision)
        snapshot = tasks.checkpoint()
        tasks.write(tasks.active, path, "Later", revision=tasks.revision)
        composer.clear()
        value.set("")

    # A checkpoint carries notes but no current task, private history or media.
    with closing(TaskQueue()) as restored:
        restored.restore(snapshot, revision=0)
        check.assertIsNone(restored.active)
        check.assertEqual(len(restored.list(state="paused")), 2)
        with check.assertRaisesRegex(ValueError, "^task_not_active$"):
            restored.require_active()
        check.assertEqual(restored.files(None), ())
        for key, expected in (("supply", final), ("calendar", separate)):
            check.assertEqual(restored.files(key), (path,))
            check.assertEqual(restored.read(key, path), expected)
            check.assertEqual(restored.history(key), ())
            with check.assertRaisesRegex(ValueError, "^attachment_unavailable$"):
                restored.attachment(key, seq, "sample")
        restored.apply(dict(type="activate", taskID="supply"))
        restored.require_active()
        value.set(restored.read(restored.active, path))
        bar.trigger("<<Undo>>")
        check.assertEqual(main.get(), final)
        with check.assertRaises(ValueError):
            request_text(bar.get())

    check.assertTrue(tasks.closed and restored.closed)
    return dict(method="skyuse-draft-workflow-v1", passed=True, fixture="in_memory",
                simulated_fields=2, cross_field_undo_redo=True, selection_restored=True,
                single_line_control_accepted=True, multiline_request_rejections=2,
                original_lines=len(original.splitlines()), final_lines=len(final.splitlines()),
                tasks=2, same_note_path_isolated=True, pending_edit_isolated=True,
                text_note=dict(utf8_bytes=len(data), parts=len(text_parts),
                               split_codepoint=True, exact=True, media_upload_rejected=True),
                jpeg=dict(bytes=len(jpeg), parts=len(image_parts), exact=True),
                rejected_transfers=["mixed_note_parts", "incomplete_jpeg", "reordered_jpeg"],
                cross_task_attachment_blocked=True, restored_paused=2,
                restored_history_entries=0, restored_media_available=False,
                explicit_resume_verified=True, workspaces_closed=True,
                os_input=False, real_widgets=False, clipboard=False, network=False)


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
