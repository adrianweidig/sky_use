"""Shared Deixis request format for the runtime and benchmark."""
import json

from .transport import image_url, post

BOX_SCHEMA = {"anyOf": [
    {"type":"object","properties":{"box":{"type":"array","minItems":4,"maxItems":4,
      "items":{"type":"integer","minimum":0,"maximum":1000}}},
     "required":["box"],"additionalProperties":False},
    {"type":"object","properties":{"not_found":{"const":True}},
     "required":["not_found"],"additionalProperties":False}
]}


def locate_image(endpoint, target, image):
    prompt = ("Locate the target on this GUI image and output its bounding box. "
              "Use integer coordinates on the 0–1000 image grid. "
              "If the target is missing or ambiguous, return { \"not_found\": true }. "
              "Return only JSON matching this schema.\n" + json.dumps(BOX_SCHEMA) +
              "\nTarget: " + json.dumps(target, ensure_ascii=False))
    result = post(endpoint, "/v1/chat/completions", {
        "messages":[{"role":"user","content":[
            {"type":"image_url","image_url":{"url":image_url(image)}},
            {"type":"text","text":prompt}]}],
        "temperature":0, "max_tokens":128,
        "chat_template_kwargs":{"enable_thinking":False},
        "structured_outputs":{"json":BOX_SCHEMA}})
    return json.loads(result["choices"][0]["message"]["content"])
