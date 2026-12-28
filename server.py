"""autocad-py: one MCP tool, run_python, that runs a whole Python script against the open AutoCAD.

Why: one script = one round trip. Geometry is computed with numpy/shapely in the script
and drawn through COM in the same call, instead of one MCP call per action.

The script runs in a persistent namespace (variables survive between calls, like a notebook),
on one dedicated thread that owns the COM connection.
"""
from __future__ import annotations

import concurrent.futures
import contextlib
import io
import math
import os
import sys
import threading
import time
import traceback

from fastmcp import FastMCP

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

mcp = FastMCP(
    "autocad-py",
    instructions=(
        "run_python executes a Python script inside a helper connected to the open AutoCAD (COM). "
        "Write the whole job as one script: compute with numpy/shapely, draw with the helpers, "
        "measure, and put what you need back in `result`. Call run_python with code='help()' to "
        "list the helpers. Units are drawing units (usually mm). Each call is one AutoCAD undo group."
    ),
)

_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="acad-com")
_ns: dict = {}
_lock = threading.Lock()

HELP = """Ready in the namespace:
  acad, doc, ms         AutoCAD Application, ActiveDocument, ModelSpace (re-read on every call)
  np, math, shapely (Polygon, LineString, Point, unary_union), ezdxf, pymupdf
  P(x, y, z=0)          3D point VARIANT for COM methods
  pline(pts, closed=False, layer=None, color=None) -> entity   (pts = [(x,y),...] or Nx2 array)
  line(p1, p2, layer=None), circle(c, r, layer=None), text(s, p, h, layer=None)
  rect(x1, y1, x2, y2, layer=None)
  layer(name, color=7)  create or get a layer (ACI color)
  delete(handles)       erase entities by handle
  ents(layer=None, types=None) -> list of entities in model space (filtered)
  pts_of(ent)           vertices of a lightweight polyline as an Nx2 numpy array
  lisp(expr)            run an AutoLISP expression via SendCommand (asynchronous, no return value)
  regen()               regenerate the view
  result = ...          whatever you assign to `result` is returned (keep it small)
print() output is returned too. State persists between calls; reset() clears it."""


_thread_state = threading.local()


def _connect():
    import pythoncom
    import win32com.client

    import message_filter

    if not getattr(_thread_state, "ready", False):
        pythoncom.CoInitialize()  # STA, required for the message filter
        message_filter.RETRY_BUDGET_MS = 60_000
        _thread_state.filter = message_filter.install()  # retry "AutoCAD is busy" instead of failing
        _thread_state.ready = True
    try:
        unk = pythoncom.GetActiveObject("AutoCAD.Application")
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("AutoCAD is not running (open AutoCAD first).") from exc
    # Late binding: every entity exposes its own members (Length, Area, Coordinates...)
    # instead of the generic IAcadEntity a generated type library would hand back.
    return win32com.client.dynamic.Dispatch(unk.QueryInterface(pythoncom.IID_IDispatch))


def _variant_pts(flat):
    import pythoncom
    import win32com.client

    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, [float(v) for v in flat])


def _build_helpers(acad):
    import numpy as np
    import shapely
    from shapely.geometry import LineString, Point, Polygon
    from shapely.ops import unary_union

    from win32com.client import dynamic

    def D(obj):
        """Late-bound view of a COM object: its real members, not the generic IAcadEntity."""
        return dynamic.Dispatch(getattr(obj, "_oleobj_", obj))

    doc = D(acad.ActiveDocument)
    ms = D(doc.ModelSpace)

    def P(x, y, z=0.0):
        return _variant_pts((x, y, z))

    def _style(e, layer, color):
        e = D(e)
        if layer:
            layer_ = layer
            _ensure_layer(layer_)
            e.Layer = layer_
        if color is not None:
            e.Color = int(color)
        return e

    def _ensure_layer(name, color=None):
        try:
            lay = D(doc.Layers.Item(name))
        except Exception:  # noqa: BLE001
            lay = D(doc.Layers.Add(name))
            if color is not None:
                lay.Color = int(color)
        return lay

    def layer(name, color=7):
        lay = _ensure_layer(name, color)
        return lay

    def pline(pts, closed=False, layer=None, color=None):
        arr = np.asarray(pts, dtype=float).reshape(-1, 2)
        e = D(ms.AddLightWeightPolyline(_variant_pts(arr.ravel())))
        if closed:
            e.Closed = True
        return _style(e, layer, color)

    def line(p1, p2, layer=None, color=None):
        return _style(ms.AddLine(P(*p1), P(*p2)), layer, color)

    def circle(c, r, layer=None, color=None):
        return _style(ms.AddCircle(P(*c), float(r)), layer, color)

    def text(s, p, h, layer=None, color=None):
        return _style(ms.AddText(str(s), P(*p), float(h)), layer, color)

    def rect(x1, y1, x2, y2, layer=None, color=None):
        return pline([(x1, y1), (x2, y1), (x2, y2), (x1, y2)], True, layer, color)

    def delete(handles):
        if isinstance(handles, str):
            handles = [handles]
        n = 0
        for h in handles:
            doc.HandleToObject(h).Delete()
            n += 1
        return n

    def ents(layer=None, types=None):
        out = []
        types_ = {t.upper() for t in ([types] if isinstance(types, str) else (types or []))}
        for i in range(ms.Count):
            e = D(ms.Item(i))
            if layer and e.Layer != layer:
                continue
            if types_ and e.ObjectName.upper().replace("ACDB", "") not in types_ and e.ObjectName.upper() not in types_:
                continue
            out.append(e)
        return out

    def pts_of(e):
        c = list(e.Coordinates)
        return np.asarray(c, dtype=float).reshape(-1, 2)

    def lisp(expr):
        doc.SendCommand(expr + "\n")

    def regen():
        doc.Regen(1)

    def help():  # noqa: A001
        print(HELP)

    return {
        "acad": acad, "doc": doc, "ms": ms, "np": np, "math": math, "shapely": shapely,
        "Polygon": Polygon, "LineString": LineString, "Point": Point, "unary_union": unary_union,
        "P": P, "pline": pline, "line": line, "circle": circle, "text": text, "rect": rect,
        "layer": layer, "delete": delete, "ents": ents, "pts_of": pts_of, "lisp": lisp,
        "regen": regen, "help": help, "D": D,
    }


def _run(code: str) -> dict:
    import ezdxf
    import pymupdf

    t0 = time.perf_counter()
    acad = _connect()
    helpers = _build_helpers(acad)
    doc = helpers["doc"]
    _ns.update(helpers)
    _ns.setdefault("ezdxf", ezdxf)
    _ns.setdefault("pymupdf", pymupdf)
    _ns["reset"] = lambda: (_ns.clear(), _ns.update(helpers))
    _ns.pop("result", None)

    buf = io.StringIO()
    ok, err = True, None
    undo = False
    try:
        doc.StartUndoMark()
        undo = True
    except Exception:  # noqa: BLE001
        pass
    try:
        with contextlib.redirect_stdout(buf):
            exec(compile(code, "<run_python>", "exec"), _ns)  # noqa: S102 - local tool by design
    except Exception:  # noqa: BLE001
        ok = False
        err = traceback.format_exc(limit=6)
    finally:
        if undo:
            with contextlib.suppress(Exception):
                doc.EndUndoMark()

    res = _ns.get("result")
    try:
        res_repr = res if isinstance(res, (dict, list, str, int, float, bool, type(None))) else repr(res)
    except Exception:  # noqa: BLE001
        res_repr = "<unrepresentable>"
    out = buf.getvalue()
    if len(out) > 20000:
        out = out[:20000] + "\n...[stdout truncated]"
    return {
        "ok": ok,
        "result": res_repr,
        "stdout": out,
        "error": err,
        "seconds": round(time.perf_counter() - t0, 3),
        "document": doc.Name,
    }


@mcp.tool
def run_python(code: str, timeout_s: float = 300) -> dict:
    """Run a Python script against the open AutoCAD drawing in ONE call.

    Write the whole job as one script (compute with numpy, draw, measure, verify).
    Helpers: acad, doc, ms, np, shapely, P, pline, line, circle, text, rect, layer,
    delete, ents, pts_of, lisp, regen. Assign `result` to return data; print() is returned too.
    The namespace persists between calls. The call is one AutoCAD undo group.
    Call with code='help()' for details.
    """
    with _lock:
        fut = _executor.submit(_run, code)
        try:
            return fut.result(timeout=timeout_s)
        except concurrent.futures.TimeoutError:
            return {"ok": False, "error": f"timeout after {timeout_s}s (the script may still be running in AutoCAD)"}


def main():
    mcp.run(show_banner=False)


if __name__ == "__main__":
    main()
