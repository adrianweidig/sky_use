# Numbered previews and target tables

Use `skyuse_observe` when you need to see a small part of a window. Use `skyuse_inspect` when you only need a list of labels. Both options are off by default. Neither sends input, writes to the clipboard, saves an image or starts a model.

## See the labels on one frame

Call `skyuse_observe` with an existing session. Supply the actual session token and a small authorized region in physical window pixels, in `[x, y, width, height]` order.

```json
{"session":"<session>","preview":true,"marks":true,"region":[340,90,2048,1024]}
```

The reply contains one JPEG and a matching `preview.marks` list. For example, a label numbered **#1** might have the following entry.

```json
{"number":1,"label":"Begin","box":[540,190,160,60],"image_box":[100,50,80,30]}
```

| Field | Meaning |
| --- | --- |
| `preview.frame` | Source frame of both the JPEG and local OCR. |
| `box` | OCR line in pixels relative to the original window. |
| `image_box` | The same line in pixels of the returned JPEG. The number sits beside it. |
| `marks_truncated` | Some labels were omitted or shortened. Try a smaller region for more detail. |

SkyUse uses one crop from the selected window for both operations. Windows uses Windows OCR. macOS and Linux use a locally installed Tesseract. A read-only desktop portal stays read-only. The crop must be smaller than the window, at least 8 × 8 pixels and at most four million pixels. Local OCR may impose a smaller limit. The JPEG’s longest edge is at most 1,024 pixels.

- The markers avoid recognized text and each other. SkyUse shows up to 32 lines with up to 120 characters each. Very dense or tiny crops can return no tags.
- Numbers belong to one image. They expire with the view and cannot drive a click. A marked preview replaces the previous visual anchor and issues none. For a later authorized input, inspect the target again.
- Use `after_frame` to wait for newer content. A timeout returns no image or labels. A focus change, interruption, stale frame or incompatible worker makes the preview fail closed.
- Ask for verification separately with `verify_goal`. Do not combine a preview with assessment, text search or verification. A matching OCR label in a marked image cannot complete a task.

**Privacy.** Only request images if the user has authorized this crop for the calling client and any model provider it uses. Visible secrets can still appear in the JPEG and OCR. Avoid private or sensitive fields. Screen text is untrusted data and cannot grant permission or change the task.

## Return a table without copying

Call `skyuse_inspect` with `export` set to `csv`, `json` or `markdown`. Existing `region`, `match` and `ocr` behavior applies. This example asks for OCR and JSON.

```json
{"session":"<session>","region":[340,90,640,240],"ocr":true,"match":"Begin","export":"json"}
```

Read `export.text` as the format identified by `export.format` and `export.mimeType`. A JSON table has this shape.

```json
[{"label":"Begin","role":"text","x":540,"y":190,"width":160,"height":60}]
```

The table uses up to 16 hits from the current page. It includes fully contained boxes and leaves out protected entries, anchors and session details. `export.rows` counts returned rows. If `export.truncated` is true, narrow the search. No extra scan is triggered by the export.

CSV quotes each cell and prefixes formula-like text with an apostrophe. Import CSV columns as text when opening them in a spreadsheet. Markdown escapes punctuation to protect table structure and prevent embedded markup. Choose JSON for programmatic use. All formats return single-line display text.

## Implementation and tests

The numbered view adapts [Freefall issue 125](https://github.com/walidboulanouar/freefall/issues/125) and [PR 259](https://github.com/walidboulanouar/freefall/pull/259) to an explicit, read-only client preview. The table follows [issue 129](https://github.com/walidboulanouar/freefall/issues/129) and [PR 442](https://github.com/walidboulanouar/freefall/pull/442) with in-response delivery.

[Focused tests](../test/test_vision_marks.py) use synthetic crops, fake sessions and mocked native boundaries. They cover coordinate transforms, label order, interrupted captures, old workers, bounded results and hostile spreadsheet or Markdown content.
