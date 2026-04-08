"""
Reference client: send bounding boxes to server_dec_4_rcvd copy.py (POST /anno).

Wire format (Content-Format 42 = application/octet-stream):
  - 4 bytes: uint32 little-endian = number of boxes (n)
  - n * 24 bytes: n rows of 6 × float32 LE per row:
      obj  — confidence in 0..1 (displayed as % on server)
      cat  — class id (integer stored as float)
      x0, y0, x1, y1 — box corners in the same coordinate space as your RTSP frame / ratio on server
"""

from __future__ import annotations

import argparse
import asyncio
import struct
from typing import Iterable, Tuple

from aiocoap import Context, Message
from aiocoap.numbers.codes import Code
from aiocoap.numbers.contentformat import ContentFormat

BoxRow = Tuple[float, float, float, float, float, float]


def encode_bboxes(rows: Iterable[BoxRow]) -> bytes:
    rows = list(rows)
    out = bytearray(struct.pack("<I", len(rows)))
    for r in rows:
        if len(r) != 6:
            raise ValueError("each box must be (obj, cat, x0, y0, x1, y1)")
        out.extend(struct.pack("<6f", *r))
    return bytes(out)


async def post_anno(host: str, port: int, payload: bytes) -> None:
    uri = f"coap://{host}:{port}/anno"
    ctx = await Context.create_client_context()
    try:
        req = Message(code=Code.POST, uri=uri, payload=payload)
        req.opt.content_format = int(ContentFormat.OCTETSTREAM)
        resp = await ctx.request(req).response
        print(f"response code: {resp.code} ({int(resp.code)})  payload: {resp.payload!r}")
    finally:
        await ctx.shutdown()


def main() -> None:
    p = argparse.ArgumentParser(description="POST bbox batch to CoAP /anno (CF 42)")
    p.add_argument("--host", default="192.168.0.241", help="CoAP server host")
    p.add_argument("--port", type=int, default=5683, help="CoAP UDP port")
    args = p.parse_args()

    demo = [
        (0.92, 3.0, 10.0, 20.0, 100.0, 80.0),
        (0.71, 1.0, 200.0, 50.0, 280.0, 120.0),
    ]
    payload = encode_bboxes(demo)
    asyncio.run(post_anno(args.host, args.port, payload))


if __name__ == "__main__":
    main()
